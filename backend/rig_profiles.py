"""Local and remote operating preferences; LCD contrast is never included."""
import json
import logging
import threading
from pathlib import Path

BACKLIGHT_FIELDS = ('key_backlight', 'lcd_backlight', 'tx_backlight')
MIC_FIELDS = ('ssb_mic_select', 'am_mic_select', 'fm_mic_select')
FIELDS = BACKLIGHT_FIELDS + MIC_FIELDS
MIC_VALUES = ('mic', 'rear')


def _valid_value(field, value):
    if field in BACKLIGHT_FIELDS:
        return type(value) is int and 1 <= value <= 15
    if field in MIC_FIELDS:
        return value in MIC_VALUES
    return False


class RigProfiles:
    def __init__(self, path, legacy=None):
        self.path = Path(path) if path else None
        self.lock = threading.RLock()
        self.revision = 0
        self.applied = None
        self.error = ''
        self.capture_local = False
        self.values = {
            'remote': dict(
                key_backlight=1,
                lcd_backlight=1,
                tx_backlight=1,
                ssb_mic_select='rear',
                am_mic_select='rear',
                fm_mic_select='rear',
            ),
            'local': dict.fromkeys(FIELDS),
        }
        if legacy:
            self.values['local'].update(zip(BACKLIGHT_FIELDS, legacy))
        if self.path and self.path.exists():
            try:
                saved = json.loads(self.path.read_text())
                for name in self.values:
                    for field in FIELDS:
                        value = saved.get(name, {}).get(field)
                        if value is None and name == 'local':
                            continue
                        if _valid_value(field, value):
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
                if field in FIELDS and values['local'][field] is None and _valid_value(field, value):
                    values['local'][field] = value
                    changed = True
            if changed:
                self.save(values)
