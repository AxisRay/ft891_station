"""Explicitly configured microphone uplink; never opens a default sound device."""
import asyncio
import logging
import math
import re
from pathlib import Path
import time
import numpy as np


def pcm_level(data):
    """Measure the exact S16_LE bytes handed to ALSA, without changing them."""
    samples = np.frombuffer(data, dtype='<i2').astype(np.float64) / 32768
    peak = float(np.max(np.abs(samples))) if samples.size else 0
    rms = float(np.sqrt(np.mean(samples*samples))) if samples.size else 0
    return {'rms_dbfs': round(20*math.log10(max(rms, 1e-7)), 1),
            'peak_dbfs': round(20*math.log10(max(peak, 1e-7)), 1),
            'clipping': peak >= .98}


def is_usb_card(card, root=Path('/sys/class/sound')):
    """Resolve the configured ALSA card ID using read-only USB sysfs metadata."""
    for candidate in root.glob('card[0-9]*'):
        try:
            if candidate.joinpath('id').read_text().strip() != card:
                continue
            for parent in candidate.resolve(strict=True).parents:
                vendor = parent / 'idVendor'
                product = parent / 'idProduct'
                if vendor.is_file() and product.is_file():
                    return bool(re.fullmatch(r'[0-9a-fA-F]{4}', vendor.read_text().strip())
                                and re.fullmatch(r'[0-9a-fA-F]{4}', product.read_text().strip()))
        except OSError:
            continue
    return False


class TxAudio:
    def __init__(self, controller, cat, device, player_factory=None):
        self.controller, self.cat, self.device = controller, cat, device
        self.sessions = {}
        self.player_factory = player_factory or self.open_player
        self.read_mixer = player_factory is None

    async def open_player(self):
        process = await asyncio.create_subprocess_exec(
            'aplay', '-q', '-D', self.device, '-t', 'raw', '-f', 'S16_LE',
            '-r', '48000', '-c', '1', '--buffer-time=40000', '--period-time=10000',
            '--start-delay=10000',
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE)
        await asyncio.sleep(.05)
        if process.returncode is not None:
            error = await process.stderr.read(2048)
            logging.getLogger(__name__).warning('TX output startup failed: %s', error.decode(errors='replace'))
            raise ValueError('外置 USB 声卡输出启动失败')
        return process

    def permitted(self, who):
        state = self.controller.snapshot(who)
        return bool(self.device and not state['demo'] and state['transmit_enabled']
                    and state['station_mode'] == 'transceive'
                    and state['owned'] and state['rig']['online'])

    def ready(self, who):
        session = self.sessions.get(who)
        return bool(self.permitted(who) and session and session['ready']
                    and session['player'] and session['player'].returncode is None)

    def set_device(self, device):
        if self.sessions:
            raise ValueError('当前存在活跃发射音频链路，请先停止后再切换发射声卡')
        self.device = str(device or '').strip()

    async def _mixer_control(self, card):
        for control in ('Speaker', 'PCM', 'Headphone', 'Master'):
            process = None
            try:
                process = await asyncio.create_subprocess_exec('amixer', '-c', card, 'sget', control,
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
                output, _ = await asyncio.wait_for(process.communicate(), 1)
                values = re.findall(r'\[(\d+)%\]\s+\[(-?[\d.]+)dB\]\s+\[(on|off)\]', output.decode(errors='replace'))
                if values:
                    return control, {
                        'percent': min(int(v[0]) for v in values),
                        'db': min(float(v[1]) for v in values),
                        'muted': any(v[2] == 'off' for v in values),
                    }
            except (OSError, asyncio.TimeoutError):
                pass
            finally:
                if process and process.returncode is None:
                    process.kill(); await process.wait()
        return None, None

    async def mixer_status(self):
        card = re.search(r'CARD=([A-Za-z0-9_-]+)', self.device)
        if not card:return None
        _, status = await self._mixer_control(card[1])
        return status

    async def set_mixer_volume(self, percent, muted=None):
        card = re.search(r'CARD=([A-Za-z0-9_-]+)', self.device)
        if not card or not is_usb_card(card[1]):
            raise ValueError('只允许调整已配置的外置 USB 声卡')
        if not isinstance(percent, int) or isinstance(percent, bool) or not 0 <= percent <= 100:
            raise ValueError('输出音量必须为 0–100%')
        control, _ = await self._mixer_control(card[1])
        control = control or 'Speaker'
        mute = percent == 0 if muted is None else muted
        process = await asyncio.create_subprocess_exec('amixer', '-c', card[1], 'sset', control,
            f'{percent}%', 'mute' if mute else 'unmute',
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
        try:
            _, error = await asyncio.wait_for(process.communicate(), 2)
        except asyncio.TimeoutError:
            process.kill();await process.wait()
            raise ValueError('USB 输出音量设置超时') from None
        if process.returncode:
            logging.getLogger(__name__).warning('USB mixer change failed: %s', error.decode(errors='replace'))
            raise ValueError('USB 输出音量设置失败')
        actual = await self.mixer_status()
        if not actual or actual['muted'] != mute:
            raise ValueError('未确认 USB 声卡音量回读')
        return actual

    async def serve(self, ws, who):
        if not self.permitted(who) or self.sessions:
            await ws.close(code=1008, reason='未配置发射声卡、发射未授权或音频链路已占用')
            return
        session = {'player': None, 'ready': False}
        self.sessions[who] = session
        await ws.accept()
        started = time.monotonic()
        transmitted = False
        window_start, window_bytes = time.monotonic(), 0
        reason = None
        level_next = 0.0
        level_data = bytearray()
        mixer_task = None
        try:
            session['player'] = await self.player_factory()
            if not self.permitted(who):
                return
            session['ready'] = True
            # Mixer metadata must not delay the PTT-ready handshake.
            await ws.send_json({'type': 'ready', 'rate': 48000, 'channels': 1, 'mixer': None})
            if self.read_mixer:
                mixer_task = asyncio.create_task(self.mixer_status())
            while self.permitted(who):
                message = await asyncio.wait_for(ws.receive(), timeout=1.5 if transmitted else 5)
                if mixer_task and mixer_task.done():
                    await ws.send_json({'type': 'mixer', 'mixer': mixer_task.result()})
                    mixer_task = None
                if message['type'] == 'websocket.disconnect':
                    break
                data = message.get('bytes')
                if not data or len(data) > 9600 or len(data) % 2:
                    reason = '发射音频格式异常'
                    break
                if not self.permitted(who):
                    reason = '发射许可或控制权已失效'
                    break
                now = time.monotonic()
                if now-window_start >= 1:
                    window_start, window_bytes = now, 0
                window_bytes += len(data)
                if window_bytes > 115200:
                    reason = '发射音频上传积压'
                    break
                # CAT command ownership is authoritative during the RX/TX poll transition.
                tx = self.cat.ptt_identity == who and self.cat.ptt_active_until > time.monotonic()
                if not tx:
                    if transmitted or time.monotonic()-started > 5:
                        if not transmitted:reason = 'PTT 启动未确认，已关闭音频链路'
                        break
                    continue
                if session['player'].returncode is not None:
                    reason = '外置 USB 声卡播放已停止'
                    break
                transmitted = True
                session['player'].stdin.write(data)
                await asyncio.wait_for(session['player'].stdin.drain(), timeout=.75)
                level_data.extend(data)
                if now >= level_next:
                    await asyncio.wait_for(ws.send_json({'type': 'tx_audio_level', **pcm_level(level_data)}), .5)
                    level_data.clear()
                    level_next = now + .1
        except asyncio.TimeoutError:
            reason = '发射音频超时，已停止发射'
        except asyncio.CancelledError:
            reason = '发射音频任务已结束'
        except Exception as error:
            reason = str(error) or '发射音频处理异常'
        finally:
            if mixer_task:
                mixer_task.cancel()
                await asyncio.gather(mixer_task, return_exceptions=True)
            session['ready'] = False
            if reason is None and not self.permitted(who):
                reason = '发射许可或控制权已失效'
            if reason:
                logging.getLogger(__name__).warning('TX audio stopped: %s', reason)
                try:
                    await ws.send_json({'type': 'error', 'message': reason})
                except Exception:
                    pass
            if self.cat.ptt_identity == who:
                try:
                    future = self.cat.request_ptt(who, False)
                    await asyncio.wait_for(asyncio.shield(asyncio.wrap_future(future)), 2)
                except Exception:
                    self.cat.ptt_active_until = time.monotonic()
            process = session['player']
            if process:
                if process.returncode is None:
                    try:
                        process.kill()
                    except ProcessLookupError:
                        pass
                await process.wait()
                if getattr(process, 'stderr', None):
                    error = await process.stderr.read(2048)
                    if error:logging.getLogger(__name__).warning('TX output: %s', error.decode(errors='replace'))
            if self.sessions.get(who) is session:
                del self.sessions[who]
            try:
                await ws.close()
            except Exception:
                pass
