"""Offline unit tests for the pluggable SDR backend architecture."""
import unittest

from backend.core import Controller
from backend.sdr import (
    AirspyHFDevice,
    DemoSdrDevice,
    RtlSdrDevice,
    SdrDevice,
    SoapySdrDevice,
    create_sdr_device,
    format_frequency_ranges,
    frequency_in_ranges,
    get_driver_class,
    list_drivers,
    normalize_driver_name,
    parse_device_args,
    register_driver,
)


class SdrRegistryAndValidationTests(unittest.TestCase):
    def test_builtin_drivers_and_aliases_resolve(self):
        self.assertEqual(normalize_driver_name(''), 'airspyhf')
        self.assertEqual(normalize_driver_name('airspy'), 'airspyhf')
        self.assertEqual(normalize_driver_name('AirspyHF+'), 'airspyhf')
        self.assertEqual(normalize_driver_name('rtl-sdr'), 'rtlsdr')
        self.assertEqual(normalize_driver_name('soapy'), 'soapysdr')
        self.assertEqual(normalize_driver_name('sim'), 'demo')
        self.assertIs(get_driver_class('airspyhf'), AirspyHFDevice)
        self.assertIs(get_driver_class('rtlsdr'), RtlSdrDevice)
        self.assertIs(get_driver_class('soapysdr'), SoapySdrDevice)
        self.assertIs(get_driver_class('demo'), DemoSdrDevice)
        with self.assertRaises(ValueError):
            normalize_driver_name('nonexistent-sdr')

    def test_list_drivers_exposes_metadata_and_schemas(self):
        drivers = {entry['driver']: entry for entry in list_drivers()}
        self.assertTrue({'airspyhf', 'rtlsdr', 'soapysdr', 'demo'}.issubset(drivers))
        self.assertEqual(drivers['airspyhf']['default_sample_rate'], 768_000)
        self.assertEqual(drivers['rtlsdr']['default_sample_rate'], 1_024_000)
        airspy_keys = [field['key'] for field in drivers['airspyhf']['settings_schema']]
        self.assertEqual(airspy_keys, ['hf_agc', 'agc_threshold', 'hf_att', 'hf_lna', 'calibration_ppb'])
        rtl_keys = [field['key'] for field in drivers['rtlsdr']['settings_schema']]
        self.assertIn('direct_sampling', rtl_keys)
        self.assertIn('bias_tee', rtl_keys)

    def test_parse_device_args(self):
        self.assertEqual(parse_device_args(''), {})
        self.assertEqual(parse_device_args('0'), {'device': '0'})
        self.assertEqual(
            parse_device_args('driver=sdrplay, serial=1234ABCD , channel=1'),
            {'driver': 'sdrplay', 'serial': '1234ABCD', 'channel': '1'},
        )

    def test_frequency_range_helpers(self):
        self.assertTrue(frequency_in_ranges(7_100_000, AirspyHFDevice.frequency_ranges))
        self.assertFalse(frequency_in_ranges(50_313_000, AirspyHFDevice.frequency_ranges))
        self.assertTrue(frequency_in_ranges(50_313_000, RtlSdrDevice.frequency_ranges))
        self.assertEqual(
            format_frequency_ranges(AirspyHFDevice.frequency_ranges),
            '9 kHz–31 MHz / 60 MHz–260 MHz',
        )

    def test_airspyhf_settings_validation(self):
        defaults = AirspyHFDevice.default_settings()
        self.assertEqual(defaults['sample_rate'], 768_000)
        self.assertIsNone(defaults['calibration_ppb'])
        valid = AirspyHFDevice.validate_settings({
            'sample_rate': 192_000,
            'hf_agc': False,
            'agc_threshold': 1,
            'hf_att': 4,
            'hf_lna': True,
            'calibration_ppb': -120,
        })
        self.assertEqual(valid['hf_att'], 4)
        self.assertEqual(valid['calibration_ppb'], -120)
        with self.assertRaises(ValueError):
            AirspyHFDevice.validate_settings({'sample_rate': 2_000_000})
        with self.assertRaises(ValueError):
            AirspyHFDevice.validate_settings({'sample_rate': 768_000, 'hf_att': 99})
        with self.assertRaises(ValueError):
            AirspyHFDevice.validate_settings({'sample_rate': 768_000, 'unknown_field': 1})

    def test_rtlsdr_and_soapysdr_settings_validation(self):
        rtl = RtlSdrDevice.validate_settings({
            'sample_rate': 1_024_000,
            'agc': False,
            'gain_db': 28.5,
            'direct_sampling': 2,
            'offset_tuning': False,
            'bias_tee': False,
            'ppm': -3,
        })
        self.assertEqual(rtl['direct_sampling'], 2)
        self.assertEqual(rtl['gain_db'], 28.5)
        with self.assertRaises(ValueError):
            RtlSdrDevice.validate_settings({'sample_rate': 1_024_000, 'direct_sampling': 9})
        with self.assertRaises(ValueError):
            RtlSdrDevice.validate_settings({'sample_rate': 1_024_000, 'gain_db': 120.0})

        soapy = SoapySdrDevice.validate_settings({
            'sample_rate': 2_000_000,
            'agc': True,
            'gain_db': 30.0,
            'ppm': 1.5,
        })
        self.assertEqual(soapy['ppm'], 1.5)

    def test_controller_adapts_frequency_bounds_to_active_sdr(self):
        controller = Controller()
        controller.acquire('client1')
        # Default Airspy HF+ excludes 6m (50 MHz).
        with self.assertRaises(ValueError):
            controller.tune('client1', 50_313_000, 'USB', 2400)
        # Switching active SDR ranges to RTL-SDR unlocks 6m tuning.
        controller.set_sdr_ranges(RtlSdrDevice.frequency_ranges)
        controller.tune('client1', 50_313_000, 'USB', 2400)
        self.assertEqual(controller.snapshot('client1')['receiver']['frequency'], 50_313_000)

    def test_custom_driver_registration_without_hardware(self):
        class DummySdr(SdrDevice):
            driver_id = 'test_dummy'
            display_name = 'Dummy SDR'
            short_name = 'DUMMY'
            frequency_ranges = ((100_000, 100_000_000),)
            default_sample_rate = 250_000

            def open(self):
                pass

            def configure(self, settings):
                self.applied_settings = self.validate_settings(settings)

            def start(self, frequency):
                pass

            def tune(self, frequency):
                pass

            def read(self):
                return None

            def close(self):
                pass

        register_driver(DummySdr)
        device = create_sdr_device('test_dummy', preferred_rate=250_000)
        self.assertIsInstance(device, DummySdr)
        self.assertEqual(device.capabilities_dict()['short_name'], 'DUMMY')


if __name__ == '__main__':
    unittest.main()
