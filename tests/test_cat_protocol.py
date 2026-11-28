import unittest
from backend.cat_protocol import decode_information, decode_width, decode_mode, resolve_ssb_mode


class CATReplyTests(unittest.TestCase):
    def test_raw_if_mode_codes_including_recalled_memories(self):
        for frequency, code, expected in ((7035100, '1', 'LSB'), (14230000, '2', 'USB'),
                                          (7100000, '2', 'USB'), (14230000, '1', 'LSB')):
            reply = 'IF001' + f'{frequency:09d}' + '+0000' + '00' + code + '1' + '0' + '00' + '0'
            self.assertEqual(decode_mode(decode_information(reply)['mode_code']), expected)
        self.assertEqual(decode_mode('3'), 'CW')
        self.assertEqual(decode_mode('4'), 'FM')
        self.assertEqual(decode_mode('5'), 'AM')

    def test_if_frequency_clarifier_and_memory(self):
        reply = 'IF' + '001' + '014200000' + '+0120' + '1' + '0' + '2' + '0' + '0' + '00' + '0'
        state = decode_information(reply)
        self.assertEqual(state, dict(frequency=14200000, clarifier=120, mode_code='2', source='VFO'))
        memory = reply[:19] + '0' + reply[20:22] + '1' + reply[23:]
        self.assertEqual(decode_information(memory)['clarifier'], 0)
        self.assertEqual(decode_information(memory)['source'], 'MEM')

    def test_partial_and_bad_replies_are_rejected(self):
        for reply in (None, '', '?', 'IF001014200000;', 'FA014200000', 'IF' + '0'*25):
            self.assertIsNone(decode_information(reply))

    def test_width_table_boundaries(self):
        self.assertEqual(decode_width('USB', False, 9), 1800)
        self.assertEqual(decode_width('USB', False, 14), 2400)
        self.assertEqual(decode_width('USB', False, 21), 3200)
        self.assertEqual(decode_width('LSB', True, 7), 1500)
        self.assertEqual(decode_width('CW', False, 17), 3000)
        self.assertEqual(decode_width('CW', True, 1), 50)
        self.assertIsNone(decode_width('USB', False, 1))
        self.assertIsNone(decode_width('AM', False, 14))
        self.assertIsNone(decode_width('CW', True, -1))


class SSBResolutionTests(unittest.TestCase):
    def test_explicit_bfo_overrides_both_raw_ssb_codes(self):
        for code in ('1','2'):
            for frequency in (7100000,14200000):
                self.assertEqual(resolve_ssb_mode(code,'EX11070',frequency),'USB')
                self.assertEqual(resolve_ssb_mode(code,'EX11071',frequency),'LSB')
                self.assertEqual(resolve_ssb_mode(code,'EX11072',frequency),'LSB' if frequency<10000000 else 'USB')
    def test_no_ssb_inference_from_bad_bfo_readback(self):
        for reply in (None,'','EX11073','EX110700','?'):
            self.assertEqual(resolve_ssb_mode('1',reply,7100000),'UNKNOWN')
        self.assertEqual(resolve_ssb_mode('3',None,7100000),'CW')
