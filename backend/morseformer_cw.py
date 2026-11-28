"""Adapter from the radio panel's 24 kHz CW PCM stream to morseformer."""
from __future__ import annotations

import threading

import numpy as np
from scipy.signal import firwin, lfilter

_MODEL = None
_MODEL_LOCK = threading.Lock()


def _load_model():
    """Load the recommended released checkpoint once, on first selection."""
    global _MODEL
    if _MODEL is not None:
        return _MODEL
    with _MODEL_LOCK:
        if _MODEL is not None:
            return _MODEL
        try:
            import torch
            from morseformer.cli.registry import resolve_model
            from morseformer.models.acoustic import AcousticConfig
            from morseformer.models.rnnt import RnntConfig, RnntModel
        except ImportError as error:
            raise RuntimeError('morseformer 未安装，请安装项目依赖后重启服务') from error

        torch.set_num_threads(1)
        checkpoint = resolve_model('rnnt_phase11b')
        saved = torch.load(str(checkpoint), map_location='cpu', weights_only=False)
        config = saved['config']
        encoder = config['model']['encoder']
        vocab = config['model'].get('vocab_size')
        acoustic = AcousticConfig(
            d_model=encoder['d_model'], n_heads=encoder['n_heads'],
            n_layers=encoder['n_layers'], ff_expansion=encoder['ff_expansion'],
            conv_kernel=encoder['conv_kernel'], dropout=encoder['dropout'],
            **({'vocab_size': vocab} if vocab is not None else {}),
        )
        rnnt = RnntConfig(
            encoder=acoustic, d_pred=config['model']['d_pred'],
            pred_lstm_layers=config['model']['pred_lstm_layers'],
            d_joint=config['model']['d_joint'], dropout=config['model']['dropout'],
            **({'vocab_size': vocab} if vocab is not None else {}),
        )
        model = RnntModel(rnnt)
        state = dict(saved['model'])
        for key, value in (saved.get('ema') or {}).items():
            if key in state:
                state[key] = value
        model.load_state_dict(state)
        model.eval()
        _MODEL = (torch, model)
        return _MODEL


class MorseformerDecoder:
    """Stateful, low-latency stream adapter; input is mono S16LE at 24 kHz."""
    MODEL_RATE = 8000

    def __init__(self, tone=700, wpm=20):
        torch, model = _load_model()
        from morseformer.decoding.streaming import StreamingConfig, StreamingDecoder

        config = StreamingConfig(
            sample_rate=self.MODEL_RATE, carrier_hz=float(tone),
            confidence_threshold=0.6, digit_threshold=0.90,
        )
        self.stream = StreamingDecoder(model, config, device='cpu')
        self.tone = float(tone)
        self.dot = 1.2 / wpm
        # Continuous FIR decimation by three. Keeping the filter state and
        # sample phase avoids packet-edge clicks and timing drift.
        self.filter = firwin(97, 3500, fs=24000)
        self.filter_state = np.zeros(96)
        self.input_count = 0
        self.locked = True
        self.tracked_tone = tone

    def feed(self, packet):
        pcm = np.frombuffer(packet, dtype='<i2').astype(np.float32) / 32768.0
        filtered, self.filter_state = lfilter(self.filter, [1.0], pcm, zi=self.filter_state)
        audio = filtered[(-self.input_count) % 3::3]
        self.input_count += len(pcm)
        if audio.size == 0:
            return ''
        fragments = self.stream.feed(audio)
        return ''.join(fragments)
