"""Host-only waveform and validation checks; no physical I/O."""
import importlib.util
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

APP = Path(__file__).resolve().parents[1] / 'application' / 'servo_bench.py'
spec = importlib.util.spec_from_file_location('bench', APP)
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


class BenchTests(unittest.TestCase):
    def test_i2c_failure_attempts_pwm_shutdown(self):
        class Channel:
            value = 0

            @property
            def duty_cycle(self):
                return self.value

            @duty_cycle.setter
            def duty_cycle(self, value):
                if value:
                    raise OSError('injected I2C fault')
                self.value = value

        bus = SimpleNamespace(deinit=lambda: None)
        channels = [Channel() for _ in range(16)]
        device = SimpleNamespace(channels=channels, frequency=333, deinit=lambda: None)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / 'i2c.csv').write_text('name,bus,dev,address,driver,sim,description\nservo_bench,3,/dev/i2c-3,0x40,pca9685,false,test\n')
            args = [str(APP), '--hardware-dir', tmp, '--specimens', 'S01', '--log', str(folder / 'run.csv'), '--execute']
            with patch.object(sys, 'argv', args), patch.dict(sys.modules, {
                'adafruit_extended_bus': SimpleNamespace(ExtendedI2C=lambda *_: bus),
                'adafruit_pca9685': SimpleNamespace(PCA9685=lambda *_, **kw: device),
            }), patch.object(bench.signal, 'signal'):
                with self.assertRaises(OSError):
                    bench.main()
            self.assertTrue(all(c.duty_cycle == 0 for c in channels))

    def test_waveforms_and_opposite_phase(self):
        for mode in ['sweep', 'sine']:
            for n in range(401):
                value = bench.pulse(mode, n / 1000, 1520, 100, .4)
                opposite = bench.pulse(mode, n / 1000, 1520, -100, .4)
                self.assertTrue(1420 <= value <= 1620)
                self.assertAlmostEqual(value + opposite, 3040)
            self.assertAlmostEqual(bench.pulse(mode, .1, 1520, 100, .4), 1620)
            self.assertAlmostEqual(bench.pulse(mode, .3, 1520, 100, .4), 1420)

    def test_plan_and_rejected_inputs_without_hardware_imports(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / 'i2c.csv').write_text('name,bus,dev,address,driver,sim,description\nservo_bench,3,/dev/i2c-3,0x40,pca9685,false,test\n')
            args = [sys.executable, str(APP), '--hardware-dir', tmp, '--specimens', 'S01', '--log', str(folder / 'run.csv')]
            self.assertEqual(subprocess.run(args, capture_output=True).returncode, 0)
            self.assertFalse((folder / 'run.csv').exists())
            for extra in [['--amplitude-us', '201'], ['--center-us', 'nan'], ['--channels', '0', '0'], ['--period', '.1']]:
                self.assertNotEqual(subprocess.run(args + extra, capture_output=True).returncode, 0)
            (folder / 'i2c.csv').write_text('name,bus,dev,address,driver,sim,description\nservo_bench,UNSET,UNSET,0x40,pca9685,false,test\n')
            self.assertNotEqual(subprocess.run(args, capture_output=True).returncode, 0)


if __name__ == '__main__':
    unittest.main()
