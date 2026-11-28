"""Bounded CAT mutation journal; disk writes never run in the keying thread."""
import json
import logging
import logging.handlers
import os
import queue
import threading
import time
from collections import deque
from pathlib import Path

log = logging.getLogger(__name__)


class AuditStore:
    def __init__(self):
        base = Path(os.getenv('SETTINGS_FILE', '/data/receiver.json')).parent
        self.path = base / 'cat-operations.jsonl'
        self.rows = deque(maxlen=2000)
        self.lock = threading.Lock()
        self.pending = queue.Queue(maxsize=4096)
        self.storage_error = None
        try:
            for path in [Path(str(self.path)+'.'+str(i)) for i in (3, 2, 1)] + [self.path]:
                if path.exists():
                    with path.open() as source:
                        for line in source:
                            try:
                                row = json.loads(line)
                                if isinstance(row, dict) and isinstance(row.get('command'), str):
                                    self.rows.append(row)
                            except (ValueError, TypeError):
                                continue
        except OSError as error:
            self.storage_error = str(error)
        threading.Thread(target=self.persist, name='cat-audit', daemon=True).start()

    def persist(self):
        handler = None
        while True:
            row = self.pending.get()
            try:
                if handler is None:
                    self.path.parent.mkdir(parents=True, exist_ok=True)
                    handler = logging.handlers.RotatingFileHandler(
                        self.path, maxBytes=1024*1024, backupCount=3, encoding='utf-8')
                    handler.setFormatter(logging.Formatter('%(message)s'))
                record = logging.LogRecord('cat.audit', logging.INFO, '', 0,
                                          json.dumps(row, ensure_ascii=False), (), None)
                # Use emit's underlying operations directly so I/O errors are
                # visible in the settings API rather than swallowed by logging.
                if handler.shouldRollover(record):
                    handler.doRollover()
                handler.stream.write(handler.format(record)+'\n')
                handler.flush()
                self.storage_error = None
            except Exception as error:
                self.storage_error = str(error)
                log.warning('CAT 操作日志保存失败: %s', error)
                if handler is not None:
                    handler.close()
                    handler = None
            finally:
                self.pending.task_done()

    def record(self, command, phase, status, error=None):
        row = dict(time=time.time(), command=command+';', phase=phase,
                   status=status, error=str(error)[:300] if error else None)
        with self.lock:
            self.rows.append(row)
        try:
            self.pending.put_nowait(row)
        except queue.Full:
            self.storage_error = '磁盘日志队列已满；最新操作仅保留在内存'

    def snapshot(self, limit=300):
        with self.lock:
            return dict(entries=list(self.rows)[-max(1, min(limit, 1000)):][::-1],
                        storage_error=self.storage_error)


store = AuditStore()


def write_operation(connection, payload, phase):
    commands = [part.strip() for part in payload.decode('ascii').split(';') if part.strip()]
    try:
        written = connection.write(payload)
        if written != len(payload):
            raise OSError(f'串口写入不完整：{written}/{len(payload)} 字节')
    except Exception as error:
        for command in commands:
            store.record(command, phase, 'error', error)
        raise
    for command in commands:
        store.record(command, phase, 'written')
    return written
