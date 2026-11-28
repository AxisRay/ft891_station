#!/usr/bin/env python3
"""Manual FT-891 CW relay diagnosis. Run only when ready to transmit.

This deliberately bypasses the web app and sends only the CAT/keying steps
needed to distinguish TX entry/exit from DTR Morse keying. It does not run
automatically in the test suite.
"""
import argparse
import fcntl
import os
import select
import struct
import sys
import termios
import time

# The script is run from tests/ and may be bind-mounted into a container.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.cw import plan
from backend.cat_protocol import decode_information, decode_mode


class LinuxSerial:
    """Small exclusive 8N1 serial adapter using only the Python stdlib."""
    def __init__(self, path, baud, timeout=1.0):
        self.path = path
        self.timeout = timeout
        self.fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            attrs = termios.tcgetattr(self.fd)
            attrs[0] = termios.IGNBRK
            attrs[1] = 0
            attrs[2] = termios.CLOCAL | termios.CREAD | termios.CS8
            attrs[3] = 0
            speed = getattr(termios, f"B{baud}")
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

    def set_dtr(self, enabled):
        bit = struct.pack("I", termios.TIOCM_DTR)
        request = termios.TIOCMBIS if enabled else termios.TIOCMBIC
        fcntl.ioctl(self.fd, request, bit)

    def reset_input_buffer(self):
        termios.tcflush(self.fd, termios.TCIFLUSH)

    def write(self, data):
        view = memoryview(data)
        while view:
            _, writable, _ = select.select([], [self.fd], [], self.timeout)
            if not writable:
                raise TimeoutError(f"串口写入超时：{self.path}")
            count = os.write(self.fd, view)
            view = view[count:]

    def flush(self):
        termios.tcdrain(self.fd)

    def read_until(self, terminator):
        result = bytearray()
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            readable, _, _ = select.select([self.fd], [], [], max(0, deadline-time.monotonic()))
            if not readable:
                break
            try:
                chunk = os.read(self.fd, 256)
            except BlockingIOError:
                continue
            result.extend(chunk)
            if terminator in result:
                return bytes(result[:result.index(terminator)+len(terminator)])
        return bytes(result)

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None


def ask(prompt, expected="ENTER"):
    answer = input(f"\n{prompt}\n输入 {expected} 继续（其他内容中止）：").strip()
    if answer.lower() != expected.lower():
        raise KeyboardInterrupt("用户中止")


def cat(connection, command):
    wire = (command + ";").encode("ascii")
    connection.reset_input_buffer()
    connection.write(wire)
    connection.flush()
    reply = connection.read_until(b";").decode("ascii", errors="replace").strip()
    print(f"{time.strftime('%H:%M:%S')} CAT > {wire.decode().strip()}  CAT < {reply or '<无应答>'}", flush=True)
    return reply[:-1] if reply.endswith(";") else reply


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cat-port", default="/dev/serial/by-id/usb-Silicon_Labs_CP2105_Dual_USB_to_UART_Bridge_Controller_01C7BE8D-if00-port0", help="FT-891 Enhanced CAT 串口")
    parser.add_argument("--key-port", default="/dev/serial/by-id/usb-Silicon_Labs_CP2105_Dual_USB_to_UART_Bridge_Controller_01C7BE8D-if01-port0", help="FT-891 Standard 键控串口")
    parser.add_argument("--baud", type=int, default=38400)
    parser.add_argument("--wpm", type=int, default=20)
    args = parser.parse_args()
    if os.path.realpath(args.cat_port) == os.path.realpath(args.key_port):
        parser.error("CAT 与键控必须使用不同串口（FT-891 Enhanced 与 Standard）")

    text, pulses = plan("CQCQCQ", args.wpm)
    cat_port = key_port = None
    saved_keying = None
    cleanup_required = False
    try:
        print("FT-891 手动 CW 诊断：不会发送 TX1；预检后仅用 DTR 点划发送 CQCQCQ。")
        print("DTR 键控本身可能令电台发射；每个 DTR 电平变化都会带时间戳输出。")
        ask("确认电台已接好假负载/天线，频率和发射条件安全，并且你准备好手动执行。", "ok")

        cat_port = LinuxSerial(args.cat_port, args.baud, timeout=1)
        print(f"CAT={args.cat_port} ({args.baud})  KEY={args.key_port} ({args.baud})")

        # Capture radio state before opening the Standard port: opening that
        # USB serial interface can change DTR and key the radio if PC KEYING
        # is already assigned to DTR.
        state = cat(cat_port, "TX")
        if state != "TX0":
            raise RuntimeError(f"打开键控串口前电台就不是 RX（TX 查询返回 {state!r}），停止测试")
        info = decode_information(cat(cat_port, "IF"))
        if not info or decode_mode(info["mode_code"]) != "CW":
            raise RuntimeError("CAT 未确认当前模式为 CW，停止测试")
        saved_keying = cat(cat_port, "EX0712")
        if saved_keying not in {f"EX0712{i}" for i in range(4)}:
            raise RuntimeError(f"无法读取 PC KEYING 原设置：{saved_keying!r}")
        print(f"原 PC KEYING 设置：{saved_keying}")

        cleanup_required = True  # Opening the Standard port can itself change DTR.
        key_port = LinuxSerial(args.key_port, args.baud, timeout=1)
        key_port.set_dtr(False)
        print("Standard 键控串口已打开并请求 DTR=低。", flush=True)

        if saved_keying != "EX07123":
            cat_port.write(b"EX07123;")
            cat_port.flush()
            actual = cat(cat_port, "EX0712")
            if actual != "EX07123":
                raise RuntimeError(f"DTR 设置未确认：{actual!r}")
        else:
            print("PC KEYING 已是 DTR；跳过设置写入。")

        print(f"开始 DTR-only 发送 {text}，{args.wpm} WPM；全程不发送 TX1。", flush=True)
        for active, duration in pulses:
            key_port.set_dtr(active)
            print(f"{time.strftime('%H:%M:%S')} DTR={'按下' if active else '释放'} 持续 {duration:.3f}s", flush=True)
            time.sleep(duration)
        key_port.set_dtr(False)
        print("CQCQCQ 完成；DTR 已释放。")
        print(f"发送完成后状态检查：{cat(cat_port, 'TX')}", flush=True)
    except KeyboardInterrupt as error:
        print(f"\n中止：{error or '用户中止'}", file=sys.stderr)
    finally:
        if key_port is not None:
            try:
                if key_port.is_open:
                    key_port.set_dtr(False)
            except Exception as error:
                print(f"释放 DTR 失败：{error}", file=sys.stderr)
        if key_port is not None:
            key_port.close()
        if cat_port is not None and cat_port.is_open:
            if cleanup_required:
                try:
                    cat_port.write(b"TX0;")
                    cat_port.flush()
                    print(f"{time.strftime('%H:%M:%S')} CAT > TX0;（安全收尾）", flush=True)
                except Exception as error:
                    print(f"发送 TX0 失败：{error}；请立即确认电台已回到 RX。", file=sys.stderr)
            if saved_keying and saved_keying != "EX07123":
                try:
                    cat_port.write((saved_keying + ";").encode("ascii"))
                    cat_port.flush()
                    actual = cat(cat_port, "EX0712")
                    if actual != saved_keying:
                        print(f"恢复 PC KEYING 未确认：期望 {saved_keying}，收到 {actual!r}", file=sys.stderr)
                except Exception as error:
                    print(f"恢复 PC KEYING 失败：{error}", file=sys.stderr)
            try:
                print(f"收尾后 TX 状态：{cat(cat_port, 'TX')}", flush=True)
            except Exception as error:
                print(f"收尾后无法读取 TX 状态：{error}", file=sys.stderr)
        if cat_port is not None:
            cat_port.close()
        print("串口已关闭。")


if __name__ == "__main__":
    main()
