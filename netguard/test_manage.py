import unittest
import shutil
import subprocess
import tempfile
from pathlib import Path
from manage import build_units, quote, UNITS, ROOT

class ManageTest(unittest.TestCase):
    def test_units(self):
        units = build_units(Path('/opt/trex/api path'), 'localhost', [0, 1], 8001, [Path('/home/user/profiles/lab.json')])
        self.assertEqual(set(units), set(UNITS))
        self.assertIn('collector.py', units[UNITS[0]])
        self.assertIn('dashboard.py', units[UNITS[1]])
        self.assertIn('"--link" "/home/user/profiles/lab.json"', units[UNITS[1]])
        self.assertIn('Restart=always', units[UNITS[0]])
        self.assertNotIn('sudo', ''.join(units.values()))
    def test_quote(self):
        self.assertEqual(quote('a%$b'), '"a%%$$b"')
        with self.assertRaises(ValueError):
            quote('bad\nline')
    def test_monitor_only(self):
        units = build_units(Path('/opt/api'), 'localhost', [0], 8001, [])
        self.assertNotIn('--link', units[UNITS[1]])

    @unittest.skipUnless(shutil.which("systemd-analyze"), "systemd validator unavailable")
    def test_systemd_unit_validation(self):
        units = build_units(Path('/opt/trex/api path'), 'localhost', [0, 1], 8001, [])
        with tempfile.TemporaryDirectory() as tmp:
            files = []
            for name, content in units.items():
                file = Path(tmp) / name
                file.write_text(content)
                files.append(str(file))
                self.assertIn("WorkingDirectory=" + str(ROOT), content)
            result = subprocess.run(["systemd-analyze", "verify", *files], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
