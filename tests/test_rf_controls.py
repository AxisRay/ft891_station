"""Power control tests with fake serial and an app whose lifespan never starts."""
import asyncio
import os
import tempfile
from concurrent.futures import Future
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from fastapi import HTTPException
from starlette.requests import Request
from backend.app import create_app, RFPower
from backend.core import Controller
from backend.hardware import CatWorker

CLIENT = 'a' * 32


class RFPowerTests(unittest.TestCase):
    def worker(self):
        c = Controller()
        c.update_rig(online=True, tx=False, mode='USB')
        c.acquire(CLIENT)
        return CatWorker(c, '/never-open-device', 38400)

    def test_serial_write_and_readback_without_ptt(self):
        w = self.worker()
        future = w.request_rf_power(CLIENT, 30)
        serial = Mock()
        serial.write.side_effect = len
        with patch.object(w, 'query', side_effect=['TX0', 'PC030']):
            w.process_rf_power(serial)
        serial.write.assert_called_once_with(b'PC030;')
        self.assertEqual(future.result(), {'watts': 30})
        self.assertEqual(w.controller.rig.power_setting, 30)

    def test_lost_owner_tx_am_and_cancelled_requests_never_write(self):
        for situation in ('owner', 'tx', 'am', 'cancel'):
            w = self.worker()
            future = w.request_rf_power(CLIENT, 50)
            if situation == 'owner':
                w.controller.release(CLIENT)
            elif situation == 'am':
                w.controller.update_rig(mode='AM')
            elif situation == 'cancel':
                future.cancel()
            serial = Mock()
            with patch.object(w, 'query', return_value='TX1' if situation == 'tx' else 'TX0'):
                w.process_rf_power(serial)
            serial.write.assert_not_called()
            if situation != 'cancel':
                self.assertIsInstance(future.exception(), ValueError)

    def test_100w_requires_second_request_and_token_is_single_use(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {'DATA_DIR': folder}):
            app = create_app()
        c = app.state.controller
        c.demo = False
        c.update_rig(online=True, tx=False, mode='USB')
        c.acquire(CLIENT)
        completed = Future()
        completed.set_result({'watts': 100})
        cat = Mock()
        cat.request_rf_power.return_value = completed
        app.state.engine = SimpleNamespace(cat=cat)
        endpoint = next(r.endpoint for r in app.routes if getattr(r, 'path', '') == '/api/rig/rf-power')
        request = Request({'type': 'http', 'headers': [(b'x-receiver-client', CLIENT.encode())]})
        async def scenario():
            first = await endpoint(RFPower(watts=100), request)
            self.assertTrue(first['requires_confirmation'])
            cat.request_rf_power.assert_not_called()
            second = await endpoint(RFPower(watts=100, confirmation=first['confirmation']), request)
            self.assertEqual(second, {'watts': 100})
            cat.request_rf_power.assert_called_once_with(CLIENT, 100)
            replay = await endpoint(RFPower(watts=100, confirmation=first['confirmation']), request)
            self.assertTrue(replay['requires_confirmation'])
            self.assertEqual(cat.request_rf_power.call_count, 1)
            c.epoch += 1
            changed = await endpoint(RFPower(watts=100, confirmation=replay['confirmation']), request)
            self.assertTrue(changed['requires_confirmation'])
            self.assertEqual(cat.request_rf_power.call_count, 1)
            with patch('backend.app.time.monotonic', return_value=10**12):
                expired = await endpoint(RFPower(watts=100, confirmation=changed['confirmation']), request)
                self.assertTrue(expired['requires_confirmation'])
            self.assertEqual(cat.request_rf_power.call_count, 1)
            c.update_rig(tx=True)
            with self.assertRaises(HTTPException):
                await endpoint(RFPower(watts=15), request)
        asyncio.run(scenario())


if __name__ == '__main__':
    unittest.main()
