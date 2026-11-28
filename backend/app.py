import asyncio
import json
import logging
import os
import queue
import re
import secrets
import shutil
import threading
import time
import subprocess
import tempfile
from pathlib import Path
from contextlib import asynccontextmanager
from urllib.parse import urlsplit
from typing import Literal

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .core import Controller, MODES
from .cat_audit import store as cat_audit
from .cat_protocol import available_widths
from .engine import Engine, Hub
from .noise_reduction import RNNoise
from .wiener import Wiener
from .wdsp import EMNR, NNR, NNRCW
from .sdr import get_driver_class, list_drivers, normalize_driver_name
from .streaming import OpusEncoder, pack_spectrum
from .audio_devices import capture_audio_sample, list_audio_devices, play_test_tone, validate_alsa_device
from .rig_audio import RigAudioCapture
from .tx_audio import TxAudio
from .auth import AuthStore, AuthMiddleware, SESSION_COOKIES, SESSION_SECONDS, session_cookie_name
from .proxy_path import ProxyPathMiddleware, route_path
from .ft8 import FT8Service
from .time_service import DEFAULT_AUTO_INTERVAL_SECONDS, TimeManager, validate_settings

ROOT = Path(__file__).resolve().parent.parent
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))


class Tune(BaseModel):
    frequency: int
    mode: str
    width: int


class Acquire(BaseModel):
    force: bool = False


class Power(BaseModel):
    action: Literal["on", "off"]
    mute_speaker: bool = False
    remote_start: bool = False


class PTT(BaseModel):
    active: bool
    source: Literal['microphone', 'digital'] = 'microphone'
    revision: int | None = Field(default=None, ge=0, strict=True)


class CWDecodeConfig(BaseModel):
    tone: int = Field(ge=300, le=1500, strict=True)
    wpm: int = Field(ge=5, le=30, strict=True)
    noise_reduction: bool = False
    decoder: Literal['fldigi', 'morseformer'] = 'fldigi'


class CWMessage(BaseModel):
    text: str = Field(min_length=1, max_length=200)
    wpm: int = Field(default=20, ge=5, le=30, strict=True)


class FT8Profile(BaseModel):
    callsign: str = Field(default='', max_length=16)
    grid: str = Field(default='', max_length=8)
    location: str = Field(default='', max_length=120)
    antenna: str = Field(default='', max_length=120)
    operator: str = Field(default='', max_length=80)
    equipment: str = Field(default='', max_length=120)


class FT8Transmit(BaseModel):
    message: str = Field(min_length=1, max_length=37)
    audio_frequency: int | None = Field(default=None, ge=200, le=2950)


class FT8Active(BaseModel):
    active: bool


class RigPreference(BaseModel):
    key_backlight: int | None = Field(default=None, ge=1, le=15, strict=True)
    lcd_backlight: int | None = Field(default=None, ge=1, le=15, strict=True)
    tx_backlight: int | None = Field(default=None, ge=1, le=15, strict=True)
    ssb_mic_select: Literal['mic', 'rear'] | None = None
    am_mic_select: Literal['mic', 'rear'] | None = None
    fm_mic_select: Literal['mic', 'rear'] | None = None


class RigPreferenceSet(BaseModel):
    local: RigPreference
    remote: RigPreference


class RigPreferenceApply(BaseModel):
    profile: Literal['local', 'remote']


class RFPower(BaseModel):
    watts: int = Field(ge=5, le=100, strict=True)
    confirmation: str | None = None


class TransmitSetting(BaseModel):
    enabled: bool
    trip_id: str | None = None


class StationSetting(BaseModel):
    mode: Literal['receive', 'transceive']


class OutputVolume(BaseModel):
    percent: int = Field(ge=0, le=100, strict=True)


class AudioDeviceSelection(BaseModel):
    rx_device: str = Field(default='', max_length=128)
    tx_device: str = Field(default='', max_length=128)


class AudioRxTest(BaseModel):
    device: str = Field(default='', max_length=128)
    duration: int = Field(default=3, ge=1, le=5, strict=True)


class AudioTxTest(BaseModel):
    device: str = Field(default='', max_length=128)
    frequency: int = Field(default=1000, ge=300, le=3000, strict=True)
    duration: float = Field(default=1.5, ge=0.5, le=3.0)


class DNRSetting(BaseModel):
    enabled: bool
    level: int = Field(ge=1, le=15, strict=True)


class FrontendSetting(BaseModel):
    feature: Literal['ipo', 'att']
    enabled: bool


class LoginCredentials(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1)


class AuthSetting(BaseModel):
    current_password: str = Field(min_length=1)
    username: str = Field(min_length=1, max_length=64, pattern=r'^\S+$')
    password: str = Field(min_length=1)


class GuestSetting(BaseModel):
    enabled: bool = False
    username: str = Field(min_length=1, max_length=64, pattern=r'^\S+$')
    password: str = Field(default='', max_length=1024)
    can_transmit: bool = False
    max_power: int = Field(default=5, ge=5, le=100, strict=True)


class TimeSettings(BaseModel):
    ntp_server: str = Field(min_length=1, max_length=253)
    timezone: str = Field(min_length=1, max_length=100)


def create_app():
    data_dir = Path(os.environ['DATA_DIR']) if os.getenv('DATA_DIR') else None
    if os.getenv("SETTINGS_FILE"):
        settings_path = Path(os.environ["SETTINGS_FILE"])
    elif data_dir is not None:
        settings_path = data_dir / 'receiver.json'
    else:
        settings_path = None
    storage_dir = settings_path.parent if settings_path else (data_dir or Path('/data'))
    controller = Controller(demo=os.getenv("DEMO", "0") == "1",
                            display_path=settings_path.with_name('display.json') if settings_path else None)
    sdr_driver = normalize_driver_name(os.getenv('SDR_DRIVER', 'airspyhf'))
    sdr_args = os.getenv('SDR_DEVICE_ARGS', '').strip()
    driver_cls = get_driver_class(sdr_driver)
    controller.set_sdr_ranges(driver_cls.frequency_ranges)
    sdr_settings_path = settings_path.with_name('sdr.json') if settings_path else None
    legacy_airspy_path = settings_path.with_name('airspy.json') if settings_path else None
    transmit_path = (Path(os.environ['TRANSMIT_CONFIG_FILE']) if os.getenv('TRANSMIT_CONFIG_FILE')
                     else settings_path.with_name('transmit.json') if settings_path else None)
    station_path = settings_path.with_name('station.json') if settings_path else None
    output_path = settings_path.with_name('usb-output.json') if settings_path else None
    audio_devices_path = settings_path.with_name('audio-devices.json') if settings_path else None
    output_lock = asyncio.Lock()
    audio_test_lock = asyncio.Lock()
    auth_path = Path(os.getenv('AUTH_CONFIG_FILE', str(storage_dir / 'auth.json')))
    auth = AuthStore(auth_path)
    controller.receiver_policy = auth.receiver_policy
    time_manager = TimeManager(storage_dir / 'time.json' if settings_path or data_dir else None)
    ft8_path = storage_dir / 'ft8.json'
    ft8_log_path = storage_dir / 'ft8-log.sqlite3'
    ft8 = FT8Service(ft8_log_path, ft8_path, lambda: controller.snapshot(), clock=time_manager.now)
    controller.transmit_path = transmit_path
    if transmit_path and transmit_path.exists():
        try:
            controller.transmit_enabled = json.loads(transmit_path.read_text()).get('enabled') is True
        except (ValueError, TypeError, AttributeError, OSError):
            logging.getLogger(__name__).warning('忽略无效的发射许可配置；发射保持关闭')
    if controller.transmit_trip_path and controller.transmit_trip_path.exists():
        controller.transmit_enabled = False
        try:
            trip = json.loads(controller.transmit_trip_path.read_text())
            controller.transmit_trip = trip if isinstance(trip, dict) and isinstance(trip.get('reason'), str) else {'reason': '驻波保护已锁定发射许可'}
        except (ValueError, OSError):
            controller.transmit_trip = {'reason': '驻波保护已锁定发射许可'}
        if not isinstance(controller.transmit_trip.get('id'), str):
            controller.transmit_trip['id'] = secrets.token_hex(12)
    controller.station_mode = 'transceive' if controller.transmit_enabled else 'receive'
    if station_path and station_path.exists():
        try:
            controller.station_mode = StationSetting(**json.loads(station_path.read_text())).mode
        except (ValueError, TypeError, OSError):
            logging.getLogger(__name__).warning('忽略无效的控制台模式配置')
    sample_rate_env = os.getenv('SAMPLE_RATE', '').strip()
    preferred_rate = int(sample_rate_env) if sample_rate_env else driver_cls.default_sample_rate
    sdr_settings = driver_cls.default_settings(sample_rate=preferred_rate)
    if sdr_settings_path and sdr_settings_path.exists():
        try:
            saved_sdr = json.loads(sdr_settings_path.read_text())
            if isinstance(saved_sdr, dict) and saved_sdr.get('driver') == sdr_driver and isinstance(saved_sdr.get('settings'), dict):
                sdr_settings = driver_cls.validate_settings(saved_sdr['settings'])
            elif isinstance(saved_sdr, dict) and 'driver' not in saved_sdr:
                sdr_settings = driver_cls.validate_settings(saved_sdr)
        except (ValueError, TypeError, OSError):
            logging.getLogger(__name__).warning('忽略无效的 SDR 设置文件')
    elif sdr_driver == 'airspyhf' and legacy_airspy_path and legacy_airspy_path.exists():
        try:
            sdr_settings = driver_cls.validate_settings(json.loads(legacy_airspy_path.read_text()))
        except (ValueError, TypeError, OSError):
            logging.getLogger(__name__).warning('忽略无效的历史 Airspy 设置文件')
    if settings_path and settings_path.exists():
        try:
            saved = Tune(**json.loads(settings_path.read_text()))
            # Validate with an isolated controller; no hardware or ownership is opened.
            validation = Controller()
            validation.set_sdr_ranges(driver_cls.frequency_ranges)
            validation.acquire("settings")
            validation.tune("settings", **saved.model_dump())
            controller.remote = saved.model_dump()
        except (ValueError, TypeError, OSError):
            logging.getLogger(__name__).warning("忽略无效的接收设置文件")

    @asynccontextmanager
    async def lifespan(app):
        with controller.lock:
            pass  # Publish startup settings before receive threads start.
        await asyncio.to_thread(auth.initialize)
        hub = Hub(asyncio.get_running_loop())
        engine = Engine(controller, hub, os.getenv("CAT_PORT", ""), int(os.getenv("CAT_BAUD", "38400")),
                        preferred_rate, settings=sdr_settings, settings_path=sdr_settings_path,
                        sdr_driver=sdr_driver, sdr_args=sdr_args)
        app.state.hub, app.state.engine = hub, engine
        engine.ft8 = ft8
        rx_device_initial = os.getenv('RIG_AUDIO_DEVICE', '').strip()
        tx_device_initial = os.getenv('RIG_TX_AUDIO_DEVICE', '').strip()
        if audio_devices_path and audio_devices_path.exists():
            try:
                saved_audio = json.loads(audio_devices_path.read_text())
                if isinstance(saved_audio, dict):
                    if 'rx_device' in saved_audio:
                        rx_device_initial = validate_alsa_device(saved_audio.get('rx_device', ''))
                    if 'tx_device' in saved_audio:
                        tx_device_initial = validate_alsa_device(saved_audio.get('tx_device', ''))
            except (ValueError, TypeError, OSError):
                logging.getLogger(__name__).warning('忽略无效的电台声卡配置文件，回退到环境变量默认值')
        app.state.tx_audio = TxAudio(controller, engine.cat, tx_device_initial)
        engine.cat.tx_audio_ready = app.state.tx_audio.ready
        if output_path and output_path.exists():
            try:
                saved_output = OutputVolume(**json.loads(output_path.read_text()))
                await app.state.tx_audio.set_mixer_volume(saved_output.percent)
            except (ValueError, TypeError, OSError):
                logging.getLogger(__name__).warning('恢复 USB 输出音量失败，保留声卡当前设置')
        engine.start()
        rig_audio = RigAudioCapture(controller, hub, rx_device_initial)
        app.state.rig_audio = rig_audio
        rig_audio.start()
        async def expire_leases():
            while True:
                await asyncio.to_thread(controller.expire)
                await asyncio.sleep(.5)
        reaper = asyncio.create_task(expire_leases())

        async def auto_calibrate_clock():
            interval = max(60.0, float(os.getenv('NTP_AUTO_INTERVAL_SECONDS', str(DEFAULT_AUTO_INTERVAL_SECONDS))))
            await asyncio.sleep(5)
            while True:
                try:
                    if not controller.demo and not controller.snapshot().get('rig', {}).get('tx'):
                        async with time_lock:
                            await asyncio.wait_for(asyncio.to_thread(time_manager.sync, auto=True), timeout=9)
                except Exception:
                    logging.getLogger(__name__).debug('自动 NTP 校准跳过或失败，继续使用当前时钟', exc_info=True)
                await asyncio.sleep(interval)

        clock_task = asyncio.create_task(auto_calibrate_clock()) if os.getenv('NTP_AUTO_CALIBRATE', '1') != '0' else None
        try:
            yield
        finally:
            reaper.cancel()
            if clock_task:
                clock_task.cancel()
            for task in (reaper, clock_task):
                if task:
                    try:
                        await task
                    except asyncio.CancelledError:
                        pass
            try:
                await asyncio.to_thread(auth.flush)
            except OSError:
                logging.getLogger(__name__).exception('停止服务时保存登录会话失败')
            await asyncio.to_thread(rig_audio.close)
            await asyncio.to_thread(engine.close)

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.controller = controller
    app.state.auth = auth
    app.state.time_manager = time_manager
    app.add_middleware(AuthMiddleware, store=auth)

    time_lock = asyncio.Lock()

    @app.get('/api/time')
    async def server_clock():
        started = time.monotonic()
        result = time_manager.status()
        return {**result, 'processing_ms': (time.monotonic() - started) * 1000}

    @app.post('/api/time/check')
    async def check_time():
        async with time_lock:
            try:
                return await asyncio.wait_for(asyncio.to_thread(time_manager.check), timeout=9)
            except (ValueError, OSError, TimeoutError) as exc:
                raise HTTPException(502, str(exc) or 'NTP 测量超时') from exc

    @app.post('/api/time/settings')
    async def save_time(data: TimeSettings):
        async with time_lock:
            try:
                validate_settings(data.ntp_server, data.timezone)
                return await asyncio.to_thread(time_manager.configure, data.ntp_server, data.timezone)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            except OSError as exc:
                raise HTTPException(503, f'保存时间配置失败：{exc}') from exc

    @app.post('/api/time/sync')
    async def sync_time():
        async with time_lock:
            if controller.snapshot().get('rig', {}).get('tx'):
                raise HTTPException(409, '正在发射，请结束发射后再校准时间')
            try:
                return await asyncio.wait_for(asyncio.to_thread(time_manager.sync, auto=False), timeout=9)
            except (ValueError, OSError, TimeoutError) as exc:
                raise HTTPException(502, str(exc) or 'NTP 校准超时') from exc

    def receiver_identity(client):
        # Authenticated requests still need a browser-specific receiver lease.
        if re.fullmatch(r"[0-9a-f]{32}", client):
            return client
        return None

    def require_receiver(request):
        who = receiver_identity(request.headers.get("x-receiver-client", ""))
        if not who:
            raise HTTPException(400, "请刷新独立接收页面后重新操作")
        return who

    def valid_origin(headers):
        origin = headers.get("origin")
        if not origin:
            return False
        parsed = urlsplit(origin)
        return parsed.scheme in ("http", "https") and parsed.netloc == headers.get("host")

    @app.middleware("http")
    async def origin_guard(request, call_next):
        if request.method in ("POST", "PUT", "DELETE", "PATCH"):
            if not valid_origin(request.headers):
                return JSONResponse({"detail": "仅接受同源控制请求"}, status_code=403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; worker-src 'self'; object-src 'none'"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        return response

    # Must wrap authentication so redirects and cookies receive the prefix too.
    app.add_middleware(ProxyPathMiddleware, allowed_prefix=os.getenv('PROXY_BASE_PATH', '/radio'))

    def html_page(name, request):
        prefix = request.scope.get('root_path', '')
        page = (ROOT / 'static' / name).read_text()
        page = page.replace('<head>', f'<head><meta name="station-base" content="{prefix}"><script src="/static/base-path.js?v=1" defer></script>', 1)
        if prefix:
            def scoped_attribute(match):
                attribute, path = match.groups()
                target = path if path == prefix or path.startswith(prefix+'/') else prefix+path
                return f'{attribute}="{target}"'
            page = re.sub(r'\b(href|src|action)="(/[^\"]*)"', scoped_attribute, page)
        return page

    @app.get("/health")
    def health():
        state = controller.snapshot()
        return {"application": "ok", "devices": "ok" if state["ready"] else "degraded", "demo": state["demo"]}

    def session_response(token, request):
        response = JSONResponse({'ok': True})
        secure = request.url.scheme == 'https' or request.headers.get('origin', '').startswith('https://')
        response.set_cookie(session_cookie_name(secure), token, max_age=SESSION_SECONDS, httponly=True,
                            secure=secure, samesite='strict', path=request.scope.get('root_path', '')+'/')
        response.headers['Cache-Control'] = 'no-store'
        return response

    @app.get('/login')
    def login_page(request: Request):
        return HTMLResponse(html_page('login.html', request))

    @app.post('/api/auth/login')
    def login(body: LoginCredentials, request: Request):
        try:
            token = auth.login(body.username, body.password)
        except ValueError as error:
            raise HTTPException(429, str(error)) from error
        if not token:
            raise HTTPException(401, '账号或密码不正确')
        return session_response(token, request)

    def release_remote():
        with controller.lock:
            if controller.owner:
                controller.release(controller.owner)
            app.state.engine.cat.ptt_active_until = 0.0 if not app.state.engine.cat.ptt_identity else time.monotonic()

    @app.post('/api/auth/logout')
    def logout(request: Request):
        auth.revoke(request.cookies.get(name) for name in SESSION_COOKIES)
        release_remote()
        response = JSONResponse({'ok': True})
        secure = request.url.scheme == 'https' or request.headers.get('origin', '').startswith('https://')
        for name in SESSION_COOKIES:
            response.delete_cookie(name, path=request.scope.get('root_path', '')+'/',
                                   secure=secure, httponly=True, samesite='strict')
        return response

    @app.get('/api/auth/me')
    def auth_me(request: Request):
        return request.scope.get('station_permissions', {'role': 'admin', 'can_transmit': True, 'max_power': 100})

    @app.get('/api/auth/guest')
    def get_guest():
        return {key: value for key, value in auth.config.get('guest', {}).items() if key != 'password_hash'}

    @app.post('/api/auth/guest')
    def set_guest(body: GuestSetting):
        try:
            auth.set_guest(body.model_dump())
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
        except OSError:
            raise HTTPException(503, '访客配置保存失败') from None
        release_remote()
        return get_guest()

    @app.get('/api/auth/settings')
    def get_auth_settings():
        return {'username': auth.config['username'], 'config_file': str(auth.path)}

    @app.post('/api/auth/settings')
    def set_auth_settings(body: AuthSetting, request: Request):
        try:
            token = auth.change(body.current_password, body.username, body.password)
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
        except OSError:
            raise HTTPException(503, '认证配置保存失败') from None
        release_remote()
        return session_response(token, request)

    def session_state(state, scope):
        permissions = scope.get('station_permissions')
        if permissions:
            state = {**state, 'permissions': permissions,
                     'transmit_enabled': state['transmit_enabled'] and permissions['can_transmit']}
        return state

    @app.get("/api/state")
    def state(request: Request):
        return session_state(controller.snapshot(receiver_identity(request.headers.get("x-receiver-client", ""))), request.scope)

    @app.get('/api/sdr/drivers')
    def get_sdr_drivers():
        return {'active': sdr_driver, 'drivers': list_drivers()}

    @app.get('/api/sdr/settings')
    @app.get('/api/airspy/settings')
    def get_sdr_settings():
        state = controller.snapshot()
        active_settings = state['sdr'].get('config', state['sdr'].get('airspy_config', app.state.engine.settings.copy()))
        return {
            'driver': state['sdr'].get('driver', sdr_driver),
            'settings': active_settings,
            'schema': state['sdr'].get('settings_schema', driver_cls.settings_schema()),
            'sdr': state['sdr'],
            'demo': state['demo'],
            'transmit_enabled': state['transmit_enabled'],
            'transmit_trip': state['transmit_trip'],
            'transmit_configurable': transmit_path is not None,
            'station_mode': state['station_mode'],
            'station_configurable': station_path is not None,
        }

    @app.get('/api/audio/devices')
    async def get_audio_devices():
        devices = await asyncio.to_thread(list_audio_devices)
        rig_audio = getattr(app.state, 'rig_audio', None)
        tx_audio_svc = getattr(app.state, 'tx_audio', None)
        return {
            'rx_device': rig_audio.device if rig_audio else os.getenv('RIG_AUDIO_DEVICE', '').strip(),
            'tx_device': tx_audio_svc.device if tx_audio_svc else os.getenv('RIG_TX_AUDIO_DEVICE', '').strip(),
            'capture': devices['capture'],
            'playback': devices['playback'],
            'rx_status': rig_audio.status if rig_audio else {'online': False, 'error': ''},
            'configurable': audio_devices_path is not None or bool(rig_audio or tx_audio_svc),
            'demo': controller.demo,
        }

    @app.post('/api/audio/devices')
    async def set_audio_devices(body: AudioDeviceSelection):
        try:
            rx_device = validate_alsa_device(body.rx_device)
            tx_device = validate_alsa_device(body.tx_device)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        async with output_lock:
            rig_audio = getattr(app.state, 'rig_audio', None)
            tx_audio_svc = getattr(app.state, 'tx_audio', None)
            current_tx = tx_audio_svc.device if tx_audio_svc else ''
            if tx_device != current_tx:
                if controller.rig.tx is True or (tx_audio_svc and tx_audio_svc.sessions):
                    raise HTTPException(409, '正在发射或存在活跃发射音频链路，请先停止后再切换发射声卡')
            if audio_devices_path is not None:
                try:
                    audio_devices_path.parent.mkdir(parents=True, exist_ok=True)
                    temporary = audio_devices_path.with_suffix('.tmp')
                    temporary.write_text(json.dumps({'rx_device': rx_device, 'tx_device': tx_device}))
                    temporary.replace(audio_devices_path)
                except OSError as error:
                    raise HTTPException(503, f'声卡配置保存失败：{error}') from error
            if rig_audio:
                rig_audio.set_device(rx_device)
            if tx_audio_svc:
                try:
                    tx_audio_svc.set_device(tx_device)
                except ValueError as error:
                    raise HTTPException(409, str(error)) from error
        return await get_audio_devices()

    @app.post('/api/audio/test/rx')
    async def test_rx_audio(body: AudioRxTest):
        rig_audio = getattr(app.state, 'rig_audio', None)
        target = body.device.strip() or (rig_audio.device if rig_audio else '')
        try:
            if not controller.demo:
                target = validate_alsa_device(target)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        async with audio_test_lock:
            if rig_audio and not controller.demo:
                await asyncio.to_thread(rig_audio.pause_for_test)
            try:
                wav_bytes, level = await capture_audio_sample(target, duration=body.duration, demo=controller.demo)
            except ValueError as error:
                raise HTTPException(409, str(error)) from error
            finally:
                if rig_audio and not controller.demo:
                    rig_audio.resume_after_test()
        return Response(
            wav_bytes,
            media_type='audio/wav',
            headers={
                'Cache-Control': 'no-store',
                'X-Audio-Rms-Dbfs': str(level['rms_dbfs']),
                'X-Audio-Peak-Dbfs': str(level['peak_dbfs']),
                'X-Audio-Clipping': '1' if level['clipping'] else '0',
            },
        )

    @app.post('/api/audio/test/tx')
    async def test_tx_audio(body: AudioTxTest):
        tx_audio_svc = getattr(app.state, 'tx_audio', None)
        if controller.rig.tx is True or (tx_audio_svc and tx_audio_svc.sessions):
            raise HTTPException(409, '当前正在发射或发射音频链路占用，禁止播放声卡测试音')
        target = body.device.strip() or (tx_audio_svc.device if tx_audio_svc else '')
        try:
            if not controller.demo:
                target = validate_alsa_device(target)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        async with audio_test_lock:
            try:
                return await play_test_tone(target, frequency=body.frequency, duration=body.duration, demo=controller.demo)
            except ValueError as error:
                raise HTTPException(409, str(error)) from error

    @app.get('/api/audio/output/settings')
    async def get_output_settings():
        async with output_lock:
            mixer = await app.state.tx_audio.mixer_status()
            return {'device': app.state.tx_audio.device, 'mixer': mixer,
                    'configurable': output_path is not None and mixer is not None}

    @app.post('/api/audio/output/settings')
    async def set_output_settings(body: OutputVolume):
        if output_path is None:
            raise HTTPException(409, '当前未配置持久化路径')
        async with output_lock:
            previous = await app.state.tx_audio.mixer_status()
            try:
                actual = await app.state.tx_audio.set_mixer_volume(body.percent)
                output_path.parent.mkdir(parents=True, exist_ok=True)
                temporary = output_path.with_suffix('.tmp')
                temporary.write_text(json.dumps({'percent': 0 if actual['muted'] else actual['percent']}))
                temporary.replace(output_path)
            except (ValueError, OSError) as error:
                if previous:
                    try:
                        await app.state.tx_audio.set_mixer_volume(previous['percent'], previous['muted'])
                    except (ValueError, OSError):
                        logging.getLogger(__name__).warning('回退 USB 输出音量失败')
                raise HTTPException(503, str(error)) from error
            return {'device': app.state.tx_audio.device, 'mixer': actual, 'configurable': True}

    @app.post('/api/station/settings')
    def set_station_settings(body: StationSetting):
        if station_path is None:
            raise HTTPException(409, '当前未配置持久化路径')
        def apply_mode():
            with controller.lock:
                station_path.parent.mkdir(parents=True, exist_ok=True)
                temporary = station_path.with_suffix('.tmp')
                temporary.write_text(json.dumps(body.model_dump()))
                temporary.replace(station_path)
                controller.station_mode = body.mode
                controller.epoch += 1
        try:
            if body.mode == 'receive':
                apply_mode()  # Safety revocation must not wait behind a CAT read.
            else:
                app.state.engine.cat.call_control(apply_mode)
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
        except OSError as error:
            raise HTTPException(503, '保存控制台模式失败') from error
        if body.mode == 'receive' and (controller.rig.tx or app.state.engine.cat.ptt_identity):
            try:
                app.state.engine.cat.request_ptt('', False)
            except ValueError:
                app.state.engine.cat.ptt_active_until = time.monotonic()
        return {'mode': controller.station_mode}

    @app.post('/api/transmit/settings')
    def set_transmit_settings(body: TransmitSetting):
        if transmit_path is None:
            raise HTTPException(503, '没有可写的持久化配置路径，发射许可保持关闭')
        try:
            if body.enabled:
                app.state.engine.cat.call_control(lambda: controller.set_transmit_permission(True, body.trip_id))
            else:
                controller.set_transmit_permission(False, body.trip_id)
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
        except OSError as error:
            raise HTTPException(503, f'无法保存发射许可配置：{error}') from error
        if not body.enabled and controller.rig.tx is True:
            try:
                future = app.state.engine.cat.request_ptt('', False)
                future.result(timeout=2)
            except Exception as error:
                raise HTTPException(503, f'发射许可已关闭；回到接收的指令仍在重试：{error}') from error
        return {'enabled': controller.transmit_enabled, 'configurable': True}

    @app.post('/api/rig/power')
    async def rig_power(body: Power, request: Request):
        if body.action == "on" and not request.scope.get("station_permissions", {}).get("can_transmit", True):
            raise HTTPException(403, "访客没有发射权限，不能打开 FT-891")
        if controller.demo:
            raise HTTPException(409, '模拟模式不能控制电台电源')
        try:
            future = app.state.engine.cat.request_power(body.action, mute_speaker=body.mute_speaker,
                                                      remote_start=body.remote_start)
            return await asyncio.wait_for(asyncio.shield(asyncio.wrap_future(future)), timeout=6)
        except asyncio.TimeoutError:
            future.cancel()
            raise HTTPException(503, 'CAT 电源操作超时，请查看电台实际状态后再操作')
        except ValueError as error:
            raise HTTPException(409, str(error)) from error

    power_confirmations = {}

    @app.post('/api/rig/rf-power')
    async def rig_rf_power(body: RFPower, request: Request):
        who = require_receiver(request)
        permissions = request.scope.get("station_permissions", {})
        if not permissions.get("can_transmit", True) or body.watts > permissions.get("max_power", 100):
            raise HTTPException(403, "超出访客发射权限或最大功率")
        s = controller.snapshot(who)
        if s['demo'] or not s['owned'] or not s['rig']['online'] or s['rig']['tx'] is not False:
            raise HTTPException(409, '请在持有控制权且电台处于接收状态时设置功率')
        if s['rig']['mode'] == 'AM' and body.watts > 25:
            raise HTTPException(409, 'AM 模式最大 25 W')
        now = time.monotonic()
        for key in list(power_confirmations):
            if power_confirmations[key][1] < now:
                del power_confirmations[key]
        if body.watts == 100:
            pending = power_confirmations.pop(who, None)
            if not pending or pending[1] < now or body.confirmation != pending[0] or pending[2] != s['epoch']:
                token = secrets.token_urlsafe(24)
                power_confirmations[who] = (token, now + 5, s['epoch'])
                return {'requires_confirmation': True, 'confirmation': token}
        else:
            power_confirmations.pop(who, None)
        try:
            future = app.state.engine.cat.request_rf_power(who, body.watts)
            return await asyncio.wait_for(asyncio.shield(asyncio.wrap_future(future)), timeout=4)
        except asyncio.TimeoutError:
            future.cancel()
            raise HTTPException(503, '功率设置超时，请查看电台回读值')
        except ValueError as error:
            raise HTTPException(409, str(error)) from error

    @app.post('/api/rig/frontend')
    async def set_frontend(body: FrontendSetting, request: Request):
        who = require_receiver(request)
        future = None
        try:
            future = app.state.engine.cat.request_frontend(who, body.feature, body.enabled)
            await asyncio.wait_for(asyncio.shield(asyncio.wrap_future(future)), 4)
        except asyncio.TimeoutError:
            if future: future.cancel()
            raise HTTPException(503, 'IPO / ATT 设置超时') from None
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
        return controller.snapshot(who)

    @app.post('/api/rig/dnr')
    async def set_dnr(body: DNRSetting, request: Request):
        who = require_receiver(request)
        future = None
        try:
            future = app.state.engine.cat.request_dnr(who, body.enabled, body.level)
            await asyncio.wait_for(asyncio.shield(asyncio.wrap_future(future)), 4)
        except asyncio.TimeoutError:
            if future: future.cancel()
            raise HTTPException(503, 'DNR 设置超时') from None
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
        return controller.snapshot(who)

    @app.post('/api/rig/ptt')
    async def rig_ptt(body: PTT, request: Request):
        who = require_receiver(request)
        if body.active and not request.scope.get("station_permissions", {}).get("can_transmit", True):
            raise HTTPException(403, "访客没有发射权限")
        if controller.demo:
            raise HTTPException(409, '模拟模式不能控制发射')
        if body.active and not controller.transmit_enabled:
            raise HTTPException(409, '发射功能未在配置页启用')
        if body.active and controller.station_mode != 'transceive':
            raise HTTPException(409, '仅接收模式禁止发射，请先切换为收发模式')
        mode = controller.snapshot(who)['receiver']['mode']
        needs_audio = mode != 'CW' and body.source == 'microphone'
        if body.active and not needs_audio and mode not in ('CW', 'USB'):
            raise HTTPException(409, '当前语音模式需要开启麦克风')
        if body.active and needs_audio and (not getattr(app.state, 'tx_audio', None)
                                          or not app.state.tx_audio.ready(who)):
            raise HTTPException(409, '请先建立麦克风发射音频链路，并配置 RIG_TX_AUDIO_DEVICE')
        try:
            options = {}
            if body.active and not needs_audio:
                options['audio_required'] = False
            if body.active and body.revision is not None:
                options['expected_revision'] = body.revision
            future = app.state.engine.cat.request_ptt(who, body.active, **options)
            return await asyncio.wait_for(asyncio.shield(asyncio.wrap_future(future)), timeout=4)
        except asyncio.TimeoutError:
            future.cancel()
            if body.active:
                # A running Future cannot be cancelled. Explicit RX also sets
                # the cancellation event checked immediately before TX1.
                try:
                    app.state.engine.cat.request_ptt(who, False)
                except ValueError:
                    app.state.engine.cat.ptt_cancel.set()
            raise HTTPException(503, 'PTT 操作超时，已取消发射请求，请确认电台状态')
        except ValueError as error:
            raise HTTPException(409, str(error)) from error

    @app.post('/api/receiver/cw/config')
    def cw_decode_config(body: CWDecodeConfig, request: Request):
        who = require_receiver(request)
        if not controller.dsp_snapshot(who)['owned']:
            raise HTTPException(409, '请先取得接收控制权')
        try:
            app.state.engine.cw_receive.configure(body.tone, body.wpm,
                                                  body.noise_reduction, body.decoder)
        except OSError as error:
            raise HTTPException(503, f'解码配置保存失败：{error}') from error
        return dict(tone=body.tone, wpm=body.wpm,
                    noise_reduction=body.noise_reduction, decoder=body.decoder)

    @app.post('/api/receiver/cw/clear')
    def cw_decode_clear(request: Request):
        if not controller.dsp_snapshot(require_receiver(request))['owned']:
            raise HTTPException(409, '请先取得接收控制权')
        app.state.engine.cw_receive.clear()
        return {'status': '已清除'}

    @app.get('/api/ft8/settings')
    def get_ft8_settings():
        return ft8.profile.copy()

    @app.post('/api/ft8/settings')
    def set_ft8_settings(body: FT8Profile):
        try:
            return ft8.update_profile(body.model_dump())
        except OSError as error:
            raise HTTPException(503, f'FT8 资料保存失败：{error}') from error

    @app.post('/api/ft8/active')
    def set_ft8_active(body: FT8Active, request: Request):
        who = require_receiver(request)
        if body.active and not controller.dsp_snapshot(who)['owned']:
            raise HTTPException(409, '请先取得接收控制权')
        ft8.set_active(body.active)
        return ft8.state()

    @app.get('/api/ft8/state')
    def get_ft8_state():
        return ft8.state()

    @app.get('/api/ft8/log')
    def get_ft8_log():
        return {'records': ft8.log()}

    @app.get('/api/ft8/log.adi')
    def export_ft8_adif():
        return Response(
            ft8.export_adif(),
            media_type='text/plain; charset=utf-8',
            headers={
                'Content-Disposition': 'attachment; filename="ft8-qso-log.adi"',
                'Cache-Control': 'no-store',
            },
        )

    @app.post('/api/ft8/encode')
    def encode_ft8(body: dict, request: Request):
        who = require_receiver(request)
        current = session_state(controller.snapshot(who), request.scope)
        if not current['owned'] or not current['transmit_enabled'] or current['station_mode'] != 'transceive' or current['receiver']['mode'] != 'USB' or current['demo']:
            raise HTTPException(409, '当前未满足 FT8 发射条件')
        message = str(body.get('message', '')).strip().upper()
        frequency = int(body.get('audio_frequency', 1500))
        if not message or len(message) > 37 or not 200 <= frequency <= 2950:
            raise HTTPException(400, 'FT8 报文或音频频率无效')
        try:
            with tempfile.NamedTemporaryFile(suffix='.wav') as output:
                encoder_bin = os.getenv('FT8_ENCODE_BIN') or shutil.which('ft8-encode') or '/usr/local/bin/ft8-encode'
                result = subprocess.run([encoder_bin, message, output.name, str(frequency)], capture_output=True, text=True, timeout=4)
                if result.returncode:
                    raise ValueError(result.stderr.strip() or '该报文格式暂不支持')
                output.seek(0)
                from fastapi.responses import Response
                return Response(output.read(), media_type='audio/wav')
        except (OSError, subprocess.SubprocessError, ValueError) as error:
            raise HTTPException(400, f'FT8 编码失败：{error}') from error

    @app.post('/api/ft8/transmitted')
    def record_ft8_transmission(body: FT8Transmit, request: Request):
        who = require_receiver(request)
        snapshot = controller.snapshot(who)
        if not snapshot['owned'] or not snapshot['transmit_enabled'] or snapshot['station_mode'] != 'transceive':
            raise HTTPException(409, 'FT8 发射未获授权')
        ft8.record_transmission(body.message, snapshot, audio_frequency=body.audio_frequency)
        return {'status': 'recorded'}

    @app.post('/api/rig/cw')
    async def send_cw(body: CWMessage, request: Request):
        who = require_receiver(request)
        if controller.demo:
            raise HTTPException(409, '模拟模式不能控制发射')
        future = None
        try:
            future = app.state.engine.cat.request_cw(who, body.text, body.wpm)
            return await asyncio.wait_for(asyncio.shield(asyncio.wrap_future(future)), 65)
        except (asyncio.TimeoutError, asyncio.CancelledError):
            app.state.engine.cat.stop_cw(who)
            if future: future.cancel()
            raise HTTPException(503, 'CW 发送超时或连接中断，已请求停止') from None
        except ValueError as error:
            raise HTTPException(409, str(error)) from error

    @app.post('/api/rig/cw/stop')
    def stop_cw(request: Request):
        app.state.engine.cat.stop_cw(require_receiver(request))
        return {'ok':True}

    @app.post('/api/display/wake')
    def wake_local_display():
        try:
            controller.set_local_display_suppressed(False)
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
        return {'local_display_suppressed': controller.local_display_suppressed}

    @app.post('/api/sdr/settings')
    @app.post('/api/airspy/settings')
    async def set_sdr_settings(body: dict):
        state = controller.snapshot()
        try:
            validated = app.state.engine.driver_cls.validate_settings(body)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        if validated['sample_rate'] not in state['sdr'].get('supported_rates', []):
            raise HTTPException(400, '采样率不在当前设备支持的列表中')
        if state['demo']:
            raise HTTPException(409, '模拟模式不能修改硬件参数')
        try:
            future = app.state.engine.request_settings(validated)
            await asyncio.wait_for(asyncio.shield(asyncio.wrap_future(future)), timeout=20)
        except asyncio.TimeoutError:
            future.cancel()
            raise HTTPException(503, '应用参数超时，请刷新配置页查看实际参数')
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
        return get_sdr_settings()

    @app.get('/api/rig/profiles')
    def get_rig_profiles():
        result = controller.rig_profiles.snapshot()
        state = controller.snapshot()
        result.update(active='remote' if state['local_display_suppressed'] else 'local',
                      online=state['rig']['online'], tx=state['rig']['tx'], demo=state['demo'],
                      actual=dict(dimmer=state['rig']['dimmer'], mic_select=state['rig']['mic_select']))
        return result

    @app.post('/api/rig/profiles')
    def save_rig_profiles(body: RigPreferenceSet):
        if any(value is None for value in body.remote.model_dump().values()):
            raise HTTPException(422, '请完整填写远程操作配置')
        try:
            controller.rig_profiles.save(body.model_dump())
        except OSError as error:
            raise HTTPException(503, f'配置保存失败：{error}') from error
        app.state.engine.cat.retry_event.set()
        return get_rig_profiles()

    @app.post('/api/rig/profiles/apply')
    def apply_rig_profiles(body: RigPreferenceApply):
        if body.profile == 'local' and any(value is None for value in controller.rig_profiles.snapshot()['profiles']['local'].values()):
            raise HTTPException(409, '本地操作配置尚未完整记忆，请先填写并保存本地操作配置')
        state = controller.snapshot()
        if state['demo'] or not state['rig']['online'] or state['rig']['tx'] is not False:
            raise HTTPException(409, '请在电台在线并确认接收时切换操作配置')
        try:
            controller.set_local_display_suppressed(body.profile == 'remote')
            with controller.rig_profiles.lock:
                controller.rig_profiles.applied = None
        except ValueError as error:
            raise HTTPException(503, str(error)) from error
        app.state.engine.cat.retry_event.set()
        return get_rig_profiles()

    @app.get('/api/rig/operations')
    def cat_operations():
        return cat_audit.snapshot()

    @app.get('/settings')
    def settings_page(request: Request):
        return HTMLResponse(html_page('settings.html', request))

    def control(action, who):
        try:
            action(who)
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
        return controller.snapshot(who)

    @app.post("/api/receiver/acquire")
    def acquire(body: Acquire, request: Request):
        who = require_receiver(request)
        if body.force:
            # Revoke immediately, even if a serial read is pending before TX1.
            with controller.lock:
                if controller.owner and controller.owner != who:
                    controller.release(controller.owner)
        return control(lambda identity: controller.acquire(identity, force=body.force), who)

    @app.post("/api/receiver/heartbeat")
    def heartbeat(request: Request):
        return control(controller.heartbeat, require_receiver(request))

    @app.post("/api/receiver/release")
    def release(request: Request):
        # Safety revocation bypasses normal FIFO traffic, like the PTT watchdog.
        controller.release(require_receiver(request))
        return controller.snapshot(require_receiver(request))

    @app.post("/api/receiver/tune")
    async def tune(body: Tune, request: Request):
        who = require_receiver(request)
        try:
            # Commit the SDR target immediately; CAT follows on its own thread.
            controller.tune(who, **body.model_dump())
            app.state.engine.cat.retry_event.set()
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
        result = controller.snapshot(who)
        if settings_path:
            import json
            try:
                with controller.lock:
                    settings_path.parent.mkdir(parents=True, exist_ok=True)
                    temporary = settings_path.with_suffix(".tmp")
                    temporary.write_text(json.dumps(controller.remote))
                    temporary.replace(settings_path)
            except OSError:
                logging.getLogger(__name__).exception("接收设置保存失败；本次调谐仍然有效")
        return result

    @app.websocket("/ws/spectrum")
    async def spectra(ws: WebSocket, view: str = "panel", client: str = "", span: int = 192000,
                      binary: bool = False):
        if not valid_origin(ws.headers) or view not in ("panel", "remote"):
            await ws.close(code=1008)
            return
        await ws.accept()
        channel = app.state.hub.subscribe("spectrum")
        ft8_channel = app.state.hub.subscribe("spectrum_ft8")
        viewport = {'span': max(1000, min(1000000, span)), 'offset': 0, 'high_resolution': False}

        async def receive_viewport():
            try:
                while True:
                    message = await ws.receive_json()
                    if isinstance(message, dict) and message.get('type') == 'ping':
                        ping_id = message.get('id')
                        if isinstance(ping_id, str) and len(ping_id) <= 64:
                            await ws.send_json({'type': 'pong', 'id': ping_id})
                    if isinstance(message, dict) and isinstance(message.get('span'), (int, float)):
                        viewport['span'] = max(1000, min(1000000, int(message['span'])))
                    if isinstance(message, dict) and isinstance(message.get('offset'), (int, float)):
                        viewport['offset'] = max(-500000, min(500000, int(message['offset'])))
                    if isinstance(message, dict) and isinstance(message.get('high_resolution'), bool):
                        viewport['high_resolution'] = message['high_resolution'] and view == 'remote'
            except (WebSocketDisconnect, RuntimeError, ValueError, OverflowError):
                pass

        receive_task = asyncio.create_task(receive_viewport())
        try:
            while True:
                who = receiver_identity(client)
                current = session_state(controller.snapshot(who), ws.scope)
                if view == 'panel':
                    current = dict(current, receiver=current['local_receiver'], owned=False)
                await ws.send_json({"type": "state", **current})
                try:
                    frame = await asyncio.wait_for((ft8_channel if viewport['high_resolution'] else channel).get(), timeout=.2)
                except asyncio.TimeoutError:
                    continue
                current = session_state(controller.snapshot(who), ws.scope)
                if current["ready"] and frame["epoch"] == current["epoch"]:
                    if binary:
                        await ws.send_bytes(pack_spectrum(frame, (current['local_receiver'] if view == 'panel' else current['receiver'])['frequency'] + viewport['offset'], viewport['span']))
                    else:
                        await ws.send_json({'type': 'spectrum', **frame})
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            receive_task.cancel()
            await asyncio.gather(receive_task, return_exceptions=True)
            app.state.hub.unsubscribe("spectrum", channel)
            app.state.hub.unsubscribe("spectrum_ft8", ft8_channel)

    @app.websocket('/ws/tx-audio')
    async def tx_audio(ws: WebSocket, client: str = ''):
        who = receiver_identity(client)
        if not valid_origin(ws.headers) or not who:
            await ws.close(code=1008)
            return
        await app.state.tx_audio.serve(ws, who)

    @app.websocket('/ws/sstv-rx')
    async def sstv_rx(ws: WebSocket, client: str = '', source: str = 'sdr', mode: str = 'auto'):
        who = receiver_identity(client)
        if not valid_origin(ws.headers) or not who:
            await ws.close(code=1008)
            return
        from .sstv_receive import serve_receive
        await serve_receive(ws, who, controller, app.state.hub, source, mode)

    @app.websocket('/ws/sstv-tx')
    async def sstv_tx(ws: WebSocket, client: str = ''):
        who = receiver_identity(client)
        if not valid_origin(ws.headers) or not who:
            await ws.close(code=1008)
            return
        from .sstv_transmit import serve_sstv
        await serve_sstv(ws, who, app.state.tx_audio)

    @app.websocket('/ws/ft8-tx')
    async def ft8_tx(ws: WebSocket, client: str = ''):
        who = receiver_identity(client)
        if not valid_origin(ws.headers) or not who:
            await ws.close(code=1008)
            return
        from .ft8_transmit import serve_ft8
        await serve_ft8(ws, who, app.state.tx_audio, ft8.record_transmission, clock=time_manager.now)

    @app.websocket('/ws/rig-audio-spectrum')
    async def rig_audio_spectrum(ws: WebSocket, view: str = ''):
        if not valid_origin(ws.headers) or view != 'remote':
            await ws.close(code=1008)
            return
        await ws.accept()
        channel = app.state.hub.subscribe('rig_audio')
        try:
            last_status = 0.0
            while True:
                current = controller.snapshot()
                if time.monotonic()-last_status >= 1:
                    await ws.send_json({'type':'rig_audio_status', **app.state.rig_audio.status,
                                        'rig_online':current['rig']['online']})
                    last_status = time.monotonic()
                try:
                    frame = await asyncio.wait_for(channel.get(), timeout=.3)
                except asyncio.TimeoutError:
                    continue
                current = controller.snapshot()
                if current['rig']['online'] and not current['muted']:
                    await ws.send_json(frame)
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            app.state.hub.unsubscribe('rig_audio', channel)

    @app.websocket("/ws/audio")
    async def audio(ws: WebSocket, client: str = "", nr: bool = True,
                    algorithm: str = "rnnoise", strength: int = 50, codec: str = 'pcm',
                    source: Literal['sdr', 'rig'] = 'sdr'):
        who = receiver_identity(client)
        if source == 'rig' and controller.station_mode != 'transceive':
            await ws.close(code=1008)
            return
        if not valid_origin(ws.headers) or not who or not controller.snapshot(who)["owned"]:
            await ws.close(code=1008)
            return
        await ws.accept()
        denoiser = None
        encoder = None
        if algorithm not in {"rnnoise", "wiener", "emnr", "nnr"} or not 0 <= strength <= 100 or codec not in {'opus', 'pcm'}:
            await ws.close(code=1008)
            return
        channel_kind = 'rig_pcm' if source == 'rig' else 'audio'
        channel = app.state.hub.subscribe(channel_kind)
        try:
            encoder = OpusEncoder() if codec == 'opus' else None
            await ws.send_json({"rate": 24000, "format": 'opus' if encoder else 'pcm_s16le',
                                "channels": 1, "bitrate": 48000 if encoder else 384000})
            previous_epoch = -1
            was_muted = False
            while True:
                state = controller.dsp_snapshot(who)
                if not state["owned"]:
                    await ws.close(code=1008)
                    break
                if source == 'rig' and not state['rig']['online']:
                    await ws.send_json({'notice': '电台离线，电台音频暂不可用'})
                    await ws.close(code=1008)
                    break
                if state["muted"] and not was_muted:
                    if encoder:
                        encoder.reset()
                    await ws.send_json({"reset": True, "epoch": state["epoch"]})
                if was_muted and not state['muted']:
                    previous_epoch = -1
                was_muted = state["muted"]
                try:
                    epoch, packet = await asyncio.wait_for(channel.get(), .5)
                except asyncio.TimeoutError:
                    continue
                current = controller.dsp_snapshot(who)
                if (current["owned"] and not current["muted"] and epoch == current["epoch"]
                        and (source != 'rig' or current['rig']['online'])):
                    if epoch != previous_epoch:
                        if encoder:
                            encoder.reset()
                        if denoiser:
                            await asyncio.to_thread(denoiser.close)
                            denoiser = None
                        if source == 'sdr' and nr and (current['receiver']['mode'] != 'CW' or algorithm == 'nnr'):
                            try:
                                factory = {'rnnoise': RNNoise, 'wiener': lambda: Wiener(strength),
                                           'emnr': EMNR, 'nnr': NNRCW if current['receiver']['mode'] == 'CW' else NNR}[algorithm]
                                denoiser = await asyncio.to_thread(factory)
                            except (OSError, RuntimeError):
                                logging.getLogger(__name__).exception('%s unavailable; passing raw audio', algorithm)
                                await ws.send_json({'notice': '降噪初始化失败，已恢复原始音频'})
                        await ws.send_json({"reset": True, "epoch": epoch})
                        previous_epoch = epoch
                    if packet:
                        # NR and encoding are ordered stages on one worker task;
                        # avoid a second executor round trip for every PCM block.
                        def process_audio(packet):
                            metrics = app.state.hub.audio_timings
                            if denoiser:
                                measured = time.monotonic()
                                packet = denoiser.process(packet)
                                metrics['denoise_ms_max'] = round(max(metrics.get('denoise_ms_max', 0), (time.monotonic()-measured)*1000), 2)
                            measured = time.monotonic()
                            packets = encoder.process(packet) if encoder and packet else ([packet] if packet else [])
                            metrics['encode_ms_max'] = round(max(metrics.get('encode_ms_max', 0), (time.monotonic()-measured)*1000), 2)
                            return packets
                        packets = await asyncio.to_thread(process_audio, packet)
                        current = controller.dsp_snapshot(who)
                        if (current['owned'] and not current['muted'] and current['epoch'] == epoch
                                and (source != 'rig' or current['rig']['online'])):
                            for encoded in packets:
                                await ws.send_bytes(encoded)
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            if encoder:
                await asyncio.to_thread(encoder.close)
            app.state.hub.unsubscribe(channel_kind, channel)
            if denoiser:
                await asyncio.to_thread(denoiser.close)

    @app.get("/")
    @app.get("/local")
    @app.get("/panel")
    @app.get("/remote")
    def index(request: Request):
        path = route_path(request.scope).rstrip('/')
        proxied_radio = request.scope.get('root_path') == '/radio'
        if path == '/remote' and not proxied_radio:
            return RedirectResponse('/radio/', status_code=303)
        if path in ('', '/panel') and not proxied_radio and request.scope.get('root_path') != '/local':
            return RedirectResponse('/local/'+('?' + request.url.query if request.url.query else ''), status_code=303)
        page = html_page('index.html', request)
        if path == '/remote' or proxied_radio and path == '':
            classes = 'receiver remote'
            if controller.station_mode == 'receive':
                classes += ' receive-only'
            elif not controller.rig.online:
                classes += ' station-waiting'
            page = page.replace(
                'data-console-class="receiver"', f'data-console-class="{classes}"', 1
            )
            return HTMLResponse(page, headers={"Cache-Control": "no-store"})
        return HTMLResponse(page, headers={"Cache-Control": "no-store"})

    @app.get('/static/radio-local-ca.crt')
    def local_ca():
        configured = os.getenv('LOCAL_CA_CERT_FILE', '').strip()
        candidate = Path(configured) if configured else Path('/tls/ca.crt')
        if not candidate.is_file():
            raise HTTPException(404, '未配置本机局域网 CA 证书')
        return FileResponse(candidate, media_type='application/x-x509-ca-cert')

    app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
    return app


app = create_app()
