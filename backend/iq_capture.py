"""Admin-triggered passive IQ snapshot; never opens or controls a device."""
import json
import logging
from pathlib import Path
import threading
import time

import numpy as np

log = logging.getLogger(__name__)


class IQCapture:
    def __init__(self, directory='/tmp'):
        self.directory = Path(directory)
        self.request = self.directory / 'radio-iq-capture.request'
        self.next_poll = 0.0
        self.buffer = None
        self.count = 0
        self.metadata = None
        self.writer = None

    def feed(self, iq, *, rate, center, epoch, receiver):
        if self.buffer is None:
            now = time.monotonic()
            if now < self.next_poll:
                return
            self.next_poll = now + 1
            if self.writer and self.writer.is_alive():
                return
            try:
                request = self.request.read_text().strip()
                self.request.unlink()
            except FileNotFoundError:
                return
            except OSError:
                log.exception('Cannot read passive IQ capture request')
                return
            try:
                duration = min(30, max(2, int(request or '2')))
            except ValueError:
                duration = 2
            self.buffer = np.empty(int(rate * duration), dtype=np.complex64)
            self.count = 0
            self.metadata = dict(rate=rate, center=center, epoch=epoch,
                                 receiver=receiver.copy(), time=time.time())
        if (epoch != self.metadata['epoch'] or center != self.metadata['center']
                or rate != self.metadata['rate'] or receiver != self.metadata['receiver']):
            self.buffer = None
            log.warning('IQ capture cancelled: receiving parameters changed')
            return
        count = min(len(iq), len(self.buffer) - self.count)
        self.buffer[self.count:self.count + count] = iq[:count]
        self.count += count
        if self.count == len(self.buffer):
            data, metadata = self.buffer, self.metadata
            self.buffer = None
            self.writer = threading.Thread(target=self._save, args=(data, metadata),
                                           daemon=True, name='iq-snapshot')
            self.writer.start()

    def _save(self, data, metadata):
        try:
            path = self.directory / 'radio-iq-capture.npy'
            temporary = path.with_suffix('.tmp')
            with temporary.open('wb') as output:
                np.save(output, data, allow_pickle=False)
            temporary.replace(path)
            metadata['samples'] = len(data)
            meta_path = self.directory / 'radio-iq-capture.json'
            temporary = meta_path.with_suffix('.tmp')
            temporary.write_text(json.dumps(metadata))
            temporary.replace(meta_path)
            log.info('Passive IQ snapshot saved: %s samples at %s Hz', len(data), metadata['rate'])
        except OSError:
            log.exception('Passive IQ snapshot failed')

    def close(self):
        if self.writer:
            self.writer.join(timeout=4)
