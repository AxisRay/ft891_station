"""CW receive worker. Immutable PCM packets are shared with audio fanout."""
import json
import logging
import queue
import threading
import time
from pathlib import Path
from .fldigi_cw import Decoder
from .morseformer_cw import MorseformerDecoder
from .wdsp import NNRCW


class CWReceive:
    def __init__(self, controller, path=None):
        self.controller = controller
        self.path = Path(path) if path else None
        self.lock = threading.Lock()
        self.queue = queue.Queue(maxsize=8)
        self.stop_event = threading.Event()
        self.version = self.clear_version = 0
        self.tone, self.wpm = 700, 20
        self.noise_reduction = False
        self.decoder_name = 'fldigi'
        self.noise_active = False
        self.noise_error = None
        if self.path and self.path.exists():
            try:
                saved = json.loads(self.path.read_text())
                self.tone = min(1500, max(300, int(saved['tone'])))
                self.wpm = min(30, max(5, int(saved['wpm'])))
                self.noise_reduction = saved.get('noise_reduction') is True
                self.decoder_name = saved.get('decoder', 'fldigi')
                if self.decoder_name not in ('fldigi', 'morseformer'):
                    self.decoder_name = 'fldigi'
            except (ValueError, TypeError, KeyError, OSError):
                pass
        self.text = ''
        self.morse_text = ''
        self.dropped = 0
        self.publish(None, False)
        self.thread = threading.Thread(target=self.run, name='cw-decode', daemon=True)
        self.thread.start()

    def publish(self, owner, active, decoder=None):
        self.controller.cw_decode = dict(owner=owner, text=self.text, tone=self.tone, wpm=self.wpm,
            morse_text=self.morse_text,
            decoder=self.decoder_name,
            active=active, locked=bool(decoder and decoder.locked),
            tracked_tone=decoder.tracked_tone if decoder else self.tone,
            estimated_wpm=round(1.2/decoder.dot) if decoder else self.wpm,
            noise_reduction=self.noise_reduction, noise_active=self.noise_active,
            noise_error=self.noise_error,
            dropped=self.dropped, updated=time.time())

    def configure(self, tone, wpm, noise_reduction=False, decoder='fldigi'):
        with self.lock:
            if self.path:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                temporary = self.path.with_suffix('.tmp')
                temporary.write_text(json.dumps(dict(tone=tone, wpm=wpm,
                    noise_reduction=noise_reduction, decoder=decoder)))
                temporary.replace(self.path)
            self.tone, self.wpm = tone, wpm
            self.noise_reduction = noise_reduction
            self.decoder_name = decoder
            self.version += 1

    def clear(self):
        with self.lock:
            self.clear_version += 1

    def submit(self, epoch, packet):
        try:
            self.queue.put_nowait((epoch, packet, time.monotonic()))
        except queue.Full:
            self.dropped += 1

    def run(self):
        decoder = None
        last_decoder_morse = ''
        denoiser = None
        previous = None
        last_packet_stamp = None
        decoder_attempted = False
        seen_clear = self.clear_version
        last_publish = 0
        try:
            while not self.stop_event.is_set():
                try:
                    epoch, packet, stamp = self.queue.get(timeout=.2)
                except queue.Empty:
                    epoch, packet, stamp = None, None, 0
                state = self.controller.dsp_snapshot()
                owner = self.controller.owner if state['audio_active'] else None
                with self.lock:
                    clear = seen_clear != self.clear_version
                    if clear:
                        self.text = ''
                        self.morse_text = ''
                        seen_clear = self.clear_version
                    active = bool(owner and state['receiver']['mode'] == 'CW' and state['ready'] and not state['muted'])
                    key = (owner, state['epoch'], self.version)
                    if previous is None or owner != previous[0]:
                        self.text = ''
                        self.morse_text = ''
                    if clear or key != previous or not active:
                        decoder = None
                        last_decoder_morse = ''
                        last_packet_stamp = None
                        decoder_attempted = False
                        if denoiser:
                            denoiser.close()
                            denoiser = None
                        self.noise_active = False
                        self.noise_error = None
                    previous = key
                    if active and packet is not None and epoch == state['epoch'] and time.monotonic()-stamp < .5:
                        if last_packet_stamp is not None and stamp-last_packet_stamp > .15:
                            decoder = None
                            last_decoder_morse = ''
                            decoder_attempted = False
                            if denoiser:
                                denoiser.close()
                                denoiser = None
                            self.noise_active = False
                        last_packet_stamp = stamp
                        if decoder is None and not decoder_attempted:
                            decoder_attempted = True
                            try:
                                decoder = (MorseformerDecoder(self.tone, self.wpm)
                                           if self.decoder_name == 'morseformer'
                                           else Decoder(self.tone, self.wpm))
                                last_decoder_morse = ''
                            except Exception as error:
                                self.noise_error = str(error)[:180]
                                logging.getLogger(__name__).exception('CW 解码器初始化失败')
                        if decoder is not None:
                            if denoiser is None and self.noise_reduction:
                                try:
                                    denoiser = NNRCW()
                                    self.noise_active = True
                                except (OSError, RuntimeError):
                                    self.noise_error = 'NNR CW 初始化失败，使用原始音频解码'
                                    logging.getLogger(__name__).exception(self.noise_error)
                            if denoiser:
                                try:
                                    packet = denoiser.process(packet)
                                except (OSError, RuntimeError):
                                    denoiser.close()
                                    denoiser = None
                                    self.noise_active = False
                                    self.noise_error = 'NNR CW 处理失败，使用原始音频解码'
                                    logging.getLogger(__name__).exception(self.noise_error)
                                    decoder = (MorseformerDecoder(self.tone, self.wpm)
                                               if self.decoder_name == 'morseformer'
                                               else Decoder(self.tone, self.wpm))
                                    last_decoder_morse = ''
                            if packet:
                                try:
                                    self.text = (self.text+decoder.feed(packet))[-12000:]
                                    if self.decoder_name == 'fldigi':
                                        current_morse = decoder.morse_text
                                        delta = current_morse[len(last_decoder_morse):] if current_morse.startswith(last_decoder_morse) else current_morse
                                        self.morse_text = (self.morse_text+delta)[-12000:]
                                        last_decoder_morse = current_morse
                                except Exception as error:
                                    self.noise_error = str(error)[:180]
                                    logging.getLogger(__name__).exception('CW 解码器处理失败')
                                    decoder = None
                                    decoder_attempted = True
                    if time.monotonic()-last_publish >= .1:
                        self.publish(owner, active, decoder)
                        last_publish = time.monotonic()
        finally:
            if denoiser:
                denoiser.close()
            self.noise_active = False

    def close(self):
        self.stop_event.set()
        self.thread.join(timeout=2)
