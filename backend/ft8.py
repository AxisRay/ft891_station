"""Slot based FT8 receive with automatic completed-QSO logging."""
import json
import logging
import os
import re
import shutil
import sqlite3
import struct
import subprocess
import tempfile
import threading
import time
import wave
from contextlib import closing
from pathlib import Path

from .ft8_country import callsign_from_message, country_for_callsign

log = logging.getLogger(__name__)


class FT8Service:
    TERMINAL = {'RR73', '73', 'RRR'}

    def __init__(self, database: Path, profile_path: Path, context_provider=None, clock=None):
        self.database = database
        self.profile_path = profile_path
        self.context_provider = context_provider or (lambda: {})
        self._clock = clock
        self.lock = threading.RLock()
        self.active = False
        self.active_until = 0.0
        self.last_audio_at = None
        self.slot = None
        self.decoded_slot = None
        self.samples = bytearray()
        self.messages = []
        self.profile = {'callsign': '', 'grid': '', 'location': '', 'antenna': '', 'operator': '', 'equipment': ''}
        self.sessions = {}
        self.peer_grids = {}
        self.last_qso = None
        if profile_path.exists():
            try:
                self.profile.update(json.loads(profile_path.read_text()))
            except (ValueError, OSError, TypeError):
                log.warning('Ignoring invalid FT8 profile')
        database.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(database)) as db, db:
            db.execute('''CREATE TABLE IF NOT EXISTS qso (
                id INTEGER PRIMARY KEY, utc TEXT NOT NULL, callsign TEXT NOT NULL,
                grid TEXT NOT NULL DEFAULT '', frequency INTEGER NOT NULL,
                sent TEXT NOT NULL DEFAULT '', received TEXT NOT NULL DEFAULT '',
                location TEXT NOT NULL DEFAULT '', antenna TEXT NOT NULL DEFAULT '',
                operator TEXT NOT NULL DEFAULT '', power_w REAL, power_raw INTEGER, country TEXT NOT NULL DEFAULT '',
                signal_snr REAL, s_meter_raw INTEGER, equipment TEXT NOT NULL DEFAULT '',
                peer_grid TEXT NOT NULL DEFAULT '', peer_snr REAL,
                UNIQUE(utc, callsign))''')
            present = {row[1] for row in db.execute('PRAGMA table_info(qso)')}
            for name, declaration in [('location', "TEXT NOT NULL DEFAULT ''"), ('antenna', "TEXT NOT NULL DEFAULT ''"),
                                      ('operator', "TEXT NOT NULL DEFAULT ''"), ('power_w', 'REAL'),
                                      ('power_raw', 'INTEGER'), ('signal_snr', 'REAL'), ('s_meter_raw', 'INTEGER'),
                                      ('equipment', "TEXT NOT NULL DEFAULT ''"), ('country', "TEXT NOT NULL DEFAULT ''"),
                                      ('peer_grid', "TEXT NOT NULL DEFAULT ''"), ('peer_snr', 'REAL')]:
                if name not in present:
                    db.execute(f'ALTER TABLE qso ADD COLUMN {name} {declaration}')
            for row_id, callsign in db.execute("SELECT id,callsign FROM qso WHERE country='' OR country IS NULL").fetchall():
                db.execute('UPDATE qso SET country=? WHERE id=?', (country_for_callsign(callsign), row_id))
            db.execute('UPDATE qso SET signal_snr=NULL WHERE signal_snr < -60 OR signal_snr > 50')

    def update_profile(self, data):
        allowed = ('callsign', 'grid', 'location', 'antenna', 'operator', 'equipment')
        profile = {key: str(data.get(key, '')).strip().upper() if key in ('callsign', 'grid') else str(data.get(key, '')).strip()
                   for key in allowed}
        self.profile_path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.profile_path.with_suffix('.tmp')
        temp.write_text(json.dumps(profile, ensure_ascii=False))
        temp.replace(self.profile_path)
        with self.lock:
            self.profile = profile
            self.sessions.clear()
            self.peer_grids.clear()
        return profile

    def set_active(self, active):
        with self.lock:
            self.active = bool(active)
            self.active_until = time.monotonic() + 8 if active else 0
            self.last_audio_at = None
            self.slot = None
            self.decoded_slot = None
            self.samples.clear()

    def _now(self):
        return self._clock() if self._clock is not None else time.time()

    def submit(self, packet):
        with self.lock:
            if not self.active or time.monotonic() > self.active_until:
                self.active = False
                return
            if len(packet) < 2:
                return
            self.last_audio_at = time.monotonic()
            now = self._now()
            slot = int(now // 15)
            if self.slot is None:
                self.slot = slot
            if slot != self.slot:
                # Keep the complete window for weak or late signals; messages
                # already published by the early pass are deduplicated below.
                self._queue_decode(bytes(self.samples), self.slot)
                self.slot, self.samples = slot, bytearray()
            # Engine demodulator output is mono signed 16-bit 24 kHz. FT8 uses 12 kHz.
            import array
            pcm = array.array('h'); pcm.frombytes(packet[:len(packet) & ~1])
            self.samples.extend(pcm[::2].tobytes())
            max_bytes = 180000 * 2
            if len(self.samples) > max_bytes:
                del self.samples[:-max_bytes]
            # Decode the usual 12.64 s waveform plus start-time allowance
            # before the next slot, leaving time to prepare the response.
            if now - slot * 15 >= 13.5 and len(self.samples) >= int(12.8 * 12000) * 2 and self.decoded_slot != slot:
                self._queue_decode(bytes(self.samples), slot)

    def _queue_decode(self, audio, slot):
        self.decoded_slot = slot
        try:
            context = self.context_provider()
        except Exception:
            context = {}
        threading.Thread(target=self._decode, args=(audio, context, slot), daemon=True).start()

    def _decode(self, audio, context=None, decoded_slot=None):
        if len(audio) < 12000 * 2:
            return
        audio = audio[-180000 * 2:]
        audio += bytes(max(0, 180000 * 2 - len(audio)))
        try:
            with tempfile.NamedTemporaryFile(suffix='.wav') as wavfile:
                with wave.open(wavfile.name, 'wb') as wav:
                    wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(12000); wav.writeframes(audio)
                decoder_bin = os.getenv('FT8_DECODE_BIN') or shutil.which('ft8-decode') or '/usr/local/bin/ft8-decode'
                result = subprocess.run([decoder_bin, wavfile.name], capture_output=True,
                                        text=True, timeout=10, check=False)
            found = []
            for line in result.stdout.splitlines():
                if '~' not in line:
                    continue
                message = line.split('~', 1)[1].strip()
                if message:
                    fields = line.split('~', 1)[0].split()
                    try:
                        # ft8-decode prints: time, SNR, time offset, audio frequency.
                        # The final field is frequency (e.g. 2172 Hz), not dB.
                        snr = float(fields[1])
                    except (ValueError, IndexError):
                        snr = None
                    if snr is not None and not -60 <= snr <= 50:
                        log.warning('Ignoring out-of-range FT8 SNR value: %s', snr)
                        snr = None
                    try:
                        dt, audio_frequency = float(fields[2]), float(fields[3])
                    except (ValueError, IndexError):
                        dt, audio_frequency = None, None
                    found.append({'utc': time.strftime('%H:%M:%S', time.gmtime(decoded_slot * 15 if decoded_slot is not None else self._now())), 'raw': line.strip(), 'message': message, 'snr': snr,
                                  'dt': dt, 'audio_frequency': audio_frequency, 'direction': 'RX',
                                  'slot': decoded_slot, 'received_at': self._now()})
            if found:
                with self.lock:
                    existing = {(row.get('slot'), row.get('message'), round(row.get('audio_frequency') or 0)) for row in self.messages if row.get('direction') == 'RX'}
                    fresh = [row for row in found if (row.get('slot'), row.get('message'), round(row.get('audio_frequency') or 0)) not in existing]
                    self.messages = (self.messages + fresh)[-250:]
                for item in fresh:
                    self.observe_received(item['message'], item.get('snr'), context or {})
        except (OSError, subprocess.SubprocessError, wave.Error):
            log.exception('FT8 slot decode failed')

    def state(self):
        with self.lock:
            if self.active:
                self.active_until = time.monotonic() + 8
            messages = []
            for row in self.messages:
                callsign = callsign_from_message(row.get('message'), row.get('direction', 'RX'))
                messages.append({**row, 'country_callsign': callsign, 'country': country_for_callsign(callsign)})
            audio_age_ms = None if self.last_audio_at is None else max(0, (time.monotonic() - self.last_audio_at) * 1000)
            receiving = self.active and audio_age_ms is not None and audio_age_ms < 1500
            return {'active': self.active, 'receiving': receiving, 'audio_age_ms': audio_age_ms,
                    'messages': messages, 'last_qso': self.last_qso}

    @staticmethod
    def _tokens(message):
        return re.sub(r'[^A-Z0-9/ +\-]', ' ', message.upper()).split()

    def observe_sent(self, message, context, audio_frequency=None, slot_time=None):
        tokens = self._tokens(message)
        with self.lock:
            own = self.profile.get('callsign', '').upper()
            if len(tokens) < 2 or not own or own not in tokens[:2]:
                return
            sent_at = slot_time if slot_time is not None else self._now()
            self.messages = (self.messages + [{
                'utc': time.strftime('%H:%M:%S', time.gmtime(sent_at)),
                'message': message.strip().upper(), 'direction': 'TX',
                'audio_frequency': audio_frequency, 'dial_frequency': context.get('receiver', {}).get('frequency'),
                'slot': int(sent_at // 15), 'transmitted_at': sent_at,
            }])[-250:]
            peer = tokens[1] if tokens[0] == own else tokens[0]
            if peer in ('CQ', 'QRZ'):
                return
            if peer in self.sessions and time.time() - self.sessions[peer].get('updated', 0) > 1800:
                self.sessions.pop(peer, None)
            session = self.sessions.setdefault(peer, {'sent_terminal': False, 'received_terminal': False, 'sent': '', 'received': '', 'snr': None, 'updated': time.time()})
            session.update(sent=' '.join(tokens), updated=time.time())
            session['sent_terminal'] = session['sent_terminal'] or any(token in self.TERMINAL for token in tokens[2:])
            session['tx_context'] = context
            self._try_complete(peer, session)

    def observe_received(self, message, snr, context):
        tokens = self._tokens(message)
        with self.lock:
            own = self.profile.get('callsign', '').upper()
            if context.get('rig', {}).get('tx'):
                return
            sender = callsign_from_message(message)
            grid = next((token for token in tokens[2:]
                         if token not in self.TERMINAL and re.fullmatch(r'[A-R]{2}[0-9]{2}(?:[A-X]{2}(?:[0-9]{2})?)?', token)), '')
            if sender and sender != own and grid:
                self.peer_grids.pop(sender, None)
                self.peer_grids[sender] = (grid, context.get('receiver', {}).get('frequency'), time.time())
                if len(self.peer_grids) > 500:
                    self.peer_grids.pop(next(iter(self.peer_grids)))
            if len(tokens) < 2 or not own or own not in tokens[:2]:
                return
            peer = tokens[1] if tokens[0] == own else tokens[0]
            if peer in ('CQ', 'QRZ'):
                return
            if peer in self.sessions and time.time() - self.sessions[peer].get('updated', 0) > 1800:
                self.sessions.pop(peer, None)
            session = self.sessions.setdefault(peer, {'sent_terminal': False, 'received_terminal': False, 'sent': '', 'received': '', 'snr': None, 'updated': time.time()})
            session.update(received=' '.join(tokens), snr=snr, updated=time.time())
            if tokens[0] == own:
                for token in tokens[2:]:
                    report = re.fullmatch(r'R?([+-][0-9]{1,2})', token)
                    if report and -50 <= int(report[1]) <= 49:
                        session['peer_snr'] = int(report[1])
                        break
            terminal = next((token for token in tokens[2:] if token in self.TERMINAL), None)
            session['received_terminal'] = session['received_terminal'] or terminal is not None
            session['received_rr73'] = session.get('received_rr73', False) or terminal == 'RR73'
            session['rx_context'] = context
            self._try_complete(peer, session)

    def _try_complete(self, peer, session):
        now = time.time()
        if now - session.get('updated', now) > 1800:
            self.sessions.pop(peer, None)
            return
        conventional_complete = session.get('sent_terminal') and session.get('received_terminal')
        peer_completed = session.get('received_rr73') and bool(session.get('sent'))
        if not (conventional_complete or peer_completed):
            return
        profile = self.profile.copy()
        rx = session.get('rx_context', {})
        tx = session.get('tx_context', {})
        frequency = int(rx.get('receiver', {}).get('frequency') or tx.get('receiver', {}).get('frequency') or 0)
        meters = tx.get('rig', {}).get('meters') or {}
        raw_power = (meters.get('power') or {}).get('raw')
        s_meter = ((rx.get('rig', {}).get('meters') or {}).get('s') or {}).get('raw')
        raw_power = raw_power if isinstance(raw_power, int) and 0 <= raw_power <= 255 else None
        s_meter = s_meter if isinstance(s_meter, int) and 0 <= s_meter <= 255 else None
        power_w = tx.get('target_power')
        if not isinstance(power_w, (int, float)) or not 0 <= power_w <= 1000:
            power_w = None
        snr = session.get('snr')
        if not isinstance(snr, (int, float)) or not -60 <= snr <= 50:
            snr = None
        grid, grid_frequency, grid_time = self.peer_grids.get(peer, ('', None, 0))
        peer_grid = grid if grid_frequency == frequency and now - grid_time <= 1800 else ''
        completed = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(now))
        with closing(sqlite3.connect(self.database)) as db, db:
            cursor = db.execute('''INSERT INTO qso(utc,callsign,grid,frequency,sent,received,location,antenna,operator,power_w,power_raw,signal_snr,s_meter_raw,equipment,country,peer_grid,peer_snr)
                          VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                       (completed, peer, profile.get('grid', ''), frequency, session.get('sent', ''), session.get('received', ''),
                        profile.get('location', ''), profile.get('antenna', ''), profile.get('operator', ''), power_w, raw_power,
                        snr, s_meter, profile.get('equipment', ''), country_for_callsign(peer), peer_grid, session.get('peer_snr')))
        self.last_qso = {'utc': completed, 'callsign': peer, 'id': cursor.lastrowid}
        log.info('FT8 QSO automatically logged: %s at %s', peer, frequency)
        self.sessions.pop(peer, None)

    def record_transmission(self, message, context, audio_frequency=None, slot_time=None):
        self.observe_sent(message, context, audio_frequency=audio_frequency, slot_time=slot_time)

    def log(self):
        with closing(sqlite3.connect(self.database)) as db, db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute('SELECT * FROM qso ORDER BY id DESC LIMIT 500')]


def parse_decoder_messages(stdout):
    return [line.split('~', 1)[1].strip() for line in stdout.splitlines() if '~' in line and line.split('~', 1)[1].strip()]
