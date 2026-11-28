"""Device-independent state, ownership and passband calculations."""
import threading
import time
import logging
import json
import os
import secrets
from pathlib import Path
from dataclasses import asdict, dataclass
from .cat_protocol import available_widths
from .rig_profiles import RigProfiles
from .receive_state import PublishingRLock, ReceivePublication, frozen_view
from .sdr.base import DEFAULT_FREQUENCY_RANGES, format_frequency_ranges, frequency_in_ranges

MODES = {"USB": 2400, "LSB": 2400, "CW": 500, "FM": 12000, "AM": 6000}
FT891_MIN_HZ = 30_000
FT891_MAX_HZ = 56_000_000
LEASE_SECONDS = 30
log = logging.getLogger(__name__)


@dataclass
class Rig:
    ipo_enabled: bool | None = None
    att_enabled: bool | None = None
    dnr_enabled: bool | None = None
    dnr_level: int | None = None
    power_setting: int | None = None
    meters: dict | None = None
    cw_config: dict | None = None
    af_gain: int | None = None
    dimmer: list[int] | None = None
    mic_select: dict[str, str] | None = None
    frequency: int = 0
    clarifier: int = 0
    source: str = "VFO"
    mode: str = "UNKNOWN"
    width: int = 2400
    shift: int = 0
    tx: bool | None = None
    online: bool = False
    estimated: bool = True
    updated: float = 0
    error: str = "等待 CAT"


def supported_frequency(frequency, ranges=DEFAULT_FREQUENCY_RANGES):
    return frequency_in_ranges(frequency, ranges)


def passband(frequency, mode, width, shift=0):
    if mode in ("USB", "LSB"):
        low, high = (200, 200 + width) if mode == "USB" else (-200 - width, -200)
    else:
        low, high = -width / 2, width / 2
    return [frequency + low + shift, frequency + high + shift]


class Controller:
    def __init__(self, demo=False, clock=time.monotonic, display_path=None):
        self.lock = threading.RLock()
        self.clock = clock
        self.demo = demo
        self.transmit_enabled = False
        self.transmit_path = None
        self.transmit_trip = None
        self.station_mode = 'receive'
        self.rig = Rig()
        self.owner = None
        self.deadline = 0
        self.epoch = 0
        self.remote = {"frequency": 7100000, "mode": "LSB", "width": 2400}
        self.demod_width = None
        self.cw_decode = {}
        self.cw_monitor = None
        self.target_revision = 0
        self.remote_power = None
        self.sync_error = ''
        self.sync_revision = -1
        self.sdr_ranges = DEFAULT_FREQUENCY_RANGES
        self.sdr = {
            "online": False,
            "error": "等待 SDR",
            "sample_rate": 0,
            "driver": "airspyhf",
            "name": "Airspy HF+",
            "short_name": "AIRSPY HF+",
            "frequency_ranges": [list(span) for span in DEFAULT_FREQUENCY_RANGES],
            "settings_schema": [],
        }
        self.last_tx = None
        self.resume_at = 0
        self.display_path = Path(display_path) if display_path else None
        self.local_display_suppressed = False
        self.saved_rig_dimmer = None
        if self.display_path and self.display_path.exists():
            try:
                self.local_display_suppressed = json.loads(self.display_path.read_text()).get('suppressed') is True
            except (ValueError, TypeError, AttributeError, OSError):
                log.warning('忽略无效的本地显示配置')
        self.rig_dimmer_path = self.display_path.with_name('rig_dimmer.json') if self.display_path else None
        if self.rig_dimmer_path and self.rig_dimmer_path.exists():
            try:
                values = json.loads(self.rig_dimmer_path.read_text())
                # Legacy files also saved LCD contrast. Discard that field;
                # it must never participate in automatic restoration.
                if isinstance(values, list) and len(values) == 4:
                    values = values[1:]
                if (isinstance(values, list) and len(values) == 3
                        and all(type(v) is int and 1 <= v <= 15 for v in values)):
                    self.saved_rig_dimmer = values
            except (ValueError, TypeError, OSError):
                log.warning('忽略无效的电台亮度恢复配置')

        self.rig_profiles = RigProfiles(self.display_path.with_name('rig_profiles.json') if self.display_path else None, self.saved_rig_dimmer)
        self.rig_profiles.local_capture_allowed = not self.local_display_suppressed
        self._receive_key = None
        self._publish_receive()
        self.lock = PublishingRLock(self._publish_receive)

    def _publish_receive(self):
        # Caller holds the writer lock. No mutable dictionaries escape here.
        key = (self.owner, self.deadline, self.epoch, self.station_mode,
               self.rig.online, self.rig.frequency, self.rig.clarifier,
               self.rig.mode, self.rig.width, self.rig.shift, self.rig.tx,
               self.resume_at, self.demod_width, self.sdr['online'],
               self.remote['frequency'], self.remote['mode'], self.remote['width'])
        if key == self._receive_key:
            return
        def view(owner, epoch):
            independent = bool(owner)
            target = self.remote.copy() if independent else dict(
                frequency=self.rig.frequency + self.rig.clarifier,
                mode=self.rig.mode, width=self.rig.width)
            target['shift'] = 0 if independent else self.rig.shift
            if owner and not independent and self.demod_width and self.demod_width[0] == target['mode']:
                target['width'] = self.demod_width[1]
            ready = bool(self.sdr['online'] and (owner or self.rig.online))
            return frozen_view(receiver=frozen_view(**target), independent=independent,
                               ready=ready, station_mode=self.station_mode,
                               rig=frozen_view(online=self.rig.online), epoch=epoch,
                               audio_active=bool(owner))
        active = view(self.owner, self.epoch)
        expired = view(None, self.epoch + 1) if self.owner else active
        self._receive_publication = ReceivePublication(
            self.owner, self.deadline, self.resume_at, self.rig.tx is True, active, expired)
        self._receive_key = key

    @property
    def transmit_trip_path(self):
        return self.transmit_path.with_name('transmit-trip.json') if self.transmit_path else None

    @staticmethod
    def write_json(path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix('.tmp')
        with temporary.open('w') as output:
            json.dump(value, output)
            output.flush()
            os.fsync(output.fileno())
        temporary.replace(path)
        descriptor = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)

    def set_transmit_permission(self, enabled, trip_id=None):
        with self.lock:
            if self.transmit_path is None:
                raise ValueError('没有可写的发射许可配置路径')
            if enabled and self.transmit_trip and trip_id != self.transmit_trip.get('id'):
                raise ValueError('驻波保护状态已变化，请重新读取配置后手动开启')
            if not enabled:
                self.transmit_enabled = False
            self.write_json(self.transmit_path, {'enabled': enabled})
            if enabled:
                self.transmit_trip_path.unlink(missing_ok=True)
                self.transmit_trip = None
            self.transmit_enabled = enabled

    def latch_swr_trip(self, raw, swr):
        # Caller holds this same lock until TX0 and persistence have completed.
        with self.lock:
            self.transmit_enabled = False
            value = '>5.0' if swr is None else f'{swr:.2f}'
            self.transmit_trip = {'id': secrets.token_hex(12), 'reason': f'SWR {value} 超过 3.0，发射保护已触发',
                                  'raw': raw, 'swr': swr, 'time': time.time()}

    def persist_transmit_trip(self):
        with self.lock:
            if self.transmit_path is None:
                return
            persisted = False
            # Either file is sufficient to keep permission off after restart.
            for path, value in ((self.transmit_trip_path, self.transmit_trip),
                                (self.transmit_path, {'enabled': False})):
                try:
                    self.write_json(path, value)
                    persisted = True
                except OSError:
                    log.exception('驻波保护配置保存失败：%s', path)
            if not persisted:
                try:
                    # Missing permission file defaults to disabled on startup.
                    self.transmit_path.unlink(missing_ok=True)
                except OSError:
                    self.transmit_trip['persistence_error'] = '保护状态保存失败，当前发射许可已关闭'
                    log.critical('无法持久化驻波保护；当前发射保持关闭', exc_info=True)

    def save_rig_dimmer(self, values):
        with self.lock:
            if self.rig_dimmer_path:
                if values is None:
                    self.rig_dimmer_path.unlink(missing_ok=True)
                else:
                    temporary = self.rig_dimmer_path.with_suffix('.tmp')
                    temporary.write_text(json.dumps(values))
                    temporary.replace(self.rig_dimmer_path)
            self.saved_rig_dimmer = values

    def set_local_display_suppressed(self, suppressed):
        with self.lock:
            if suppressed == self.local_display_suppressed:
                return
            if self.display_path:
                try:
                    self.display_path.parent.mkdir(parents=True, exist_ok=True)
                    temporary = self.display_path.with_suffix('.tmp')
                    temporary.write_text(json.dumps({'suppressed': bool(suppressed)}))
                    temporary.replace(self.display_path)
                except OSError as error:
                    raise ValueError(f'无法保存本地显示设置：{error}') from error
            if suppressed:
                self.rig_profiles.capture_local = self.rig_profiles.local_capture_allowed
            else:
                self.rig_profiles.local_capture_allowed = False
            self.local_display_suppressed = bool(suppressed)

    def expire(self):
        with self.lock:
            if self.owner and self.clock() >= self.deadline:
                self.owner = None
                self.demod_width = None
                self.deadline = 0
                self.epoch += 1
                log.info("Independent receiver lease expired; returning to linked mode")

    def set_sdr_ranges(self, ranges):
        normalized = tuple((int(low), int(high)) for low, high in ranges if int(high) > int(low))
        if not normalized:
            return
        with self.lock:
            self.sdr_ranges = normalized
            self.sdr["frequency_ranges"] = [list(span) for span in normalized]

    def supports_frequency(self, frequency):
        return frequency_in_ranges(frequency, self.sdr_ranges)

    def acquire(self, identity, force=False):
        with self.lock:
            self.expire()
            if self.owner and self.owner != identity:
                if not force:
                    raise ValueError("已有独立接收会话正在使用 SDR，可主动接管")
                self.owner = None
                log.info("Independent receiver taken over by another client")
            if not self.owner:
                if self.rig.online and self.supports_frequency(self.rig.frequency + self.rig.clarifier) and self.rig.mode in MODES:
                    self.remote = dict(frequency=self.rig.frequency + self.rig.clarifier,
                                       mode=self.rig.mode, width=self.rig.width)
                self.remote_power = self.rig.power_setting
                self.target_revision += 1
                self.owner = identity
                self.demod_width = None
                self.epoch += 1
                self.deadline = self.clock() + LEASE_SECONDS

    def heartbeat(self, identity):
        with self.lock:
            self.expire()
            if self.owner != identity:
                raise ValueError("接收会话已释放，请重新开始")
            self.deadline = self.clock() + LEASE_SECONDS

    def release(self, identity):
        with self.lock:
            self.expire()
            if self.owner == identity:
                self.owner = None
                self.demod_width = None
                self.deadline = 0
                self.epoch += 1

    def validate_tune(self, identity, frequency, mode, width):
        if mode not in MODES or not self.supports_frequency(frequency):
            raise ValueError(f"频率超出当前 SDR 接收范围或模式无效（{format_frequency_ranges(self.sdr_ranges)}）")
        low, high = 50, 20000
        if not low <= width <= high:
            raise ValueError(f"{mode} 带宽应为 {low}–{high} Hz")
        with self.lock:
            self.expire()
            if self.owner != identity:
                raise ValueError("接收会话已释放，请重新开始")

    def set_demod_width(self, identity, mode, width):
        with self.lock:
            self.expire()
            if self.owner != identity or self.rig.mode != mode:
                raise ValueError('接收会话或电台模式已改变，请重试')
            options = available_widths(mode) or [MODES[mode]]
            override = (mode, width) if width not in options else None
            if override != self.demod_width:
                self.demod_width = override
                self.epoch += 1

    def tune(self, identity, frequency, mode, width):
        with self.lock:
            self.validate_tune(identity, frequency, mode, width)
            next_settings = dict(frequency=frequency, mode=mode, width=width)
            if next_settings != self.remote:
                self.remote = next_settings
                self.sync_error = ''
                self.target_revision += 1
                if mode == 'AM' and self.remote_power and self.remote_power > 25:
                    self.remote_power = 25
                self.sync_revision = -1
                self.epoch += 1

    def update_rig(self, **values):
        with self.lock:
            old_online = self.rig.online
            if 'mode' in values and values['mode'] != self.rig.mode:
                self.demod_width = None
            for key, value in values.items():
                setattr(self.rig, key, value)
            # CAT actual state never overwrites the remote target or resets
            # remote audio when the radio reconnects.
            if old_online != self.rig.online and not self.owner:
                self.epoch += 1
            if self.rig.tx is False and self.last_tx is True:
                self.resume_at = self.clock() + .3
            self.last_tx = self.rig.tx
            if self.owner:
                if self.remote_power is None and self.rig.power_setting is not None:
                    self.remote_power = self.rig.power_setting
                    self.target_revision += 1
                if (self.rig.frequency+self.rig.clarifier != self.remote['frequency']
                        or self.rig.mode != self.remote['mode'] or self.rig.shift != 0
                        or (self.remote['width'] in available_widths(self.remote['mode']) and self.rig.width != self.remote['width'])
                        or (self.remote_power is not None and self.rig.power_setting != self.remote_power)
                        or not self.rig.online):
                    self.sync_revision = -1

    def remote_target(self, identity=None):
        with self.lock:
            self.expire()
            if not self.owner or (identity is not None and identity != self.owner):
                raise ValueError('远程控制权已失效')
            policy = getattr(self, 'receiver_policy', lambda identity: {'max_power': 100})(self.owner)
            power = self.remote_power
            if policy['max_power'] < 100:
                power = min(power if power is not None else 100, policy['max_power'])
            return dict(self.remote, identity=self.owner, revision=self.target_revision,
                        power=power)

    def assert_transmit_policy(self, identity, check_power=True):
        policy = getattr(self, 'receiver_policy', lambda identity: {'can_transmit': True, 'max_power': 100})(identity)
        if not policy['can_transmit']:
            raise ValueError('访客发射权限已关闭或登录已失效')
        if check_power and policy['max_power'] < 100:
            power = self.rig.power_setting
            if power is None or power > policy['max_power']:
                raise ValueError('电台功率未确认在访客最大功率以内')

    def assert_target(self, target):
        current = self.remote_target(target['identity'])
        if current != target:
            raise ValueError('远程目标已变化，取消旧同步')

    def set_remote_power(self, identity, watts):
        with self.lock:
            self.expire()
            if self.owner != identity:
                raise ValueError('远程控制权已失效')
            if self.remote['mode'] == 'AM' and watts > 25:
                raise ValueError('AM 功率不能超过 25 W')
            if self.remote_power != watts:
                self.remote_power = watts
                self.target_revision += 1
                self.sync_revision = -1

    def dsp_snapshot(self, identity=None):
        """Read one immutable publication; never acquire the control lock.

        Lease expiry and post-TX mute deadlines are evaluated on the reader's
        clock, so a stalled control writer cannot keep audio ownership alive.
        """
        published = self._receive_publication
        now = self.clock()
        expired = bool(published.owner and now >= published.deadline)
        view = published.expired if expired else published.active
        return dict(view, owned=bool(identity and not expired and published.owner == identity),
                    muted=published.tx or now < published.resume_at)

    def snapshot(self, identity=None):
        with self.lock:
            self.expire()
            rig = asdict(self.rig)
            independent = bool(self.owner)
            target = self.remote.copy() if independent else dict(
                frequency=self.rig.frequency + self.rig.clarifier, mode=self.rig.mode, width=self.rig.width)
            target["shift"] = 0 if independent else self.rig.shift
            custom_width = bool(self.owner and not independent and self.demod_width and self.demod_width[0] == target['mode'])
            if custom_width:
                target['width'] = self.demod_width[1]
            target["passband"] = passband(target['frequency'], target['mode'], target['width'], target['shift'])
            target["estimated"] = False if independent or custom_width else self.rig.estimated
            ready = bool(self.sdr["online"] and (self.owner or self.rig.online))
            status = "INDEPENDENT" if independent else "FOLLOW"
            if not self.sdr["online"]:
                status = "SDR_OFFLINE"
            elif not self.owner and not self.rig.online:
                status = "WAIT_CAT"
            return {"demo": self.demo, "transmit_enabled": self.transmit_enabled,
                    "transmit_trip": self.transmit_trip.copy() if self.transmit_trip else None,
                    "rig_width_options": {mode: available_widths(mode) or [default]
                                          for mode, default in MODES.items()},
                    "station_mode": self.station_mode,
                    "rig": rig, "receiver": target,
                    "local_receiver": dict(frequency=self.rig.frequency+self.rig.clarifier,
                        mode=self.rig.mode, width=self.rig.width, shift=self.rig.shift,
                        estimated=self.rig.estimated,
                        passband=passband(self.rig.frequency+self.rig.clarifier, self.rig.mode, self.rig.width, self.rig.shift)),
                    "cw_decode": {key: value for key, value in self.cw_decode.items() if key != 'owner'}
                        if identity and self.owner == identity and self.cw_decode.get('owner') == identity
                        else dict(tone=self.cw_decode.get('tone', 700), wpm=self.cw_decode.get('wpm', 20), decoder=self.cw_decode.get('decoder', 'fldigi'), text='', active=False),
                    "cw_monitor": dict(self.cw_monitor, elapsed=max(0, time.monotonic()-self.cw_monitor['started']))
                        if self.cw_monitor and identity and self.owner == identity else None,
                    "target_revision": self.target_revision, "target_power": self.remote_power,
                    "sync": dict(confirmed=self.sync_revision == self.target_revision and bool(self.owner),
                                 error=self.sync_error),
                    "local_display_suppressed": self.local_display_suppressed,
                    "sdr": self.sdr.copy(), "status": status, "independent": independent,
                    "audio_active": bool(self.owner),
                    "control_busy": bool(self.owner),
                    "owned": bool(identity and self.owner == identity),
                    "lease_remaining": round(max(0, self.deadline - self.clock()), 1) if self.owner else 0,
                    "epoch": self.epoch, "muted": self.rig.tx is True or self.clock() < self.resume_at,
                    "ready": ready, "time": time.time()}
