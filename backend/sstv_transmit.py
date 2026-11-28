"""Server SSTV encoder and paced ALSA playback, using the existing PTT interlocks."""
import asyncio
import base64
import binascii
import time

from .sstv import MODES, encode


async def encode_request(request):
    if not isinstance(request, dict) or request.get('mode') not in MODES:
        raise ValueError('不支持的 SSTV 发射模式')
    mode = request['mode']
    image = request.get('image')
    if not isinstance(image, str) or len(image) > 440000:
        raise ValueError('SSTV 图片数据无效')
    try:
        raw = base64.b64decode(image, validate=True)
    except (ValueError, binascii.Error) as error:
        raise ValueError('SSTV 图片数据无效') from error
    return await asyncio.to_thread(encode, raw, mode)


async def serve_sstv(ws, who, audio, encoder=encode_request):
    if not audio.permitted(who) or audio.sessions:
        await ws.close(code=1008, reason='发射未授权、声卡未配置或音频链路已占用')
        return
    session = {'player': None, 'ready': False}
    audio.sessions[who] = session
    monitor = None
    keyed = False
    error = None
    cancelled = asyncio.Event()
    last_ping = time.monotonic()
    phase = '接收图片'
    monitor_enabled = False
    dial = audio.controller.snapshot(who)['receiver']['frequency']

    async def watch():
        nonlocal last_ping, monitor_enabled
        try:
            while True:
                packet = await ws.receive_json()
                if isinstance(packet, dict) and packet.get('type') == 'ping':
                    last_ping = time.monotonic()
                    if 'monitor' in packet:
                        monitor_enabled = packet['monitor'] is True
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
            raise ValueError('SSTV 已停止：连接中断、频率变化或发射条件失效')

    try:
        await ws.accept()
        request = await asyncio.wait_for(ws.receive_json(), 5)
        monitor_enabled = isinstance(request, dict) and request.get('monitor') is True
        state = audio.controller.snapshot(who)
        if state['receiver']['mode'] != 'USB' or state['rig']['tx'] is not False:
            raise ValueError('SSTV 发射需要 USB 模式且电台处于接收状态')
        monitor = asyncio.create_task(watch())
        phase = '编码'
        pcm = await asyncio.wait_for(encoder(request), 10)
        check()
        if not isinstance(pcm, bytes) or len(pcm) % 2 or not 9600 <= len(pcm) <= 59.2*96000:
            raise ValueError('SSTV 编码音频长度异常')
        phase = '打开声卡'
        session['player'] = await asyncio.wait_for(audio.player_factory(), 2)
        session['ready'] = True
        check()
        phase = '启动 PTT'
        keyed = True
        await asyncio.wait_for(asyncio.shield(asyncio.wrap_future(audio.cat.request_ptt(who, True, audio_required=False))), 4)
        check()
        await ws.send_json({'type': 'transmitting', 'duration': len(pcm)/96000})
        phase = '播放声卡音频'
        player = session['player']
        started = time.monotonic()
        progress_at = 0
        for offset in range(0, len(pcm), 4800):
            check()
            if (player.returncode is not None or audio.cat.ptt_identity != who
                    or audio.cat.ptt_active_until <= time.monotonic()):
                raise ValueError('SSTV 声卡播放或 PTT 已停止')
            chunk = pcm[offset:offset+4800]
            player.stdin.write(chunk)
            await asyncio.wait_for(player.stdin.drain(), 1)
            if monitor_enabled:
                # Mirror the exact PCM handed to ALSA; the browser applies listening gain.
                await asyncio.wait_for(ws.send_bytes(chunk), 1)
            deadline = started+(offset+len(chunk))/96000
            while time.monotonic() < deadline:
                check()
                await asyncio.sleep(min(.05, deadline-time.monotonic()))
            if time.monotonic() >= progress_at:
                await asyncio.wait_for(ws.send_json({'type': 'progress', 'value': (offset+len(chunk))/len(pcm)}), 1)
                progress_at = time.monotonic()+.5
        check()
        player.stdin.close()
        await asyncio.wait_for(player.wait(), 2)
        if player.returncode:
            raise ValueError('SSTV 声卡播放未正常结束')
    except asyncio.TimeoutError:
        error = f'SSTV {phase}超时，已停止发射'
    except asyncio.CancelledError:
        error = 'SSTV 发射已取消'
    except Exception as exc:
        error = str(exc) or f'SSTV {phase}失败'
    finally:
        session['ready'] = False
        if monitor:
            monitor.cancel()
            await asyncio.gather(monitor, return_exceptions=True)
        if keyed or audio.cat.ptt_identity == who:
            try:
                await asyncio.wait_for(asyncio.shield(asyncio.wrap_future(audio.cat.request_ptt(who, False))), 2)
            except Exception:
                audio.cat.ptt_active_until = time.monotonic()
                error = error or 'SSTV 停止 PTT 未确认，请检查电台状态'
        player = session['player']
        if player and player.returncode is None:
            try:
                player.kill()
            except ProcessLookupError:
                pass
            await player.wait()
        if audio.sessions.get(who) is session:
            del audio.sessions[who]
        try:
            await ws.send_json({'type': 'error', 'message': error} if error else {'type': 'done'})
            await ws.close()
        except Exception:
            pass
