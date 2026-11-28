"""ALSA sound card discovery, validation, and safe RX/TX preview helpers."""
import asyncio
import io
import math
import re
import subprocess
import wave
import numpy as np

from .tx_audio import is_usb_card, pcm_level

ALSA_DEVICE_RE = re.compile(r'^(?:plug)?hw:(?:CARD=[A-Za-z0-9_-]+,DEV=\d+|\d+,\d+)$')
ALSA_LINE_RE = re.compile(
    r'^card\s+(\d+):\s+([^\s\[]+)\s+\[([^\]]+)\],\s+device\s+(\d+):\s+([^\[]+)\[([^\]]+)\]'
)


def validate_alsa_device(device):
    text = str(device or '').strip()
    if not text:
        return ''
    if not ALSA_DEVICE_RE.fullmatch(text):
        raise ValueError('声卡设备标识无效，必须为 ALSA plughw:/hw: 设备名')
    return text


def parse_alsa_list(output, usb_checker=is_usb_card):
    devices = []
    seen = set()
    for raw in str(output or '').splitlines():
        match = ALSA_LINE_RE.match(raw.strip())
        if not match:
            continue
        card_index = int(match[1])
        card_id = match[2].strip()
        card_name = match[3].strip()
        device_index = int(match[4])
        device_name = match[6].strip() or match[5].strip()
        alsa_id = f'plughw:CARD={card_id},DEV={device_index}'
        if alsa_id in seen:
            continue
        seen.add(alsa_id)
        usb = bool(usb_checker(card_id))
        tag = 'USB · ' if usb else ''
        label = f'{tag}{card_name} · {device_name} (CARD={card_id}, DEV={device_index})'
        devices.append({
            'device': alsa_id,
            'card_index': card_index,
            'card_id': card_id,
            'card_name': card_name,
            'device_index': device_index,
            'device_name': device_name,
            'usb': usb,
            'label': label,
        })
    return devices


def list_audio_devices(runner=subprocess.run, usb_checker=is_usb_card):
    result = {'capture': [], 'playback': []}
    for key, binary in (('capture', 'arecord'), ('playback', 'aplay')):
        try:
            proc = runner([binary, '-l'], capture_output=True, text=True, timeout=3, check=False)
            if proc.returncode == 0:
                result[key] = parse_alsa_list(proc.stdout, usb_checker=usb_checker)
        except (OSError, subprocess.SubprocessError):
            pass
    return result


def generate_test_tone_pcm(frequency=1000, duration=1.5, sample_rate=48000, amplitude=0.25):
    count = max(1, int(round(sample_rate * duration)))
    t = np.arange(count, dtype=np.float64) / sample_rate
    wave_data = np.sin(2.0 * math.pi * frequency * t) * amplitude
    fade = min(count // 2, int(round(sample_rate * 0.02)))
    if fade > 0:
        ramp = 0.5 * (1.0 - np.cos(np.linspace(0.0, math.pi, fade)))
        wave_data[:fade] *= ramp
        wave_data[-fade:] *= ramp[::-1]
    samples = np.clip(np.rint(wave_data * 32767.0), -32768, 32767).astype('<i2')
    return samples.tobytes()


def pcm_to_wav(pcm, sample_rate=48000, channels=1):
    buf = io.BytesIO()
    with wave.open(buf, 'wb') as wav:
        wav.setnchannels(channels)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(pcm)
    return buf.getvalue()


async def capture_audio_sample(device, duration=3.0, sample_rate=48000, demo=False):
    seconds = max(1, min(5, int(round(duration))))
    if demo:
        pcm = generate_test_tone_pcm(frequency=800, duration=seconds, sample_rate=sample_rate, amplitude=0.18)
        return pcm_to_wav(pcm, sample_rate=sample_rate), pcm_level(pcm)
    clean = validate_alsa_device(device)
    if not clean:
        raise ValueError('请先选择电台接收声卡')
    process = await asyncio.create_subprocess_exec(
        'arecord', '-q', '-D', clean, '-t', 'raw', '-f', 'S16_LE',
        '-r', str(sample_rate), '-c', '1', '-d', str(seconds),
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=seconds + 4.0)
    except asyncio.TimeoutError:
        process.kill()
        await process.wait()
        raise ValueError('接收声卡试听录音超时') from None
    if process.returncode != 0 or len(stdout) < 2:
        detail = stderr.decode(errors='replace').strip()
        raise ValueError(f'无法读取接收声卡：{detail or "采集失败"}')
    pcm = stdout[:len(stdout) & ~1]
    return pcm_to_wav(pcm, sample_rate=sample_rate), pcm_level(pcm)


async def play_test_tone(device, frequency=1000, duration=1.5, sample_rate=48000, demo=False):
    freq = max(300, min(3000, int(frequency)))
    secs = max(0.5, min(3.0, float(duration)))
    pcm = generate_test_tone_pcm(frequency=freq, duration=secs, sample_rate=sample_rate)
    level = pcm_level(pcm)
    if demo:
        return {'ok': True, 'demo': True, 'device': device or 'demo', 'frequency': freq, 'duration': secs, 'level': level}
    clean = validate_alsa_device(device)
    if not clean:
        raise ValueError('请先选择电台发射声卡')
    process = await asyncio.create_subprocess_exec(
        'aplay', '-q', '-D', clean, '-t', 'raw', '-f', 'S16_LE',
        '-r', str(sample_rate), '-c', '1',
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
    )
    try:
        _, stderr = await asyncio.wait_for(process.communicate(pcm), timeout=secs + 4.0)
    except asyncio.TimeoutError:
        process.kill()
        await process.wait()
        raise ValueError('发射声卡测试音播放超时') from None
    if process.returncode != 0:
        detail = stderr.decode(errors='replace').strip()
        raise ValueError(f'无法播放发射测试音：{detail or "播放失败"}')
    return {'ok': True, 'demo': False, 'device': clean, 'frequency': freq, 'duration': secs, 'level': level}
