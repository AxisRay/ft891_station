"""Offline tests for FT8 ADIF (GridTracker) export and RX/TX sound card selection/testing."""
import io
import json
import os
import re
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch
import wave

from backend.audio_devices import (
    generate_test_tone_pcm,
    parse_alsa_list,
    pcm_to_wav,
    validate_alsa_device,
)
from backend.ft8 import FT8Service, adif_band, format_adif


def parse_adif_records(adif_text):
    """Minimal character-length ADIF parser matching GridTracker's JS behavior."""
    _, body = adif_text.split('<EOH>', 1)
    records = []
    current = {}
    i = 0
    while i < len(body):
        start = body.find('<', i)
        if start == -1:
            break
        end = body.find('>', start + 1)
        if end == -1:
            break
        header = body[start + 1:end].upper()
        if header == 'EOR':
            if current:
                records.append(current)
                current = {}
            i = end + 1
            continue
        if ':' in header:
            tag, length_text = header.split(':', 1)
            length = int(length_text.split(':', 1)[0])
            value_start = end + 1
            value_end = value_start + length
            current[tag] = body[value_start:value_end]
            i = value_end
        else:
            i = end + 1
    return records


class Ft8AdifExportTests(unittest.TestCase):
    def test_adif_band_mapping(self):
        self.assertEqual(adif_band(14074000), '20m')
        self.assertEqual(adif_band(7074000), '40m')
        self.assertEqual(adif_band(50313000), '6m')
        self.assertEqual(adif_band(0), '')

    def test_format_adif_gridtracker_roundtrip_with_cjk_fields(self):
        adif = format_adif(
            [
                {
                    'utc': '2026-11-17T10:57:30Z',
                    'callsign': 'ja1abc',
                    'country': '日本',
                    'grid': 'om89',
                    'peer_grid': 'pm95',
                    'location': '深圳',
                    'antenna': 'End-Fed Half Wave',
                    'operator': 'Alice',
                    'equipment': 'Yaesu FT-891',
                    'frequency': 14074000,
                    'power_w': 25.0,
                    'signal_snr': 12,
                    'peer_snr': -7,
                    'sent': 'JA1ABC BA1AA R+12',
                    'received': 'BA1AA JA1ABC RR73',
                },
            ],
            station_callsign='ba1aa',
        )
        self.assertIn('<ADIF_VER:5>3.1.4', adif)
        self.assertIn('<EOH>', adif)
        parsed = parse_adif_records(adif)
        self.assertEqual(len(parsed), 1)
        row = parsed[0]
        self.assertEqual(row['CALL'], 'JA1ABC')
        self.assertEqual(row['GRIDSQUARE'], 'PM95')
        self.assertEqual(row['MY_GRIDSQUARE'], 'OM89')
        self.assertEqual(row['MODE'], 'FT8')
        self.assertEqual(row['BAND'], '20m')
        self.assertEqual(row['FREQ'], '14.074')
        self.assertEqual(row['QSO_DATE'], '20261117')
        self.assertEqual(row['TIME_ON'], '105730')
        self.assertEqual(row['QSO_DATE_OFF'], '20261117')
        self.assertEqual(row['TIME_OFF'], '105730')
        self.assertEqual(row['RST_SENT'], '+12')
        self.assertEqual(row['RST_RCVD'], '-07')
        self.assertEqual(row['TX_PWR'], '25')
        self.assertEqual(row['STATION_CALLSIGN'], 'BA1AA')
        self.assertEqual(row['MY_CITY'], '深圳')
        self.assertEqual(row['COUNTRY'], '日本')
        self.assertEqual(row['MY_RIG'], 'Yaesu FT-891')

    def test_ft8_service_export_adif_endpoint(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with patch.dict(os.environ, {'DATA_DIR': str(root), 'DEMO': '1'}):
                from backend.app import create_app
                app = create_app()
                service = FT8Service(root / 'ft8-log.sqlite3', root / 'ft8.json')
                service.update_profile({'callsign': 'BA1AA', 'grid': 'OM89', 'equipment': 'FT-891'})
                ctx = {'receiver': {'frequency': 7074000}, 'rig': {'tx': False, 'meters': {}}, 'target_power': 15}
                service.observe_received('CQ JA1XYZ PM95', -5, ctx)
                service.observe_sent('JA1XYZ BA1AA -05', ctx)
                service.observe_received('BA1AA JA1XYZ R-09', -4, ctx)
                service.observe_sent('JA1XYZ BA1AA RR73', ctx)
                service.observe_received('BA1AA JA1XYZ 73', -4, ctx)
                endpoint = next(r.endpoint for r in app.routes if getattr(r, 'path', '') == '/api/ft8/log.adi')
                response = endpoint()
                self.assertEqual(response.media_type, 'text/plain; charset=utf-8')
                self.assertIn('attachment; filename="ft8-qso-log.adi"', response.headers['content-disposition'])
                records = parse_adif_records(response.body.decode('utf-8'))
                self.assertEqual(len(records), 1)
                self.assertEqual(records[0]['CALL'], 'JA1XYZ')
                self.assertEqual(records[0]['GRIDSQUARE'], 'PM95')
                self.assertEqual(records[0]['BAND'], '40m')
                self.assertEqual(records[0]['RST_RCVD'], '-09')


class AudioDevicesTests(unittest.IsolatedAsyncioTestCase):
    def test_parse_alsa_list_and_validation(self):
        sample = """**** List of CAPTURE Hardware Devices ****
card 0: PCH [HDA Intel PCH], device 0: ALC897 Analog [ALC897 Analog]
  Subdevices: 1/1
card 1: Device [USB Audio Device], device 0: USB Audio [USB Audio]
  Subdevices: 1/1
"""
        parsed = parse_alsa_list(sample, usb_checker=lambda card: card == 'Device')
        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed[0]['device'], 'plughw:CARD=PCH,DEV=0')
        self.assertFalse(parsed[0]['usb'])
        self.assertEqual(parsed[1]['device'], 'plughw:CARD=Device,DEV=0')
        self.assertTrue(parsed[1]['usb'])
        self.assertIn('USB ·', parsed[1]['label'])

        self.assertEqual(validate_alsa_device('plughw:CARD=Device,DEV=0'), 'plughw:CARD=Device,DEV=0')
        self.assertEqual(validate_alsa_device('hw:1,0'), 'hw:1,0')
        self.assertEqual(validate_alsa_device(''), '')
        for bad in ('default', 'plughw:CARD=Device;rm -rf /', '../etc/passwd', 'pulse'):
            with self.assertRaises(ValueError):
                validate_alsa_device(bad)

    def test_tone_and_wav_generation(self):
        pcm = generate_test_tone_pcm(frequency=1000, duration=0.5, sample_rate=48000)
        self.assertEqual(len(pcm), 24000 * 2)
        wav_bytes = pcm_to_wav(pcm, sample_rate=48000)
        with wave.open(io.BytesIO(wav_bytes), 'rb') as wav:
            self.assertEqual(wav.getnchannels(), 1)
            self.assertEqual(wav.getsampwidth(), 2)
            self.assertEqual(wav.getframerate(), 48000)
            self.assertEqual(wav.getnframes(), 24000)

    async def test_audio_device_selection_and_safe_tests_api(self):
        from fastapi import HTTPException
        from backend.app import AudioDeviceSelection, AudioRxTest, AudioTxTest, create_app

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with patch.dict(os.environ, {'DATA_DIR': str(root), 'DEMO': '1'}):
                app = create_app()
                rig_audio = Mock(device='', status={'online': False, 'error': ''})
                rig_audio.set_device.side_effect = lambda d: setattr(rig_audio, 'device', d)
                tx_audio = Mock(device='', sessions={})
                tx_audio.set_device.side_effect = lambda d: setattr(tx_audio, 'device', d)
                app.state.rig_audio = rig_audio
                app.state.tx_audio = tx_audio

                set_ep = next(r.endpoint for r in app.routes if getattr(r, 'path', '') == '/api/audio/devices' and 'POST' in r.methods)
                rx_test_ep = next(r.endpoint for r in app.routes if getattr(r, 'path', '') == '/api/audio/test/rx')
                tx_test_ep = next(r.endpoint for r in app.routes if getattr(r, 'path', '') == '/api/audio/test/tx')

                with patch('backend.app.list_audio_devices', return_value={'capture': [], 'playback': []}):
                    updated = await set_ep(AudioDeviceSelection(
                        rx_device='plughw:CARD=Device,DEV=0',
                        tx_device='plughw:CARD=Device,DEV=0',
                    ))
                self.assertEqual(updated['rx_device'], 'plughw:CARD=Device,DEV=0')
                self.assertEqual(updated['tx_device'], 'plughw:CARD=Device,DEV=0')
                saved = json.loads((root / 'audio-devices.json').read_text())
                self.assertEqual(saved['rx_device'], 'plughw:CARD=Device,DEV=0')

                # Demo RX preview returns a valid WAV + dBFS headers.
                wav_resp = await rx_test_ep(AudioRxTest(device='plughw:CARD=Device,DEV=0', duration=1))
                self.assertEqual(wav_resp.media_type, 'audio/wav')
                self.assertTrue(wav_resp.body.startswith(b'RIFF'))
                self.assertIn('x-audio-rms-dbfs', wav_resp.headers)

                # Demo TX test tone succeeds without keying PTT.
                tx_resp = await tx_test_ep(AudioTxTest(device='plughw:CARD=Device,DEV=0', frequency=1000, duration=0.5))
                self.assertTrue(tx_resp['ok'])

                # Active TX blocks both TX sound card switch and TX test tone.
                app.state.controller.update_rig(tx=True)
                with self.assertRaises(HTTPException) as exc:
                    await tx_test_ep(AudioTxTest(device='plughw:CARD=Device,DEV=0'))
                self.assertEqual(exc.exception.status_code, 409)
                with self.assertRaises(HTTPException) as exc2:
                    await set_ep(AudioDeviceSelection(rx_device='plughw:CARD=Device,DEV=0', tx_device=''))
                self.assertEqual(exc2.exception.status_code, 409)


if __name__ == '__main__':
    unittest.main()
