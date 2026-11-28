"""FT-891 effective sideband and split checks, entirely simulated CAT."""
import unittest
import test_remote_authority as authority


class SSBTransmitTests(unittest.TestCase):
    setup_receiver = authority.RemoteAuthorityTests.setup_receiver
    def test_raw_lsb_but_usb_bfo_is_corrected_and_confirmed(self):
        c,w,radio=self.setup_receiver()
        radio.ssb_bfo='EX11070'
        result=w.synchronize_target(radio,c.remote_target())
        self.assertEqual(radio.mode,'1')
        self.assertIn('EX11071',radio.commands)
        self.assertEqual(c.rig.mode,'LSB')
        w.confirm_target(radio,c.remote_target())

    def test_unaccepted_bfo_correction_never_transmits(self):
        c,w,radio=self.setup_receiver()
        radio.ssb_bfo='EX11070';radio.ignore_bfo=True
        future=w.request_ptt('remote',True)
        self.assertFalse(w.process_ptt(radio))
        self.assertIsInstance(future.exception(),ValueError)
        self.assertNotIn('TX1',radio.commands)

    def test_bfo_changed_after_sync_is_rejected(self):
        c,w,radio=self.setup_receiver()
        w.synchronize_target(radio,c.remote_target())
        radio.ssb_bfo='EX11070'
        with self.assertRaisesRegex(ValueError,'模式'):
            w.confirm_target(radio,c.remote_target())
        self.assertNotIn('TX1',radio.commands)

    def test_split_or_missing_split_readback_never_transmits(self):
        for split in ('ST1','ST2',None):
            c,w,radio=self.setup_receiver();radio.split=split
            future=w.request_ptt('remote',True)
            self.assertFalse(w.process_ptt(radio))
            self.assertIsInstance(future.exception(),ValueError)
            self.assertNotIn('TX1',radio.commands)
            self.assertNotIn('ST0',radio.commands)
