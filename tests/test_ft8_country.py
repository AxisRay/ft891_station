"""Offline country presentation tests: temporary SQLite only, no controller/devices."""
import tempfile
import unittest
from pathlib import Path

from backend.ft8 import FT8Service
from backend.ft8_country import callsign_from_message, country_for_callsign


class FT8CountryTests(unittest.TestCase):
    def test_cq_modifiers_and_standard_message_direction(self):
        cases = [
            ('CQ DX BA1AA OM89', 'RX', 'BA1AA', '中国'),
            ('CQ JA1ABC PM95', 'RX', 'JA1ABC', '日本'),
            ('BA1AA JA1ABC +03', 'RX', 'JA1ABC', '日本'),
            ('JA1ABC BA1AA R+12', 'TX', 'JA1ABC', '日本'),
            ('CQ BA1AA OM89', 'TX', 'BA1AA', '中国'),
            ('CQ BV2ABC PL05', 'RX', 'BV2ABC', '台湾'),
            ('CQ QQ0XYZ AA00', 'RX', 'QQ0XYZ', ''),
            ('HELLO WORLD', 'RX', '', ''),
            ('CQ DX', 'RX', '', ''),
        ]
        for message, direction, callsign, country in cases:
            with self.subTest(message=message):
                actual = callsign_from_message(message, direction)
                self.assertEqual(actual, callsign)
                self.assertEqual(country_for_callsign(actual), country)

    def test_state_enriches_both_directions_without_mutating_history(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            service = FT8Service(root / 'log.sqlite', root / 'profile.json')
            service.messages = [
                {'message': 'BA1AA JA1ABC +03', 'direction': 'RX', 'snr': 12},
                {'message': 'JA1ABC BA1AA R+12', 'direction': 'TX'},
            ]
            rows = service.state()['messages']
            self.assertEqual([row['country'] for row in rows], ['日本', '日本'])
            self.assertEqual([row['country_callsign'] for row in rows], ['JA1ABC', 'JA1ABC'])
            self.assertNotIn('country', service.messages[0])
            self.assertEqual(rows[0]['snr'], 12)


if __name__ == '__main__':
    unittest.main()
