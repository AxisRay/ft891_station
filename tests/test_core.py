import unittest
from backend.core import Controller, passband


class OwnershipTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.control = Controller(clock=lambda: self.now)

    def test_only_one_owner_and_release_is_authorized(self):
        self.control.acquire("a")
        with self.assertRaises(ValueError):
            self.control.acquire("b")
        self.control.release("b")
        self.assertTrue(self.control.snapshot("a")["owned"])
        self.control.release("a")
        self.assertFalse(self.control.snapshot()["independent"])

    def test_heartbeat_expiry_and_latest_rig_frequency(self):
        self.control.acquire("a")
        self.now = 25
        self.control.heartbeat("a")
        self.control.update_rig(frequency=14200000, mode="USB", online=True)
        self.now = 54
        self.assertTrue(self.control.snapshot()["independent"])
        self.assertTrue(self.control.snapshot('a')['owned'])
        self.now = 56
        snapshot = self.control.snapshot()
        self.assertFalse(snapshot["independent"])
        self.assertEqual(snapshot["receiver"]["frequency"], 14200000)
        with self.assertRaises(ValueError):
            self.control.heartbeat("a")

    def test_rejects_gap_and_unauthorized_tuning(self):
        self.control.acquire("a")
        for frequency in (0, 50000000, 300000000):
            with self.assertRaises(ValueError):
                self.control.tune("a", frequency, "USB", 2400)
        with self.assertRaises(ValueError):
            self.control.tune("b", 7100000, "USB", 2400)
        with self.assertRaises(ValueError):
            self.control.tune("a", 7100000, "CW", 25000)
        with self.assertRaises(ValueError):
            self.control.tune("a", 7100000, "CW", 10)

    def test_only_heartbeat_renews_lease(self):
        self.control.acquire("a")
        self.now = 20
        self.control.acquire("a")
        self.control.tune("a", 7200000, "USB", 2400)
        self.assertEqual(self.control.snapshot("a")["lease_remaining"], 10)
        self.now = 30
        self.assertFalse(self.control.snapshot("a")["owned"])
        self.control.acquire("b")
        self.assertTrue(self.control.snapshot("b")["owned"])

    def test_takeover_revokes_previous_owner_and_heartbeat(self):
        self.control.acquire("a")
        self.now = 10
        self.control.acquire("b", force=True)
        self.assertTrue(self.control.snapshot("b")["owned"])
        self.assertFalse(self.control.snapshot("a")["owned"])
        with self.assertRaises(ValueError):
            self.control.heartbeat("a")
        with self.assertRaises(ValueError):
            self.control.tune("a", 7100000, "USB", 2400)
        self.control.release("a")
        self.assertTrue(self.control.snapshot("b")["owned"])
        self.now = 40
        self.assertFalse(self.control.snapshot()["independent"])

    def test_other_identity_cannot_renew_and_polling_does_not_renew(self):
        self.control.acquire("a")
        self.now = 20
        with self.assertRaises(ValueError):
            self.control.heartbeat("b")
        self.control.snapshot("a")
        self.control.snapshot("b")
        self.now = 30
        self.control.expire()
        self.assertEqual(self.control.snapshot()["lease_remaining"], 0)
        self.assertFalse(self.control.snapshot()["independent"])

    def test_tx_recovery_silence_window(self):
        self.control.update_rig(tx=True)
        self.assertTrue(self.control.snapshot()["muted"])
        self.now = 1
        self.control.update_rig(tx=False)
        self.assertTrue(self.control.snapshot()["muted"])
        self.now = 1.31
        self.assertFalse(self.control.snapshot()["muted"])

    def test_sideband_bounds_and_shift(self):
        self.assertEqual(passband(7100000, "USB", 2400), [7100200, 7102600])
        self.assertEqual(passband(7100000, "LSB", 2400, 100), [7097500, 7099900])
        self.assertEqual(passband(7100000, "CW", 500), [7099750, 7100250])


if __name__ == "__main__":
    unittest.main()
