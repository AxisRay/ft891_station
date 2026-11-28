"""Linux device adapters. Importing this module never opens hardware."""
import ctypes as C
import ctypes.util
import fcntl
import glob
import logging
import os
import queue
import re
import struct
import threading
import termios
import time
from concurrent.futures import Future
from .cat_audit import write_operation

import numpy as np
import serial

from .core import FT891_MAX_HZ, FT891_MIN_HZ, MODES
from .cw import plan as cw_plan
from .cat_protocol import decode_information, decode_width, decode_mode, resolve_ssb_mode, encode_width, available_widths, cat_to_swr
from .sdr.airspyhf import AirspyHFDevice as Airspy, CALLBACK, Transfer

log = logging.getLogger(__name__)
BACKLIGHT_MENUS = {
    'key_backlight': '0202',
    'lcd_backlight': '0203',
    'tx_backlight': '0204',
}
VOICE_MIC_MENUS = {
    'ssb_mic_select': '1105',
    'am_mic_select': '0605',
    'fm_mic_select': '0901',
}
MODE_MIC_FIELD = {
    'LSB': 'ssb_mic_select',
    'USB': 'ssb_mic_select',
    'AM': 'am_mic_select',
    'FM': 'fm_mic_select',
}
MIC_COMMAND_FIELD = {f'EX{menu}': (field, menu) for field, menu in VOICE_MIC_MENUS.items()}


class DTRKeyPort:
    """Open the keying TTY without pyserial's automatic DTR assertion."""
    def __init__(self, path, baudrate=38400):
        self.path = path
        self.fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            attrs = termios.tcgetattr(self.fd)
            attrs[0] = termios.IGNBRK
            attrs[1] = 0
            attrs[2] = termios.CLOCAL | termios.CREAD | termios.CS8
            attrs[3] = 0
            speed = getattr(termios, f'B{baudrate}')
            attrs[4] = speed
            attrs[5] = speed
            attrs[6][termios.VMIN] = 0
            attrs[6][termios.VTIME] = 1
            termios.tcsetattr(self.fd, termios.TCSANOW, attrs)
            termios.tcflush(self.fd, termios.TCIOFLUSH)
        except Exception:
            os.close(self.fd)
            self.fd = None
            raise

    @property
    def is_open(self):
        return self.fd is not None

    @property
    def dtr(self):
        return None

    @dtr.setter
    def dtr(self, enabled):
        bit = struct.pack('I', termios.TIOCM_DTR)
        request = termios.TIOCMBIS if enabled else termios.TIOCMBIC
        fcntl.ioctl(self.fd, request, bit)

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None


class CatWorker:
    def __init__(self, controller, port, baud):
        self.controller, self.port, self.baud = controller, port, baud
        self.stop_event = threading.Event()
        self.thread = None
        self.power_requests = queue.Queue(maxsize=1)
        self.power_lock = threading.Lock()
        self.power_future = None
        self.retry_event = threading.Event()
        self.dim_pending_until = time.monotonic() + 20 if controller.local_display_suppressed else 0.0
        self.tune_requests = queue.Queue(maxsize=1)
        self.ptt_requests = queue.Queue(maxsize=1)
        self.rf_power_requests = queue.Queue(maxsize=1)
        self.dnr_requests = queue.Queue(maxsize=1)
        self.frontend_requests = queue.Queue(maxsize=1)
        self.cw_requests = queue.Queue(maxsize=1)
        self.cw_cancel = threading.Event()
        self.cw_future = None
        self.cw_identity = None
        self.control_requests = queue.Queue(maxsize=32)
        self.command_lock = threading.RLock()
        self.commands = queue.Queue()
        self.inboxes = {kind: getattr(self, kind + '_requests') for kind in
                        ('power', 'tune', 'ptt', 'rf_power', 'dnr', 'frontend', 'control', 'cw')}
        self.ptt_active_until = 0.0
        self.ptt_identity = None
        self.ptt_cw_port = None
        self.ptt_cw_saved_keying = None
        self.ptt_cw_revision = None
        self.cw_mode_key_port = None
        self.cw_mode_keying_ready = False
        self.cw_keying_failed_revision = None
        self.ptt_cancel = threading.Event()

    def write_cat(self, connection, payload):
        return write_operation(connection, payload, getattr(self, 'cat_phase', '常规控制'))

    def enqueue(self, kind, item):
        # Preserve cross-feature arrival order as well as each feature's limit.
        with self.command_lock:
            self.inboxes[kind].put_nowait(item)
            self.commands.put_nowait((kind, item[-1]))
        self.retry_event.set()

    def call_control(self, action):
        # Before startup (including isolated tests), there is no worker to wait
        # for. Once started, ownership changes share the serial command order.
        if self.thread is None:
            return action()
        if threading.current_thread() is self.thread:
            return action()
        if self.stop_event.is_set():
            raise ValueError('CAT 服务已停止')
        future = Future()
        try:
            self.enqueue('control', (action, future))
        except queue.Full:
            raise ValueError('控制请求过多，请稍后重试') from None
        try:
            return future.result(timeout=8)
        except TimeoutError:
            future.cancel()
            raise ValueError('控制操作超时，请重新读取状态') from None

    def process_control(self, connection=None):
        try:
            action, future = self.control_requests.get_nowait()
        except queue.Empty:
            return
        if not future.set_running_or_notify_cancel():
            return
        try:
            future.set_result(action())
        except Exception as error:
            future.set_exception(error)

    def process_commands(self, connection):
        applied, ptt_changed = None, False
        if connection is None:
            # Keep radio commands for reconnect (notably PS wake-up). Only local
            # state operations bypass them while no serial connection exists.
            local = []
            with self.command_lock:
                with self.commands.mutex:
                    retained = []
                    for entry in self.commands.queue:
                        if entry[0] == 'control' and len(local) < 16:
                            local.append(entry)
                        else:
                            retained.append(entry)
                    self.commands.queue.clear()
                    self.commands.queue.extend(retained)
            for _, future in local:
                with self.control_requests.mutex:
                    pending = bool(self.control_requests.queue and self.control_requests.queue[0][-1] is future)
                if pending:
                    self.process_control()
            return applied, ptt_changed
        # RX release takes precedence over ordinary control traffic.
        with self.ptt_requests.mutex:
            release_pending = bool(self.ptt_requests.queue and not self.ptt_requests.queue[0][1])
        if release_pending:
            ptt_changed = bool(self.process_ptt(connection))
        elif self.ptt_requests.empty():
            ptt_changed = bool(self.process_ptt(connection))
        # Finite budget keeps polling and the release watchdog runnable.
        for _ in range(16):
            try:
                kind, future = self.commands.get_nowait()
            except queue.Empty:
                break
            inbox = self.inboxes[kind]
            with inbox.mutex:
                pending = bool(inbox.queue and inbox.queue[0][-1] is future)
            if not pending:  # An offline failure already removed this request.
                continue
            result = getattr(self, 'process_' + kind)(connection)
            if kind == 'tune' and result:
                applied = result
            elif kind == 'ptt':
                ptt_changed = bool(result) or ptt_changed
        # Recheck the watchdog after the finite dispatch budget. Only explicit
        # RX releases may bypass FIFO; pending TX requests retain their place.
        if connection is not None and self.ptt_requests.empty():
            ptt_changed = bool(self.process_ptt(connection)) or ptt_changed
        return applied, ptt_changed

    def protect_swr(self, connection, raw):
        if type(raw) is not int or not 0 <= raw <= 255:
            return False
        swr = cat_to_swr(raw)
        if swr is not None and swr <= 3.0:
            return False
        with self.controller.lock:
            if not self.controller.transmit_enabled:
                return False
            self.controller.latch_swr_trip(raw, swr)
            self.ptt_active_until = time.monotonic()
            try:
                # Cut RF first; disk persistence must not delay this command.
                self.release_ptt(connection)
            finally:
                self.controller.persist_transmit_trip()
            log.warning('驻波保护：CAT=%s SWR=%s；发射许可已锁定', raw, swr if swr is not None else '>5.0')
            return True

    def request_frontend(self, identity, feature, enabled):
        s = self.controller.snapshot(identity)
        if self.stop_event.is_set() or s['demo'] or s['station_mode'] != 'transceive' or not s['owned'] or not s['rig']['online']:
            raise ValueError('请在电台在线且持有控制权时设置 IPO / ATT')
        if feature not in ('ipo', 'att') or type(enabled) is not bool:
            raise ValueError('无效的接收前端设置')
        future = Future()
        try:
            self.enqueue('frontend', (identity, feature, enabled, future))
        except queue.Full:
            raise ValueError('IPO / ATT 设置正在处理中') from None
        return future

    def process_frontend(self, connection):
        try:
            identity, feature, enabled, future = self.frontend_requests.get_nowait()
        except queue.Empty:
            return
        if not future.set_running_or_notify_cancel():
            return
        try:
            receiving = self.query(connection, 'TX') == 'TX0'
            with self.controller.lock:
                s = self.controller.snapshot(identity)
                if s['demo'] or s['station_mode'] != 'transceive' or not s['owned'] or not s['rig']['online'] or not receiving:
                    raise ValueError('请在持有控制权且电台接收时设置 IPO / ATT')
                command = 'PA0' if feature == 'ipo' else 'RA0'
                value = int(not enabled) if feature == 'ipo' else int(enabled)
                self.write_cat(connection, f'{command}{value};'.encode('ascii'))
                connection.flush()
            answer = self.query(connection, command)
            self.update_frontend(command, answer)
            if answer != f'{command}{value}':
                raise ValueError('IPO / ATT 回读未确认，请重试')
            future.set_result(True)
        except Exception as error:
            future.set_exception(ValueError(str(error)))

    def update_frontend(self, command, answer):
        value = answer[-1] == ('0' if command == 'PA0' else '1') if answer and re.fullmatch(command+'[01]', answer) else None
        self.controller.update_rig(**{'ipo_enabled' if command == 'PA0' else 'att_enabled': value})

    def fail_frontend_requests(self, message):
        while True:
            try:
                *_, future = self.frontend_requests.get_nowait()
            except queue.Empty:
                return
            if not future.done():
                future.set_exception(ValueError(message))

    def request_dnr(self, identity, enabled, level):
        s = self.controller.snapshot(identity)
        if self.stop_event.is_set() or s['demo'] or s['station_mode'] != 'transceive' or not s['owned'] or not s['rig']['online']:
            raise ValueError('请在电台在线且持有控制权时设置 DNR')
        if not 1 <= level <= 15:
            raise ValueError('DNR 档位应为 1–15')
        future = Future()
        try:
            self.enqueue('dnr', (identity, enabled, level, future))
        except queue.Full:
            raise ValueError('DNR 设置正在处理中') from None
        return future

    def process_dnr(self, connection):
        try:
            identity, enabled, level, future = self.dnr_requests.get_nowait()
        except queue.Empty:
            return
        if not future.set_running_or_notify_cancel():
            return
        try:
            receiving = self.query(connection, 'TX') == 'TX0'
            with self.controller.lock:
                s = self.controller.snapshot(identity)
                if s['station_mode'] != 'transceive' or not s['owned'] or not s['rig']['online'] or not receiving:
                    raise ValueError('请在持有控制权且电台接收时设置 DNR')
                self.write_cat(connection, f'RL0{level:02d};NR0{int(enabled)};'.encode('ascii'))
                connection.flush()
            nr, rl = self.query(connection, 'NR0'), self.query(connection, 'RL0')
            self.update_dnr(nr, rl)
            if nr != f'NR0{int(enabled)}' or rl != f'RL0{level:02d}':
                raise ValueError('DNR 回读未确认，请重试')
            future.set_result(True)
        except Exception as error:
            future.set_exception(ValueError(str(error)))

    def update_dnr(self, nr, rl):
        enabled = nr[-1] == '1' if nr and re.fullmatch(r'NR0[01]', nr) else None
        level = int(rl[3:]) if rl and re.fullmatch(r'RL0\d{2}', rl) and 1 <= int(rl[3:]) <= 15 else None
        self.controller.update_rig(dnr_enabled=enabled, dnr_level=level)

    def fail_dnr_requests(self, message):
        while True:
            try:
                *_, future = self.dnr_requests.get_nowait()
            except queue.Empty:
                return
            if not future.done():
                future.set_exception(ValueError(message))

    def request_rf_power(self, identity, watts):
        if self.stop_event.is_set():
            raise ValueError('CAT 服务已停止')
        s = self.controller.snapshot(identity)
        if not s['owned'] or not s['rig']['online'] or s['rig']['tx'] is not False:
            raise ValueError('请在持有控制权且电台处于接收状态时设置功率')
        if not 5 <= watts <= (25 if s['rig']['mode'] == 'AM' else 100):
            raise ValueError('功率超出当前模式范围（AM 最大 25 W）')
        future = Future()
        try:
            self.enqueue('rf_power', (identity, watts, future))
        except queue.Full:
            raise ValueError('功率设置正在处理中') from None
        self.retry_event.set()
        return future

    def process_rf_power(self, connection):
        try:
            identity, watts, future = self.rf_power_requests.get_nowait()
        except queue.Empty:
            return
        if not future.set_running_or_notify_cancel():
            return
        try:
            receiving = self.query(connection, 'TX') == 'TX0'
            with self.controller.lock:
                s = self.controller.snapshot(identity)
                if not s['owned'] or not s['rig']['online'] or not receiving:
                    raise ValueError('控制权或接收状态已变化，功率未设置')
                if not 5 <= watts <= (25 if s['rig']['mode'] == 'AM' else 100):
                    raise ValueError('功率超出当前模式范围')
                policy = getattr(self.controller, 'receiver_policy', lambda identity: {'can_transmit': True, 'max_power': 100})(identity)
                if not policy['can_transmit'] or watts > policy['max_power']:
                    raise ValueError('超出访客发射权限或最大功率')
                self.write_cat(connection, f'PC{watts:03d};'.encode('ascii')); connection.flush()
            answer = self.query(connection, 'PC')
            if answer != f'PC{watts:03d}':
                raise ValueError('电台未确认目标功率，请查看回读值')
            self.controller.update_rig(power_setting=watts)
            self.controller.set_remote_power(identity, watts)
            future.set_result({'watts': watts})
        except Exception as error:
            future.set_exception(ValueError(str(error)))

    def fail_rf_power_requests(self, message):
        while True:
            try:
                _, _, future = self.rf_power_requests.get_nowait()
            except queue.Empty:
                return
            if not future.done():
                future.set_exception(ValueError(message))

    def request_cw(self, identity, text, wpm):
        self.controller.assert_transmit_policy(identity, check_power=False)
        text, pulses = cw_plan(text, wpm)
        target = self.controller.remote_target(identity)
        if target['mode'] != 'CW':
            raise ValueError('请先选择 CW 模式')
        state = self.controller.dsp_snapshot(identity)
        if not state['rig']['online'] or self.controller.rig.tx is not False:
            raise ValueError('请确认电台在线且处于接收状态')
        with self.command_lock:
            if self.stop_event.is_set() or self.ptt_active_until or (self.cw_future and not self.cw_future.done()):
                raise ValueError('发射正在进行或服务已停止')
            if not self.controller.transmit_enabled or self.controller.station_mode != 'transceive':
                raise ValueError('发射许可未开启')
            future = Future()
            self.cw_cancel.clear()
            self.ptt_cancel.clear()
            try:
                self.enqueue('cw', (target, text, pulses, future))
            except queue.Full:
                raise ValueError('CW 请求正在处理中') from None
            self.cw_future, self.cw_identity = future, identity
            return future

    def stop_cw(self, identity):
        if identity == self.cw_identity:
            self.cw_cancel.set()
            self.ptt_cancel.set()

    def process_cw(self, connection):
        try:
            target, text, pulses, future = self.cw_requests.get_nowait()
        except queue.Empty:
            return
        if not future.set_running_or_notify_cancel():
            return
        key_port, error = None, None
        tx_started = False
        key_active = False
        self.cat_phase = 'CW 准备：同步目标'
        def guard():
            self.controller.assert_transmit_policy(target['identity'], check_power=False)
            state = self.controller.dsp_snapshot(target['identity'])
            if (self.stop_event.is_set() or self.cw_cancel.is_set() or self.ptt_cancel.is_set()
                    or not state['owned'] or not state['rig']['online']
                    or not self.controller.transmit_enabled or self.controller.station_mode != 'transceive'
                    or self.controller.target_revision != target['revision']):
                raise ValueError('CW 发射已停止，或控制权、目标、发射许可已变化')
        try:
            guard()
            self.synchronize_target(connection, target)
            self.confirm_target(connection, target, stage='CW 键控初始化后：')
            key_port = self.cw_mode_key_port
            if key_port is None or not key_port.is_open or not self.cw_mode_keying_ready:
                raise ValueError('CW 模式键控串口尚未初始化')
            guard()
            self.confirm_target(connection, target, stage='CW 发射前（DTR 松键）：')
            with self.controller.lock:
                self.controller.assert_target(target)
                guard()
                self.cat_phase = 'CW DTR 整组开始'
            started = time.monotonic()
            with self.controller.lock:
                self.controller.cw_monitor = dict(started=started, pulses=pulses)
            next_meter = started
            meter_index = 0
            cw_meters = {}
            self.ptt_identity = target['identity']
            self.ptt_active_until = started + 60
            self.controller.update_rig(tx=True)
            for active, duration in pulses:
                guard()
                if time.monotonic()-started > 55:
                    raise ValueError('CW 发射超时')
                if active:
                    self.controller.assert_transmit_policy(target['identity'])
                    tx_started = True
                key_port.dtr = active
                key_active = active
                deadline = time.monotonic() + duration
                if active and time.monotonic() >= next_meter:
                    # The normal poll loop is suspended during Morse. Alternate
                    # SWR and power here and publish the same meter schema.
                    command = ('RM6', 'RM5')[meter_index % 2]
                    meter_index += 1
                    old_timeout = connection.timeout
                    try:
                        # Bound CAT work by the current mark's remaining time;
                        # wait below uses its original deadline, not read time.
                        connection.timeout = min(old_timeout or .03, .03,
                                                 max(.001, deadline-time.monotonic()-.005))
                        answer = self.query(connection, command)
                    finally:
                        connection.timeout = old_timeout
                    valid = bool(answer and re.fullmatch(command+r'\d{3}', answer)
                                 and 0 <= int(answer[3:]) <= 255)
                    key = 'swr' if command == 'RM6' else 'power'
                    if not valid:
                        cw_meters.pop(key, None)
                        if key == 'swr':
                            raise ValueError('CW 驻波回读不可用，已停止发射')
                    else:
                        raw = int(answer[3:])
                        cw_meters[key] = dict(raw=raw, updated=time.time())
                        if key == 'swr':
                            swr = cat_to_swr(raw)
                            if swr is None or swr > 3:
                                key_port.dtr = False
                                key_active = False
                                self.protect_swr(connection, raw)
                                raise ValueError('驻波保护已停止 CW 发射')
                    self.controller.update_rig(tx=True, meters=cw_meters.copy(), updated=time.time())
                    next_meter = time.monotonic() + .25
                while time.monotonic() < deadline:
                    guard()
                    self.stop_event.wait(min(.005, max(0, deadline-time.monotonic())))
        except Exception as caught:
            error = caught
        finally:
            # Release the physical key after each message, but keep the
            # Standard port and PC KEYING initialized while the rig stays CW.
            if key_active and key_port is not None and key_port.is_open:
                try:
                    key_port.dtr = False
                except Exception as caught:
                    error = caught
            with self.controller.lock:
                self.controller.cw_monitor = None
            self.cat_phase = 'CW 收尾：释放发射'
            cleanup_errors = []
            try:
                if tx_started:
                    self.write_cat(connection, b'TX0;'); connection.flush()
                    self.confirm_receive(connection)
                    self.ptt_active_until = 0
                    self.ptt_identity = None
                    self.controller.update_rig(tx=False)
            except Exception as caught:
                self.ptt_active_until = time.monotonic()
                self.controller.update_rig(tx=None)
                cleanup_errors.append(str(caught))
            if cleanup_errors:
                details = '；'.join(cleanup_errors)
                error = ValueError(f'{error}；收尾：{details}' if error else f'CW 收尾：{details}')
            self.cat_phase = '常规控制'
            if error is not None:
                log.warning('CW 发送失败: %s', error)
            if error is not None:
                future.set_exception(ValueError(str(error)))
            else:
                future.set_result({'text':text, 'status':'发送结束'})

    def request_ptt(self, identity, active, audio_required=True, expected_revision=None):
        if self.stop_event.is_set():
            raise ValueError('CAT 服务已停止')
        if active:
            self.controller.assert_transmit_policy(identity, check_power=False)
        if active and self.cw_future and not self.cw_future.done():
            raise ValueError('CW 文字正在发送')
        if active and not self.controller.transmit_enabled:
            raise ValueError('发射功能未在配置页启用')
        if active and self.controller.station_mode != 'transceive':
            raise ValueError('仅接收模式禁止发射')
        if active and not self.controller.snapshot(identity)['owned']:
            raise ValueError('请先取得远程接收控制权')
        if active and not self.controller.rig.online:
            raise ValueError('FT-891 未联机，不能发射')
        target = self.controller.remote_target(identity) if active else None
        if active and expected_revision is not None and target['revision'] != expected_revision:
            raise ValueError('远程目标已变化，请等待界面同步后重新按下 PTT')
        if active and not audio_required and target['mode'] not in ('CW', 'USB'):
            raise ValueError('当前语音模式需要麦克风链路')
        future = Future()
        try:
            with self.command_lock:
                if active:
                    if self.ptt_requests.full():
                        raise queue.Full
                    self.ptt_cancel.clear()
                else:
                    self.ptt_cancel.set()
                self.enqueue('ptt', (identity, bool(active), bool(audio_required), target, future))
        except queue.Full:
            raise ValueError('PTT 指令正在处理，请稍候') from None
        self.retry_event.set()
        return future

    def require_receive(self, connection, stage='发射前'):
        # Read-only settling window: never force RX or authorize TX from a
        # cached status. Opening a keying port / CW break-in can leave a short
        # TX tail even though the software key remains released.
        deadline = time.monotonic() + 1.2
        replies = []
        while True:
            reply = self.query(connection, 'TX')
            value = reply or '无有效回包'
            if not replies or replies[-1] != value:
                replies.append(value)
            if reply == 'TX0':
                if len(replies) > 1:
                    log.info('%s：等待接收状态 %s', stage, ' -> '.join(replies))
                return
            if self.stop_event.is_set() or self.ptt_cancel.is_set():
                raise ValueError('发射准备已取消')
            if time.monotonic() >= deadline:
                break
            self.stop_event.wait(.05)
        detail = ' / '.join(replies)
        log.warning('%s：接收状态未确认，TX=%s', stage, detail)
        raise ValueError(f'{stage}接收状态未确认（TX 回读：{detail}）')

    def confirm_receive(self, connection):
        # TX -> RX can settle after the set command has been accepted. Keep
        # the key released and require an explicit RX reply within a bound.
        deadline = time.monotonic() + 1.0
        last = None
        while True:
            last = self.query(connection, 'TX')
            if last == 'TX0':
                return
            if time.monotonic() >= deadline:
                detail = last if last is not None else '无有效回包'
                raise ValueError(f'接收状态未确认（TX 回读：{detail}）')
            self.write_cat(connection, b'TX0;'); connection.flush()
            time.sleep(.03)

    def release_ptt_key(self):
        # Drop the actual CW key before CAT commands or shared-state updates.
        port = self.ptt_cw_port or self.cw_mode_key_port
        if port is not None:
            try:
                if port.is_open:
                    port.dtr = False
            finally:
                if port is self.ptt_cw_port:
                    port.close()
                    self.ptt_cw_port = None
        self.ptt_cw_revision = None
        with self.controller.lock:
            self.controller.cw_monitor = None

    def cw_key_port_path(self, connection):
        port = os.getenv('CW_KEY_PORT', '').strip()
        if not port:
            enhanced = str(connection.port)
            if '-if00-' not in enhanced:
                raise ValueError('请配置 CW_KEY_PORT 为 FT-891 Standard 标准串口')
            port = enhanced.replace('-if00-', '-if01-')
        if os.path.realpath(port) == os.path.realpath(str(connection.port)):
            raise ValueError('CW 键控必须使用 Standard 串口，不能复用 CAT 串口')
        return port

    def set_pc_keying(self, connection, value):
        command = 'EX0712' + str(value)
        self.write_cat(connection, (command + ';').encode('ascii'))
        connection.flush()
        if self.query(connection, 'EX0712') != command:
            raise ValueError('PC KEYING 设置未确认：' + command)

    def enter_cw_mode_keying(self, connection):
        key = self.cw_mode_key_port
        if key is not None and key.is_open and self.cw_mode_keying_ready:
            if self.query(connection, 'EX0712') == 'EX07123':
                return
            self.cw_mode_keying_ready = False
        self.cat_phase = 'CW 模式：初始化键控串口'
        current = self.query(connection, 'EX0712')
        if not current or not re.fullmatch(r'EX0712[0-3]', current):
            raise ValueError('无法读取 PC KEYING 设置')
        if current != 'EX07120':
            self.set_pc_keying(connection, 0)

        if key is None or not key.is_open:
            key = DTRKeyPort(self.cw_key_port_path(connection))
            self.cw_mode_key_port = key
        self.cw_mode_keying_ready = False
        try:
            # Match the proven manual sequence: PC KEYING is OFF while the
            # Standard port opens and DTR is placed in its known key-up state.
            key.dtr = False
            if self.query(connection, 'TX') != 'TX0':
                raise ValueError('打开 CW 键控串口后未确认 RX')
            self.set_pc_keying(connection, 3)
            if self.query(connection, 'TX') != 'TX0':
                raise ValueError('启用 DTR 键控后未确认 RX')
            self.cw_mode_keying_ready = True
        except Exception as error:
            try:
                self.set_pc_keying(connection, 0)
            except Exception as cleanup_error:
                self.cw_mode_key_port = key if key.is_open else None
                self.cw_mode_keying_ready = False
                raise ValueError(f'{error}；无法关闭 PC KEYING，键控串口保持打开：{cleanup_error}') from error
            else:
                key.close()
                self.cw_mode_key_port = None
                self.cw_mode_keying_ready = False
            raise

    def leave_cw_mode_keying(self, connection):
        key = self.cw_mode_key_port
        if key is None:
            return
        self.cat_phase = 'CW 模式：关闭键控'
        errors = []
        try:
            self.write_cat(connection, b'TX0;')
            connection.flush()
            self.confirm_receive(connection)
        except Exception as error:
            errors.append(error)
        # Disable the mapping before closing the port so close-time modem-line
        # changes cannot be interpreted as CW keying.
        self.set_pc_keying(connection, 0)
        if key.is_open:
            key.close()
        self.cw_mode_key_port = None
        self.cw_mode_keying_ready = False
        if errors:
            raise errors[0]

    def release_ptt(self, connection):
        self.release_ptt_key()
        self.write_cat(connection, b'TX0;'); connection.flush()
        self.confirm_receive(connection)
        self.ptt_active_until = 0.0
        self.ptt_identity = None
        self.controller.update_rig(tx=False)
        previous = self.ptt_cw_saved_keying
        if previous and previous != 'EX07123':
            self.write_cat(connection, (previous + ';').encode('ascii')); connection.flush()
            if self.query(connection, 'EX0712') != previous:
                raise ValueError('无法恢复 PC KEYING 设置')
        self.ptt_cw_saved_keying = None

    def prepare_ptt_key(self, connection):
        if self.cw_mode_key_port is not None and self.cw_mode_key_port.is_open and self.cw_mode_keying_ready:
            return
        port = self.cw_key_port_path(connection)
        key = serial.Serial(port=None, baudrate=38400, timeout=.1,
                            write_timeout=.3, rtscts=False, dsrdtr=False, exclusive=True)
        self.ptt_cw_port = key
        key.port = port
        key.dtr = False
        key.rts = False
        key.open()
        previous = self.query(connection, 'EX0712')
        if not previous or not re.fullmatch(r'EX0712[0-3]', previous):
            raise ValueError('无法读取 PC KEYING 设置')
        self.ptt_cw_saved_keying = previous
        if previous != 'EX07123':
            self.write_cat(connection, b'EX07123;'); connection.flush()
            if self.query(connection, 'EX0712') != 'EX07123':
                raise ValueError('PC KEYING 未确认 DTR')

    def process_ptt(self, connection):
        try:
            identity, active, audio_required, requested_target, future = self.ptt_requests.get_nowait()
        except queue.Empty:
            owned = bool(self.ptt_identity and self.controller.snapshot(self.ptt_identity).get('owned'))
            # A dropped browser session or expired control lease must key the rig back to RX.
            if self.ptt_active_until and (time.monotonic() >= self.ptt_active_until
                                          or self.ptt_cancel.is_set()
                                          or (self.ptt_cw_revision is not None and self.ptt_cw_revision != self.controller.target_revision)
                                          or not owned or not self.controller.transmit_enabled
                                          or self.controller.station_mode != 'transceive'):
                self.release_ptt(connection)
                return True
            return False
        if not future.set_running_or_notify_cancel():
            return
        tx_started = False
        try:
            if active:
                target = requested_target
                self.controller.assert_target(target)
                self.synchronize_target(connection, target)
                with self.controller.lock:
                    state = self.controller.snapshot(identity)
                    if (not self.controller.transmit_enabled or self.controller.station_mode != 'transceive' or not state['owned']
                            or not state['rig']['online'] or state['rig']['tx'] is not False
                            or (audio_required and target['mode'] != 'CW' and getattr(self, 'tx_audio_ready', None) is not None
                                and not self.tx_audio_ready(identity))):
                        raise ValueError('仅能在持有控制权且确认处于接收状态时发射')
                    menu = None if target['mode'] == 'CW' else {'LSB': '1105', 'USB': '1105', 'AM': '0605', 'FM': '0901'}.get(state['rig']['mode'])
                    if not menu and audio_required and target['mode'] != 'CW':
                        raise ValueError('当前模式不支持远程麦克风语音发射')
                self.require_receive(connection)
                if menu:
                    command = f'EX{menu}'
                    selected = self.query(connection, command)
                    if selected not in (command+'0', command+'1'):
                        raise ValueError('无法读取电台麦克风输入，取消发射')
                    if selected != command+'1':
                        self.write_cat(connection, (command+'1;').encode('ascii'));connection.flush()
                        if self.query(connection, command) != command+'1':
                            raise ValueError('电台麦克风输入未确认 REAR，取消发射')
                    field = MODE_MIC_FIELD.get(state['rig']['mode'])
                    if field:
                        self.record_mic_select(field, 'rear')
                if target['mode'] == 'CW':
                    self.prepare_ptt_key(connection)
                self.confirm_target(connection, target)
                with self.controller.lock:
                    self.controller.assert_target(target)
                    current = self.controller.snapshot(identity)
                    # Permission/audio can be revoked while serial readback is pending.
                    if (self.ptt_cancel.is_set() or not self.controller.transmit_enabled or self.controller.station_mode != 'transceive' or not current['owned'] or not current['rig']['online']
                            or current['rig']['tx'] is not False or current['rig']['mode'] != state['rig']['mode']
                            or (audio_required and target['mode'] != 'CW' and getattr(self, 'tx_audio_ready', None) is not None
                                and not self.tx_audio_ready(identity))):
                        raise ValueError('发射许可或麦克风链路已失效')
                    self.controller.assert_transmit_policy(identity)
                    tx_started = True
                    if target['mode'] != 'CW':
                        self.write_cat(connection, b'TX1;'); connection.flush()
                    cw_key_port = self.cw_mode_key_port or self.ptt_cw_port
                    if cw_key_port is not None:
                        cw_key_port.dtr = True
                        self.ptt_cw_revision = target['revision']
                        self.controller.cw_monitor = dict(started=time.monotonic(), pulses=None)
                    self.ptt_active_until = time.monotonic() + 60
                    self.ptt_identity = identity
                    self.controller.update_rig(tx=True)
            else:
                self.release_ptt(connection)
            future.set_result({'transmitting': active})
            return True
        except Exception as error:
            if active and (tx_started or self.ptt_cw_port is not None or self.ptt_cw_saved_keying):
                try:
                    self.release_ptt(connection)
                except Exception as release_error:
                    self.ptt_active_until = time.monotonic()
                    future.set_exception(ValueError(str(release_error)))
                    raise
            if not active:
                # Keep the release pending; a reconnect must retry RX immediately.
                self.ptt_active_until = time.monotonic()
            future.set_exception(ValueError(str(error)))
            if active and isinstance(error, ValueError):
                # A rejected preparation or successfully cleaned-up TX does
                # not require reconnecting the CAT serial link.
                return False
            raise

    def request_tune(self, identity, frequency, mode, width):
        if self.stop_event.is_set():
            raise ValueError('CAT 服务已停止')
        self.controller.validate_tune(identity, frequency, mode, width)
        if not FT891_MIN_HZ <= frequency <= FT891_MAX_HZ:
            raise ValueError('电台联动调谐范围为 FT-891 支持的 30 kHz–56 MHz 与当前 SDR 的共同范围')
        self.controller.tune(identity, frequency, mode, width)
        future = Future()
        try:
            self.enqueue('tune', (identity, frequency, mode, width, future))
        except queue.Full:
            raise ValueError('电台调谐正在处理，请稍候') from None
        self.retry_event.set()
        return future

    def read_effective_mode(self, connection, info):
        if info['mode_code'] not in ('1', '2'):
            return decode_mode(info['mode_code']), None
        bfo = self.query(connection, 'EX1107')
        return resolve_ssb_mode(info['mode_code'], bfo, info['frequency']), bfo

    def synchronize_target(self, connection, target):
        identity = target['identity']
        frequency, mode, width = (target[key] for key in ('frequency', 'mode', 'width'))
        if not FT891_MIN_HZ <= frequency <= FT891_MAX_HZ:
            raise ValueError('当前 SDR 频率超出 FT-891 范围（30 kHz–56 MHz），无法同步或发射')
        self.controller.assert_target(target)
        if not self.controller.rig.online:
            raise ValueError('电台已离线，调谐未执行，请重试独立接收')
        if mode != 'CW':
            self.cw_keying_failed_revision = None
        elif self.cw_keying_failed_revision == target['revision']:
            raise ValueError('本次 CW 键控初始化失败，已暂停自动重试；切换到其他模式后再切回 CW')
        if mode != 'CW' and self.cw_mode_key_port is not None:
            self.leave_cw_mode_keying(connection)
        elif mode != 'CW':
            current_keying = self.query(connection, 'EX0712')
            if not current_keying or not re.fullmatch(r'EX0712[0-3]', current_keying):
                raise ValueError('无法读取 PC KEYING 设置')
            if current_keying != 'EX07120':
                self.set_pc_keying(connection, 0)
        elif mode == 'CW' and (self.cw_mode_key_port is None or not self.cw_mode_key_port.is_open):
            current_keying = self.query(connection, 'EX0712')
            if not current_keying or not re.fullmatch(r'EX0712[0-3]', current_keying):
                raise ValueError('无法读取 PC KEYING 设置')
            if current_keying != 'EX07120':
                self.set_pc_keying(connection, 0)
        info = decode_information(self.query(connection, 'IF'))
        if not info or self.query(connection, 'TX') != 'TX0':
            raise ValueError('无法确认电台处于接收状态，调谐未执行')

        def write(command):
            with self.controller.lock:
                self.controller.assert_target(target)
                self.write_cat(connection, (command+';').encode('ascii'))
                connection.flush()
            self.stop_event.wait(.04)

        if info['source'] != 'VFO':
            write('VM')  # V/M key: leave memory without writing any channel.
            info = decode_information(self.query(connection, 'IF'))
            if not info or info['source'] != 'VFO':
                raise ValueError('未确认切换到 VFO，已停止调谐')
        codes = {'LSB':'1','USB':'2','CW':'3','FM':'4','AM':'5'}
        code = info['mode_code'] if decode_mode(info['mode_code']) == mode else codes[mode]
        if decode_mode(info['mode_code']) != mode:
            write('MD0'+code)
        dial = frequency-info['clarifier']
        if not 30000 <= dial <= 31000000:
            raise ValueError('包含澄清器偏移的目标超出联动范围')
        if info['frequency'] != dial:
            write(f'FA{dial:09d}')
        if mode in ('LSB', 'USB'):
            bfo = self.query(connection, 'EX1107')
            if not bfo or not re.fullmatch(r'EX1107[012]', bfo):
                raise ValueError('无法确认 SSB BFO，调谐未完成')
            if resolve_ssb_mode(codes[mode], bfo, dial) != mode:
                desired = 'EX1107' + ('1' if mode == 'LSB' else '0')
                write(desired)
                if self.query(connection, 'EX1107') != desired:
                    raise ValueError('SSB BFO 与目标边带不一致，调谐未完成')
        # encode_width chooses the nearest CAT slot; never round a custom
        # SDR width into an unintended radio bandwidth command.
        encoded = encode_width(mode, width) if width in available_widths(mode) else None
        if encoded and (self.controller.rig.mode != mode or self.controller.rig.width != width or self.controller.rig.estimated):
            narrow, index, _ = encoded
            write(f'NA0{int(narrow)}')
            write(f'SH01{index:02d}')
        shift = self.query(connection, 'IS0')
        if not shift or not re.fullmatch(r'IS0[01][+-]\d{4}', shift):
            raise ValueError('无法确认电台 IF SHIFT')
        if shift[3] == '1' and int(shift[4:]) != 0:
            write('IS00+0000')
            shift = self.query(connection, 'IS0')
            if not shift or not re.fullmatch(r'IS0[01][+-]\d{4}', shift) or (shift[3] == '1' and int(shift[4:]) != 0):
                raise ValueError('电台 IF SHIFT 未归零')
        if target['power'] is not None:
            watts = target['power']
            if not 5 <= watts <= (25 if mode == 'AM' else 100):
                raise ValueError('目标功率超出模式范围')
            if self.query(connection, 'PC') != f'PC{watts:03d}':
                write(f'PC{watts:03d}')
                if self.query(connection, 'PC') != f'PC{watts:03d}':
                    raise ValueError('电台功率未确认')
        actual = decode_information(self.query(connection, 'IF'))
        if not actual:
            raise ValueError('调谐已发送，但没有有效的电台频率回报')
        actual_mode, bfo = self.read_effective_mode(connection, actual)
        actual_width = MODES.get(actual_mode, 2400)
        estimated = True
        if actual_mode in ('LSB','USB','CW'):
            sh = self.query(connection, 'SH0')
            na = self.query(connection, 'NA0')
            if sh and na and re.fullmatch(r'SH0[01]\d{2}', sh) and re.fullmatch(r'NA0[01]', na):
                decoded = decode_width(actual_mode, na[-1]=='1', int(sh[-2:]))
                if decoded:
                    actual_width, estimated = decoded, False
        fields = {k:v for k,v in actual.items() if k != 'mode_code'}
        self.controller.update_rig(**fields, mode=actual_mode, width=actual_width,
                                  estimated=estimated, shift=0, power_setting=target['power'] if target['power'] is not None else self.controller.rig.power_setting, online=True, updated=time.time(), error='')
        if actual['frequency']+actual['clarifier'] != frequency or actual_mode != mode:
            raise ValueError('电台回报与请求不一致，SDR 目标保持不变')
        if encoded and (estimated or actual_width != encoded[2]):
            raise ValueError('电台带宽未确认，SDR 目标保持不变')
        if mode == 'CW':
            try:
                self.enter_cw_mode_keying(connection)
            except Exception as error:
                self.cw_keying_failed_revision = target['revision']
                raise ValueError(f'CW 键控初始化失败，已暂停自动重试：{error}') from error
            self.cw_keying_failed_revision = None
        result = dict(mode_code=actual['mode_code'], width=actual_width, estimated=estimated)
        with self.controller.lock:
            self.controller.assert_target(target)
            self.controller.sync_revision = target['revision']
            self.controller.sync_error = ''
        return result

    def process_tune(self, connection):
        try:
            identity, frequency, mode, width, future = self.tune_requests.get_nowait()
        except queue.Empty:
            return None
        if not future.set_running_or_notify_cancel():
            return None
        try:
            target = self.controller.remote_target(identity)
            if any(target[key] != value for key, value in zip(('frequency','mode','width'), (frequency,mode,width))):
                raise ValueError('旧调谐请求已被新目标替代')
            result = self.synchronize_target(connection, target)
            future.set_result(result)
            return result
        except Exception as error:
            future.set_exception(ValueError(str(error)))

    def confirm_target(self, connection, target, stage='发射前电台'):
        # Read actual values again after microphone preparation. Never use a
        # previous poll's cache to authorize TX.
        if target['power'] is None:
            raise ValueError('尚未确认目标发射功率，请等待回读或设置功率')
        if self.query(connection, 'PC') != f"PC{target['power']:03d}":
            raise ValueError('发射功率与目标不一致')
        encoded = encode_width(target['mode'], target['width']) if target['width'] in available_widths(target['mode']) else None
        if encoded:
            sh, na = self.query(connection, 'SH0'), self.query(connection, 'NA0')
            if not sh or not na or not re.fullmatch(r'SH0[01]\d{2}', sh) or not re.fullmatch(r'NA0[01]', na) or decode_width(target['mode'], na[-1]=='1', int(sh[-2:])) != target['width']:
                raise ValueError('发射前电台带宽未确认')
        shift = self.query(connection, 'IS0')
        if not shift or not re.fullmatch(r'IS0[01][+-]\d{4}', shift) or (shift[3]=='1' and int(shift[4:]) != 0):
            raise ValueError('发射前 IF SHIFT 未确认')
        self.require_receive(connection, stage)
        actual = decode_information(self.query(connection, 'IF'))
        actual_mode = self.read_effective_mode(connection, actual)[0] if actual else 'UNKNOWN'
        if not actual or actual['frequency']+actual['clarifier'] != target['frequency'] or actual_mode != target['mode']:
            raise ValueError('发射前电台频率或模式与目标不一致')
        # IF describes VFO-A. Split can transmit on VFO-B with a different mode.
        if self.query(connection, 'ST') != 'ST0':
            raise ValueError('SPLIT 未确认关闭，无法确认发射频率和边带')
        self.controller.assert_target(target)

    def follow_remote(self, connection):
        if not self.controller.dsp_snapshot()['audio_active']:
            return
        try:
            target = self.controller.remote_target()
            if not self.controller.rig.online or self.controller.rig.tx is not False:
                return
            self.synchronize_target(connection, target)
        except ValueError as error:
            with self.controller.lock:
                self.controller.sync_revision = -1
                self.controller.sync_error = str(error)

    def fail_tune_requests(self, message):
        while True:
            try:
                *_, future = self.tune_requests.get_nowait()
            except queue.Empty:
                return
            if not future.done():
                future.set_exception(ValueError(message))

    def request_power(self, action, mute_speaker=False, remote_start=False):
        if action not in ("on", "off"):
            raise ValueError("电源操作必须是 on 或 off")
        if action == 'off' and self.controller.rig.tx is True:
            raise ValueError('请先松开发射键并确认回到接收，再关闭电台')
        if (mute_speaker or remote_start) and action != "on":
            raise ValueError("开机静音仅适用于开机操作")
        # Legacy mute_speaker is accepted for older clients; volume is knob-controlled.
        mute_speaker = False
        with self.power_lock:
            if self.stop_event.is_set():
                raise ValueError("CAT 服务已停止")
            if self.power_future is not None and not self.power_future.done():
                raise ValueError("电源指令正在处理，请稍候")
            if self.power_requests.full():
                raise ValueError("上一条电源请求尚未清理，请稍候")
            if action == 'on':
                self.remote_start_until = time.monotonic()+30 if remote_start else 0
                # Save display policy before any wake-up bytes reach the rig.
                self.controller.set_local_display_suppressed(remote_start)
            future = Future()
            try:
                self.enqueue('power', (action, mute_speaker, remote_start, future))
            except queue.Full:
                raise ValueError("上一条电源请求尚未清理，请稍候") from None
            self.power_future = future
            self.retry_event.set()
            return future

    def process_power(self, connection):
        try:
            action, mute_speaker, remote_start, future = self.power_requests.get_nowait()
        except queue.Empty:
            return
        self.retry_event.clear()
        if not future.set_running_or_notify_cancel():
            return
        try:
            # FT-891 CAT reference, PS: dummy data, then 1 < delay < 2 s.
            # The serial-owning thread suspends all other queries during this gap.
            self.write_cat(connection, b"PS1;" if action == "on" else b";")
            connection.flush()
            began = time.monotonic()
            if self.stop_event.wait(1.2):
                raise ValueError("CAT 服务已停止，电源指令未发送")
            if time.monotonic() - began >= 2:
                raise ValueError("电源指令唤醒时序超时，请重试")
            self.write_cat(connection, b"PS1;" if action == "on" else b"PS0;")
            connection.flush()
            self.controller.update_rig(af_gain=None)
            self.dim_pending_until = time.monotonic() + 20 if remote_start else 0.0
            future.set_result({"action": action, "status": "sent"})
            log.info("CAT power command sent: %s", action)
            if action == "on":
                self.stop_event.wait(2)
        except Exception as error:
            if not future.done():
                future.set_exception(ValueError(f"电源指令发送失败：{error}"))
            raise

    @staticmethod
    def decode_dimmer(answer):
        if not answer or not re.fullmatch(r'DA\d{8}', answer):
            return None
        values = [int(answer[i:i+2]) for i in range(2, 10, 2)]
        if (1 <= values[0] <= 15 and 1 <= values[1] <= 15
                and all(0 <= v <= 15 for v in values[2:])):
            return values
        return None

    def update_rig_dimmer(self, connection):
        quiet = self.controller.local_display_suppressed
        saved = self.controller.saved_rig_dimmer
        if quiet:
            if not self.dim_pending_until or time.monotonic() > self.dim_pending_until:
                return
            desired = [1, 1, 1]
        elif saved is not None:
            self.dim_pending_until = 0.0
            desired = saved
        else:
            return
        current = self.decode_dimmer(self.query(connection, 'DA'))
        if current is None:
            return
        if quiet and saved is None:
            self.controller.save_rig_dimmer(current[1:])
        # DA is read-only here. Only address the three brightness menus;
        # never send DA set or EX0201 (LCD contrast), even during restore.
        for menu, old, value in zip(('0202', '0203', '0204'), current[1:], desired):
            if old == value:
                continue
            self.write_cat(connection, f'EX{menu}{value:02d};'.encode('ascii'))
            connection.flush()
            self.stop_event.wait(.08)
        actual = self.decode_dimmer(self.query(connection, 'DA'))
        if actual:
            self.controller.update_rig(dimmer=actual)
        if actual is not None and actual[1:] == desired:
            self.dim_pending_until = 0.0
            if not quiet:
                self.controller.save_rig_dimmer(None)
            log.info('CAT rig dimmer confirmed: %s (%s)', actual, 'quiet minimum' if quiet else 'restored')

    def fail_power_requests(self, message):
        while True:
            try:
                _, _, _, future = self.power_requests.get_nowait()
            except queue.Empty:
                return
            if not future.done():
                future.set_exception(ValueError(message))

    def start(self):
        self.thread = threading.Thread(target=self.run, daemon=True, name="cat")
        self.thread.start()

    @staticmethod
    def query(connection, command):
        # Queries and the explicit PS power operation share one serial owner.
        connection.reset_input_buffer()
        connection.write(command.encode("ascii") + b";")
        connection.flush()
        if command == 'TX':
            # Delayed/unsolicited CAT frames may precede the requested status.
            # Keep reading within the original timeout rather than mistaking
            # the first unrelated frame for a failed receive-state check.
            original_timeout = connection.timeout
            deadline = time.monotonic() + (original_timeout or .18)
            pending = b''
            ignored = []
            try:
                while time.monotonic() < deadline:
                    connection.timeout = max(.001, deadline-time.monotonic())
                    chunk = connection.read_until(b';', 128)
                    if not chunk:
                        break
                    pending += chunk
                    while b';' in pending:
                        frame, pending = pending.split(b';', 1)
                        answer = frame.decode('ascii', errors='ignore').strip()
                        if re.fullmatch(r'TX[012]', answer):
                            return answer
                        ignored.append(answer[:80])
                    if len(pending) > 256:
                        break
            finally:
                connection.timeout = original_timeout
            log.warning('CAT TX 回读超时，其他回包=%s，未完成回包=%r', ignored[:8], pending[:80])
            return None
        answer = connection.read_until(b";", 128).decode("ascii", errors="ignore").strip()
        if answer.endswith(";") and answer.startswith(command[:2]):
            return answer[:-1]
        return None

    @staticmethod
    def decode_mic_select(menu, answer):
        prefix = f'EX{menu}'
        if answer == prefix + '0':
            return 'mic'
        if answer == prefix + '1':
            return 'rear'
        return None

    def read_mic_selects(self, connection):
        values = {}
        for field, menu in VOICE_MIC_MENUS.items():
            decoded = self.decode_mic_select(menu, self.query(connection, f'EX{menu}'))
            if decoded is None:
                return None
            values[field] = decoded
        return values

    def record_mic_select(self, field, value):
        with self.controller.lock:
            updated = dict(self.controller.rig.mic_select or {})
            updated[field] = value
            self.controller.update_rig(mic_select=updated)

    def apply_rig_profile(self, connection):
        profiles = self.controller.rig_profiles
        name = 'remote' if self.controller.local_display_suppressed else 'local'
        with profiles.lock:
            revision = profiles.revision
            desired = profiles.values[name].copy()
            capture = profiles.capture_local or (name == 'local' and profiles.local_capture_allowed)
            if profiles.applied == (name, revision):
                return
        if time.monotonic() < getattr(self, 'profile_retry_at', 0):
            return
        self.profile_retry_at = time.monotonic()+1
        if self.query(connection, 'TX') != 'TX0':
            return
        try:
            dimmer = self.decode_dimmer(self.query(connection, 'DA'))
            if not dimmer:
                raise ValueError('背光回读不可用')
            mic_select = self.read_mic_selects(connection)
            if not mic_select:
                raise ValueError('发射语音输入回读不可用')
            current = dict(zip(('key_backlight', 'lcd_backlight', 'tx_backlight'), dimmer[1:]), **mic_select)
            with profiles.lock:
                if revision != profiles.revision or name != ('remote' if self.controller.local_display_suppressed else 'local'):
                    return
                if capture:
                    profiles.capture(current)
                    profiles.capture_local = False
                revision = profiles.revision
                desired = profiles.values[name].copy()
                previous_phase = getattr(self, 'cat_phase', '常规控制')
                self.cat_phase = '应用' + ('远程' if name == 'remote' else '本地') + '操作配置'
                try:
                    for field, value in desired.items():
                        if name != ('remote' if self.controller.local_display_suppressed else 'local'):
                            return
                        if value is None or current[field] == value:
                            continue
                        if field in BACKLIGHT_MENUS:
                            command = f"EX{BACKLIGHT_MENUS[field]}{value:02d}"
                        elif field in VOICE_MIC_MENUS:
                            command = f"EX{VOICE_MIC_MENUS[field]}{'1' if value == 'rear' else '0'}"
                        else:
                            continue
                        self.write_cat(connection, (command+';').encode('ascii')); connection.flush()
                        self.stop_event.wait(.04)
                    actual_dimmer = self.decode_dimmer(self.query(connection, 'DA'))
                    actual_mic = self.read_mic_selects(connection)
                    if not actual_dimmer or not actual_mic:
                        raise ValueError('应用后回读不可用')
                    actual = dict(zip(('key_backlight', 'lcd_backlight', 'tx_backlight'), actual_dimmer[1:]), **actual_mic)
                    if any(value is not None and actual[field] != value for field, value in desired.items()):
                        raise ValueError('电台回读与配置方案不一致')
                    profiles.applied = (name, revision)
                    profiles.error = '本地配置尚有未记录项，请在配置页填写；未记录项保持当前值' if name == 'local' and any(value is None for value in desired.values()) else ''
                    self.controller.update_rig(dimmer=actual_dimmer, mic_select=actual_mic)
                finally:
                    self.cat_phase = previous_phase
        except (ValueError, OSError) as error:
            with profiles.lock:
                profiles.error = str(error)

    def read_cw_configuration_once(self, connection):
        # An explicit local diagnostic request, consumed exactly once. These
        # menu reads are deliberately excluded from periodic CAT polling.
        request = '/tmp/cw-config-read.request'
        try:
            os.unlink(request)
        except FileNotFoundError:
            return
        result = {}
        reply = self.query(connection, 'TX')
        result['TX'] = dict(reply=reply, updated=time.time())
        if reply == 'TX0':
            for command in ('BI', 'EX0708', 'EX0709', 'EX0712', 'EX0713', 'KR'):
                result[command] = dict(reply=self.query(connection, command), updated=time.time())
        self.controller.update_rig(cw_config=result)

    def run(self):
        while not self.stop_event.is_set():
            try:
                port = self.port
                if not port:
                    candidates = glob.glob("/dev/serial/by-id/*if00*")
                    if len(candidates) != 1:
                        raise RuntimeError("请配置 CAT_PORT 为 FT-891 Enhanced 串口")
                    port = candidates[0]
                connection = serial.Serial(port=None, baudrate=self.baud, timeout=.18,
                                           write_timeout=.3, stopbits=serial.STOPBITS_TWO,
                                           rtscts=False, dsrdtr=False, exclusive=True)
                connection.port = port
                connection.dtr = False
                connection.rts = False
                with connection:
                    if self.ptt_active_until or self.ptt_cw_saved_keying:
                        self.release_ptt(connection)
                    failures = 0
                    cached_mode = None
                    last_mode_report = None
                    filter_values = {"shift": 0, "width": 2400}
                    width_estimated = True
                    tx = None
                    last_tx = 0.0
                    meter_next = 0.0
                    meter_index = 0
                    meters = {}
                    meter_tx = None
                    slow_commands = ("AG0", "DA", "PC", "NR0", "PA0", "RA0", "EX1105", "EX0605", "EX0901")
                    slow_index = 0
                    next_slow = 0.0
                    next_filter = 0.0
                    next_sync = 0.0
                    while not self.stop_event.is_set():
                        applied, ptt_changed = self.process_commands(connection)
                        if applied:
                            cached_mode = applied['mode_code']
                            filter_values = {'width': applied['width'], 'shift': self.controller.rig.shift}
                            width_estimated = applied['estimated']
                            next_slow = 0.0
                            next_filter = 0.0
                        self.read_cw_configuration_once(connection)
                        began = time.monotonic()
                        info = decode_information(self.query(connection, "IF"))
                        if not info:
                            failures += 1
                            if failures >= 3:
                                self.power_off_observed = True
                            if failures >= 3:
                                raise RuntimeError("FT-891 CAT 无有效应答，请检查串口及波特率")
                            self.stop_event.wait(max(0, .1 - (time.monotonic() - began)))
                            continue
                        failures = 0
                        if getattr(self, 'power_off_observed', False):
                            if time.monotonic() >= getattr(self, 'remote_start_until', 0):
                                self.controller.set_local_display_suppressed(False)
                            self.power_off_observed = False
                            self.controller.rig_profiles.applied = None
                        self.apply_rig_profile(connection)
                        code = info.pop("mode_code")
                        name, bfo = self.read_effective_mode(connection, dict(info, mode_code=code))
                        changed = cached_mode != (code, name)
                        if changed:
                            filter_values = {"width": MODES.get(name, 2400), "shift": 0}
                            width_estimated = True
                            cached_mode = (code, name)
                            slow_index = 0
                            next_slow = began
                            next_filter = 0.0

                        # Read the filter as a single group. Never combine a new
                        # mode's SH reply with a previous mode's NA cache.
                        if began >= next_filter:
                            next_filter = began + .5
                            shift_reply = self.query(connection, 'IS0')
                            if shift_reply and re.fullmatch(r'IS0[01][+-]\d{4}', shift_reply):
                                filter_values['shift'] = int(shift_reply[4:]) if shift_reply[3] == '1' else 0
                            if name in ('LSB', 'USB', 'CW'):
                                sh = self.query(connection, 'SH0')
                                na = self.query(connection, 'NA0')
                                decoded = None
                                if sh and na and re.fullmatch(r'SH0[01]\d{2}', sh) and re.fullmatch(r'NA0[01]', na):
                                    decoded = decode_width(name, na[-1] == '1', int(sh[-2:]))
                                width_estimated = decoded is None
                                if decoded is not None:
                                    filter_values['width'] = decoded
                            confirmed = decode_information(self.query(connection, 'IF'))
                            confirmed_mode, confirmed_bfo = self.read_effective_mode(connection, confirmed) if confirmed else ('UNKNOWN', None)
                            if not confirmed or confirmed['mode_code'] != code or confirmed_mode != name:
                                cached_mode = None
                                next_filter = 0.0
                                continue
                            confirmed.pop('mode_code')
                            info = confirmed
                            bfo = confirmed_bfo

                        # Keep the dial query on a 100 ms cadence. Slow-changing
                        # filter/menu values are spread across later iterations so
                        # they do not hold up every frequency update.
                        if began >= next_slow:
                            command = slow_commands[slow_index]
                            answer = self.query(connection, command)
                            slow_index = (slow_index + 1) % len(slow_commands)
                            next_slow = began + .25
                            if command in ('PA0', 'RA0'):
                                self.update_frontend(command, answer)
                            elif command == 'NR0':
                                self.update_dnr(answer, self.query(connection, 'RL0'))
                            elif command == "AG0" and answer and re.fullmatch(r"AG0\d{3}", answer):
                                self.controller.update_rig(af_gain=int(answer[3:]))
                            elif command == "DA":
                                dimmer = self.decode_dimmer(answer)
                                if dimmer:
                                    self.controller.update_rig(dimmer=dimmer)
                            elif command == 'PC' and answer and re.fullmatch(r'PC\d{3}', answer):
                                value = int(answer[2:])
                                if 5 <= value <= 100:
                                    self.controller.update_rig(power_setting=value)
                            elif command in MIC_COMMAND_FIELD:
                                field, menu = MIC_COMMAND_FIELD[command]
                                decoded = self.decode_mic_select(menu, answer)
                                if decoded is not None:
                                    self.record_mic_select(field, decoded)
                        mode_report = (code, name, bfo, info['frequency']//1000000)
                        if code in ('1', '2') and mode_report != last_mode_report:
                            log.info('CAT SSB frequency=%s IF mode=%s BFO=%s resolved=%s',
                                     info['frequency'], code, bfo, name)
                            last_mode_report = mode_report
                        if ptt_changed or began - last_tx >= .5:
                            tx = self.query(connection, "TX")
                            last_tx = began
                        transmitting = (tx[2:] != '0') if tx and re.fullmatch(r'TX[012]', tx) else None
                        if transmitting != meter_tx:
                            meters = {}
                            meter_tx = transmitting
                            meter_next = 0.0
                        if began >= meter_next and transmitting is not None:
                            command = ('RM5', 'RM6')[meter_index % 2] if transmitting else 'RM1'
                            meter_index += 1
                            meter_next = began + .25
                            answer = self.query(connection, command)
                            key = {'RM1': 's', 'RM5': 'power', 'RM6': 'swr'}[command]
                            if answer and re.fullmatch(command + r'\d{3}', answer) and 0 <= int(answer[3:]) <= 255:
                                meters[key] = {'raw': int(answer[3:]), 'updated': time.time()}
                                if key == 'swr' and transmitting and self.protect_swr(connection, int(answer[3:])):
                                    # Do not publish the cached TX1 after the cut.
                                    tx = 'TX0'
                                    transmitting = False
                                    meter_tx = False
                                    meters = {}
                                    meter_next = 0.0
                            else:
                                meters.pop(key, None)
                        self.controller.update_rig(**info, mode=name, **filter_values,
                            online=True, updated=time.time(), error="", estimated=width_estimated,
                            meters=meters.copy(),
                            tx=(tx[2:] != "0") if tx and re.fullmatch(r"TX[012]", tx) else None)
                        if time.monotonic() >= next_sync:
                            next_sync = time.monotonic() + 2
                            self.follow_remote(connection)
                            if self.controller.dsp_snapshot()['audio_active']:
                                cached_mode = None
                        self.stop_event.wait(max(0, .1 - (time.monotonic() - began)))
                    if self.ptt_active_until or self.ptt_cw_port is not None:
                        self.release_ptt(connection)
                    if self.stop_event.is_set() and self.cw_mode_key_port is not None:
                        self.leave_cw_mode_keying(connection)
            except Exception as error:
                try:
                    self.release_ptt_key()
                except Exception as key_error:
                    log.warning("CW 电键释放失败: %s", key_error)
                log.warning("CAT: %s", error)
                self.controller.update_rig(online=False, tx=None, error=str(error), estimated=True)
                self.fail_cw_requests(f'CAT 串口不可用：{error}')
                self.fail_power_requests(f"CAT 串口不可用：{error}")
                self.fail_rf_power_requests(f'CAT 串口不可用：{error}')
                self.fail_tune_requests(f"CAT 串口不可用：{error}")
                self.fail_dnr_requests(f'CAT 串口不可用：{error}')
                self.fail_frontend_requests(f'CAT 串口不可用：{error}')
                # Keep ownership/heartbeat/release responsive without a radio.
                retry_at = time.monotonic() + 3
                while not self.stop_event.is_set():
                    self.process_commands(None)
                    if self.retry_event.wait(min(.1, max(0, retry_at-time.monotonic()))):
                        self.retry_event.clear()
                        break
                    if time.monotonic() >= retry_at:
                        break

    def fail_cw_requests(self, message):
        self.cw_cancel.set()
        while True:
            try:
                *_, future = self.cw_requests.get_nowait()
            except queue.Empty:
                break
            if not future.done():
                future.set_exception(ValueError(message))

    def close(self):
        self.stop_event.set()
        self.retry_event.set()
        self.fail_cw_requests('CAT 服务已停止')
        self.fail_power_requests("CAT 服务已停止")
        self.fail_rf_power_requests('CAT 服务已停止')
        self.fail_tune_requests('CAT 服务已停止')
        self.fail_dnr_requests('CAT 服务已停止')
        self.fail_frontend_requests('CAT 服务已停止')
        while True:
            try:
                _, future = self.control_requests.get_nowait()
            except queue.Empty:
                break
            if not future.done():
                future.set_exception(ValueError('CAT 服务已停止'))
        if self.thread:
            self.thread.join(timeout=3)
