"""Server-side FT8 audio playback with bounded control-channel liveness."""
import asyncio
import logging
import tempfile
import time
import wave

import numpy as np
from scipy.signal import resample_poly

log = logging.getLogger(__name__)


async def encode_audio(message, frequency):
    with tempfile.NamedTemporaryFile(suffix='.wav') as output:
        process = await asyncio.create_subprocess_exec(
            '/usr/local/bin/ft8-encode', message, output.name, str(frequency),
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
        try:
            _, error = await asyncio.wait_for(process.communicate(), 4)
        except BaseException:
            if process.returncode is None:
                process.kill()
                await process.wait()
            raise
        if process.returncode:
            raise ValueError('FT8 编码失败：' + error.decode(errors='replace')[:240])
        with wave.open(output.name, 'rb') as audio:
            if audio.getnchannels() != 1 or audio.getsampwidth() != 2 or audio.getframerate() != 12000:
                raise ValueError('FT8 编码音频格式异常')
            if not 12000 <= audio.getnframes() <= 180000:
                raise ValueError('FT8 编码音频长度异常')
            samples = np.frombuffer(audio.readframes(audio.getnframes()), dtype='<i2')
        # Bandlimited server-side conversion to the configured 48 kHz output.
        return np.clip(np.rint(resample_poly(samples.astype(np.float32), 4, 1)), -32768, 32767).astype('<i2').tobytes()


async def serve_ft8(ws, who, audio, record, encoder=encode_audio, clock=None):
    now_fn = clock if clock is not None else (lambda: time.time())
    if not audio.permitted(who) or audio.sessions:
        await ws.close(code=1008, reason='发射未授权、声卡未配置或音频链路已占用')
        return
    session = {'player': None, 'ready': False}
    audio.sessions[who] = session
    monitor = None
    keyed = False
    completed = False
    reason = None
    phase = '接收发射请求'
    last_ping = time.monotonic()
    cancelled = asyncio.Event()
    tx_context = None
    await ws.accept()

    async def watch_control():
        nonlocal last_ping
        try:
            while True:
                packet = await ws.receive_json()
                if packet.get('type') == 'ping':
                    last_ping = time.monotonic()
                else:
                    break
        except Exception:
            pass
        finally:
            cancelled.set()

    def check():
        state = audio.controller.snapshot(who)
        if (cancelled.is_set() or time.monotonic()-last_ping > 5 or not audio.permitted(who)
                or state['receiver']['mode'] != 'USB' or state['receiver']['frequency'] != dial):
            raise ValueError('FT8 已停止：连接中断、频率变化或发射条件失效')

    async def wait_until(deadline):
        while now_fn() < deadline:
            check()
            await asyncio.sleep(min(.05, deadline-now_fn()))
        check()

    try:
        request = await asyncio.wait_for(ws.receive_json(), 5)
        message = str(request.get('message', '')).strip().upper()
        frequency = int(request.get('audio_frequency', 1500))
        target = float(request.get('slot_time', 0)) / 1000
        now = now_fn()
        if not message or len(message) > 37:
            raise ValueError('FT8 报文不能为空且不能超过 37 个字符')
        if not 200 <= frequency <= 2950:
            raise ValueError('FT8 音频频率应为 200–2950 Hz')
        if not now-1 <= target <= now+32:
            raise ValueError('FT8 发射时隙无效，请确认服务器时间同步后重试')
        state = audio.controller.snapshot(who)
        dial = state['receiver']['frequency']
        if state['receiver']['mode'] != 'USB' or state['rig']['tx'] is not False:
            raise ValueError('FT8 需要 USB 模式且电台处于接收状态')
        monitor = asyncio.create_task(watch_control())
        phase = '编码'
        pcm = await encoder(message, frequency)
        check()
        phase = '等待时隙'
        await wait_until(target-.8)
        phase = '打开声卡'
        session['player'] = await asyncio.wait_for(audio.player_factory(), 2)
        session['ready'] = True
        check()
        if now_fn() > target+.8:
            raise ValueError('已错过 FT8 发射时隙，取消本次发送')
        phase = '启动 PTT'
        future = audio.cat.request_ptt(who, True, audio_required=False)
        keyed = True  # Release even if a queued request completes after a timeout.
        await asyncio.wait_for(asyncio.shield(asyncio.wrap_future(future)), 4)
        check()
        if now_fn() > target+.8:
            raise ValueError('PTT 确认过晚，取消本次发送')
        await wait_until(target)
        await ws.send_json({'type': 'transmitting', 'message': message})
        phase = '播放声卡音频'
        player = session['player']
        started = time.monotonic()
        for offset in range(0, len(pcm), 4800):
            check()
            if player.returncode is not None:
                raise ValueError('FT8 声卡播放进程已停止')
            if audio.cat.ptt_identity != who or audio.cat.ptt_active_until <= time.monotonic():
                raise ValueError('FT8 PTT 已解除，停止音频播放')
            player.stdin.write(pcm[offset:offset+4800])
            await asyncio.wait_for(player.stdin.drain(), 1)
            deadline = started + min(offset+4800, len(pcm))/96000
            while time.monotonic() < deadline:
                check()
                await asyncio.sleep(min(.05, deadline-time.monotonic()))
        check()
        tx_context = audio.controller.snapshot(who)
        player.stdin.close()
        await asyncio.wait_for(player.wait(), 2)
        if player.returncode:
            raise ValueError('FT8 声卡播放未正常结束')
        completed = True
    except asyncio.TimeoutError:
        reason = f'FT8 {phase}超时，已停止发射'
    except asyncio.CancelledError:
        reason = 'FT8 发射任务已取消'
    except Exception as error:
        reason = str(error) or f'FT8 {phase}失败'
    finally:
        session['ready'] = False
        if monitor:
            monitor.cancel()
            await asyncio.gather(monitor, return_exceptions=True)
        if keyed or audio.cat.ptt_identity == who:
            try:
                future = audio.cat.request_ptt(who, False)
                await asyncio.wait_for(asyncio.shield(asyncio.wrap_future(future)), 2)
            except Exception:
                audio.cat.ptt_active_until = time.monotonic()
                reason = reason or 'FT8 停止 PTT 未确认，请检查电台状态'
        player = session['player']
        if player and player.returncode is None:
            try:
                player.kill()
            except ProcessLookupError:
                pass
            await player.wait()
        if audio.sessions.get(who) is session:
            del audio.sessions[who]
        if completed and not reason:
            try:
                record(message, tx_context, audio_frequency=frequency, slot_time=target)
            except Exception:
                log.exception('FT8 transmitted but logging failed')
                reason = 'FT8 已发送，但加入通联记录失败'
        if reason:
            log.warning('FT8 TX stopped at %s: %s', phase, reason)
        try:
            await ws.send_json({'type': 'error', 'message': reason} if reason else {'type': 'done'})
            await ws.close()
        except Exception:
            pass
