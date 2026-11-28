"""Per-view server SSTV receiver; consumes raw hub PCM independently of listening."""
import asyncio
import time

from .sstv import Decoder


async def serve_receive(ws, who, controller, hub, source='sdr', mode='auto', decoder_factory=Decoder):
    state = controller.dsp_snapshot(who)
    if not state['owned'] or source not in ('sdr', 'rig') or mode not in ('auto', 'M2', 'R36'):
        await ws.close(code=1008)
        return
    if source == 'rig' and state['station_mode'] != 'transceive':
        await ws.close(code=1008)
        return
    decoder = decoder_factory(mode)
    kind = 'rig_pcm' if source == 'rig' else 'audio'
    await ws.accept()
    channel = hub.subscribe(kind)
    stopped = asyncio.Event()
    reset = asyncio.Event()

    async def controls():
        try:
            while True:
                packet = await ws.receive_json()
                if isinstance(packet, dict) and packet.get('type') == 'reset':
                    reset.set()
        except Exception:
            pass
        finally:
            stopped.set()

    monitor = asyncio.create_task(controls())
    epoch = None
    last_status = 0
    last_audio = 0
    drops = getattr(channel, 'drop_count', 0)
    try:
        await ws.send_json({'type': 'ready', 'source': source, 'mode': mode, 'server': True})
        while not stopped.is_set():
            state = controller.dsp_snapshot(who)
            if not state['owned']:
                break
            now = time.monotonic()
            if now-last_status >= 1:
                message = ('发射期间暂停接收' if state['muted'] else
                           '电台音频源离线' if source == 'rig' and not state['rig']['online'] else
                           '等待服务端音频' if now-last_audio > 2 else
                           '服务端正在解码' if decoder.row >= 0 else '有音频 · 等待 SSTV 同步头，可选择接收模式手动同步')
                await ws.send_json({'type': 'status', 'message': message, 'rms_dbfs': round(decoder.rms, 1)})
                last_status = now
            if last_audio and now-last_audio > 1:
                decoder.reset(); epoch = None; last_audio = 0
            if reset.is_set() or (epoch is not None and state['epoch'] != epoch) or drops != getattr(channel, 'drop_count', 0):
                decoder.reset(); epoch = None; reset.clear(); drops = getattr(channel, 'drop_count', 0)
                await ws.send_json({'type': 'notice', 'message': '接收参数变化或音频丢帧，已重置解码器'})
            try:
                packet_epoch, packet = await asyncio.wait_for(channel.get(), .25)
            except asyncio.TimeoutError:
                continue
            current = controller.dsp_snapshot(who)
            if (not current['owned'] or current['muted'] or packet_epoch != current['epoch']
                    or (source == 'rig' and not current['rig']['online'])):
                decoder.reset(); epoch = None
                continue
            if epoch != packet_epoch:
                decoder.reset(); epoch = packet_epoch
            last_audio = time.monotonic()
            events = await asyncio.to_thread(decoder.feed, packet)
            current = controller.dsp_snapshot(who)
            if current['owned'] and not current['muted'] and current['epoch'] == packet_epoch:
                for event in events:
                    await asyncio.wait_for(ws.send_json(event), 2)
    except (RuntimeError, ValueError, asyncio.TimeoutError):
        pass
    finally:
        monitor.cancel()
        await asyncio.gather(monitor, return_exceptions=True)
        hub.unsubscribe(kind, channel)
        try:
            await ws.close()
        except Exception:
            pass
