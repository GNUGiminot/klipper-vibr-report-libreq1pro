import json
import math
from pathlib import Path
import tempfile
import unittest

import zstandard
from stdata_report import build_report

class SpeedReportTests(unittest.TestCase):
    def test_fractional_speeds_and_angles_survive(self):
        with tempfile.TemporaryDirectory() as td:
            paths = [Path(td) / name for name in ('a.stdata', 'b.stdata')]
            samples = [[i/1000, math.sin(.4*i), 0, 0] for i in range(1024)]
            for path, angles in zip(paths, [[45, 45], [135]]):
                data = [dict(name=f'vib_an{angle}_00sp20_50_t', samples=samples) for angle in angles]
                path.write_bytes(zstandard.ZstdCompressor().compress(''.join(json.dumps(row)+'\n' for row in data).encode()))
            report = build_report(paths)
            self.assertIn('<h2>45°</h2>', report)
            self.assertIn('<h2>135°</h2>', report)
            self.assertEqual(report.count('<td>20.5</td>'), 2)
            self.assertIn('<td>2</td></tr>', report)
            paths[1].write_bytes(paths[1].read_bytes()[:-2])
            with self.assertRaises(ValueError):
                build_report(paths)
