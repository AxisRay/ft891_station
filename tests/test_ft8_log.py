"""FT8 log metadata and old-schema migration with temporary SQLite only."""
import sqlite3
import tempfile
import unittest
from pathlib import Path
from backend.ft8 import FT8Service


class FT8LogTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.service = FT8Service(self.root / 'log.db', self.root / 'profile.json')
        self.service.profile.update(callsign='BA1AA', grid='OM89', equipment='Test radio')
        self.context = {'receiver': {'frequency': 14074000}, 'rig': {'tx': False}, 'target_power': 5}

    def complete(self, report):
        service = self.service
        service.observe_sent('JA1ABC BA1AA OM89', self.context)
        service.observe_received('BA1AA JA1ABC ' + report, 12, self.context)
        service.observe_sent('JA1ABC BA1AA R+12', self.context)
        service.observe_received('BA1AA JA1ABC RR73', 11, self.context)
        return service.log()[0]

    def test_peer_report_survives_terminal_and_grid_is_learned_from_cq(self):
        self.service.observe_received('CQ JA1ABC PM95', 8, self.context)
        row = self.complete('-07')
        self.assertEqual(row['peer_grid'], 'PM95')
        self.assertEqual(row['grid'], 'OM89')
        self.assertEqual(row['peer_snr'], -7)
        self.assertEqual(row['signal_snr'], 11)
        self.assertEqual(row['sent'], 'JA1ABC BA1AA R+12')
        self.assertEqual(row['received'], 'BA1AA JA1ABC RR73')

    def test_zero_and_acknowledged_report_are_not_confused_with_decoder_snr(self):
        row = self.complete('R+00')
        self.assertEqual(row['peer_snr'], 0)
        self.assertEqual(row['peer_grid'], '')

    def test_grid_from_other_band_and_invalid_report_remain_unknown(self):
        self.service.observe_received('CQ JA1ABC PM95', 8, {**self.context, 'receiver': {'frequency': 7074000}})
        row = self.complete('R+99')
        self.assertEqual(row['peer_grid'], '')
        self.assertIsNone(row['peer_snr'])

    def test_legacy_database_is_extended_without_changing_local_grid(self):
        path = self.root / 'legacy.db'
        with sqlite3.connect(path) as db:
            db.execute('CREATE TABLE qso(id INTEGER PRIMARY KEY, utc TEXT, callsign TEXT, grid TEXT, frequency INTEGER, sent TEXT, received TEXT)')
            db.execute("INSERT INTO qso VALUES(1,'2026-11-17','JA1ABC','OM89',14074000,'old tx','old rx')")
        service = FT8Service(path, self.root / 'legacy.json')
        row = service.log()[0]
        self.assertEqual(row['grid'], 'OM89')
        self.assertEqual(row['peer_grid'], '')
        self.assertIsNone(row['peer_snr'])
        self.assertEqual(row['sent'], 'old tx')
