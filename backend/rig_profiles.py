"""Local and remote operating preferences; LCD contrast is never included."""
import json
import logging
import threading
from pathlib import Path

FIELDS = ('key_backlight', 'lcd_backlight', 'tx_backlight')


class RigProfiles:
    def __init__(self, path, legacy=None):
        self.path = Path(path) if path else None
        self.lock = threading.RLock()
        self.revision = 0
        self.applied = None
        self.error = ''
        self.capture_local = False
        self.values = {'remote': dict(key_backlight=1, lcd_backlight=1, tx_backlight=1),
                       'local': dict.fromkeys(FIELDS)}
        if legacy:
            self.values['local'].update(zip(FIELDS, legacy))
        if self.path and self.path.exists():
            try:
                saved = json.loads(self.path.read_text())
                for name in self.values:
                    for field in FIELDS:
                        value = saved.get(name, {}).get(field)
                        if value is None and name == 'local':
                            continue
                        low, high = 1, 15
                        if type(value) is int and low <= value <= high:
                            self.values[name][field] = value
            except (ValueError, TypeError, AttributeError, OSError):
                logging.getLogger(__name__).warning('忽略无效的电台操作配置文件')

    def snapshot(self):
        with self.lock:
            return dict(profiles={name: values.copy() for name, values in self.values.items()},
                        revision=self.revision, applied=self.applied, error=self.error)

    def save(self, values):
        with self.lock:
            # Copy only the allowlisted fields, excluding legacy contrast data.
            clean = {name: {field: values[name][field] for field in FIELDS} for name in self.values}
            if self.path:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                temporary = self.path.with_suffix('.tmp')
                temporary.write_text(json.dumps(clean))
                temporary.replace(self.path)
            self.values = clean
            self.revision += 1
            self.error = ''

    def capture(self, current):
        with self.lock:
            values = {name: row.copy() for name, row in self.values.items()}
            changed = False
            for field, value in current.items():
                if values['local'][field] is None:
                    values['local'][field] = value
                    changed = True
            if changed:
                self.save(values)
