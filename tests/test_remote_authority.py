"""Remote authority and TX consistency using simulated CAT only."""
import unittest
from backend.core import Controller
from backend.hardware import CatWorker
from backend.cat_protocol import decode_information, encode_width


class SimulatedCAT:
    def __init__(self):
        self.frequency = 7100000
        self.mode = '1'
        self.ssb_bfo = 'EX11072'
        self.pc_keying = 'EX07120'
        self.split = 'ST0'
        self.ignore_bfo = False
        self.narrow = False
        self.index = 14
        self.power = 20
        self.shift = 'IS00+0000'
        self.commands = []
        self.hook = None

    def write(self, data):
        command = data.decode().strip(';')
        self.commands.append(command)
        if command.startswith('FA'): self.frequency = int(command[2:])
        elif command.startswith('MD0'): self.mode = command[3:]
        elif command.startswith('EX1107') and not self.ignore_bfo: self.ssb_bfo = command
        elif command.startswith('EX0712'): self.pc_keying = command
        elif command.startswith('NA0'): self.narrow = command[-1]=='1'
        elif command.startswith('SH01'): self.index = int(command[-2:])
        elif command.startswith('PC'): self.power = int(command[2:])
        elif command.startswith('IS0'): self.shift = command
        return len(data)

    def flush(self): pass

    def query(self, connection, command):
        if self.hook: self.hook(command)
        if command == 'IF':
            answer = 'IF001'+f'{self.frequency:09d}'+'+0000'+'00'+self.mode+'0'+'0'+'00'+'0'
            assert decode_information(answer), answer
            return answer
        return {'EX1107':self.ssb_bfo, 'EX0712':self.pc_keying, 'ST':self.split, 'TX':'TX0', 'PC':f'PC{self.power:03d}', 'SH0':f'SH01{self.index:02d}',
                'NA0':f'NA0{int(self.narrow)}', 'IS0':self.shift}.get(command, command+'1')


class RemoteAuthorityTests(unittest.TestCase):
    def setup_receiver(self):
        c = Controller()
        c.station_mode = 'transceive'
        c.update_rig(online=True, tx=False, frequency=7100000, mode='LSB', width=2400,
                     power_setting=20, estimated=False)
        c.acquire('remote')
        c.transmit_enabled = True
        w = CatWorker(c, '/never-open-device', 38400)
        radio = SimulatedCAT()
        w.query = radio.query
        w.tx_audio_ready = lambda identity: True
        return c, w, radio

    def test_target_is_immediate_and_immune_to_dial_and_disconnect(self):
        c, w, radio = self.setup_receiver()
        c.tune('remote', 14200000, 'USB', 1234)
        epoch = c.dsp_snapshot()['epoch']
        for values in (dict(frequency=7200000, mode='AM', width=6000), dict(online=False)):
            c.update_rig(**values)
            state = c.dsp_snapshot('remote')
            self.assertEqual(state['receiver']['frequency'], 14200000)
            self.assertEqual(state['receiver']['mode'], 'USB')
            self.assertEqual(state['receiver']['width'], 1234)
            self.assertEqual(state['epoch'], epoch)
        self.assertEqual(c.snapshot()['local_receiver']['frequency'], 7200000)
        self.assertEqual(radio.commands, [])
        c.update_rig(online=True)
        c.release('remote')
        self.assertEqual(c.dsp_snapshot()['receiver']['frequency'], 7200000)
        self.assertFalse(c.dsp_snapshot()['audio_active'])

    def test_periodic_sync_restores_radio_and_excludes_custom_width(self):
        c, w, radio = self.setup_receiver()
        c.tune('remote', 14200000, 'USB', 1234)
        w.follow_remote(radio)
        self.assertEqual((radio.frequency, radio.mode), (14200000, '2'))
        self.assertFalse(any(cmd.startswith(('SH','NA')) for cmd in radio.commands))
        self.assertTrue(c.snapshot()['sync']['confirmed'])
        radio.frequency = 7300000
        radio.power = 50
        w.follow_remote(radio)
        self.assertEqual((radio.frequency, radio.power), (14200000, 20))
        self.assertEqual(c.snapshot()['receiver']['width'], 1234)

    def test_ptt_syncs_and_confirms_before_tx(self):
        c, w, radio = self.setup_receiver()
        c.tune('remote', 14200000, 'USB', 2400)
        future = w.request_ptt('remote', True)
        w.process_ptt(radio)
        self.assertTrue(future.result()['transmitting'])
        self.assertEqual(radio.commands[-1], 'TX1')
        self.assertEqual((radio.frequency, radio.mode, radio.power), (14200000, '2', 20))

    def test_target_change_during_confirmation_prevents_tx(self):
        c, w, radio = self.setup_receiver()
        c.tune('remote', 14200000, 'USB', 2400)
        original_confirm = w.confirm_target
        def changed(connection, target):
            c.tune('remote', 14300000, 'USB', 2400)
            original_confirm(connection, target)
        w.confirm_target = changed
        future = w.request_ptt('remote', True)
        self.assertFalse(w.process_ptt(radio))
        self.assertIsInstance(future.exception(), ValueError)
        self.assertNotIn('TX1', radio.commands)
        self.assertEqual(c.dsp_snapshot()['receiver']['frequency'], 14300000)

    def test_bad_readback_and_out_of_radio_band_never_tx(self):
        for problem in ('readback', 'vhf'):
            with self.subTest(problem=problem):
                c, w, radio = self.setup_receiver()
                c.tune('remote', 100000000 if problem=='vhf' else 14200000, 'USB', 2400)
                if problem == 'readback':
                    radio.write = lambda data: (radio.commands.append(data.decode().strip(';')),len(data))[1]
                future = w.request_ptt('remote', True)
                self.assertFalse(w.process_ptt(radio))
                self.assertIsInstance(future.exception(), ValueError)
                self.assertNotIn('TX1', radio.commands)

if __name__ == '__main__': unittest.main()
