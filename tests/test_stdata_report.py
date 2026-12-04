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
            payload = json.loads(report.split('const D = ', 1)[1].split(';\n', 1)[0])
            self.assertEqual([s['label'] for s in payload['series']], ['45°', '135°'])
            self.assertEqual([s['rows'][0]['speed'] for s in payload['series']], [20.5, 20.5])
            self.assertEqual([s['rows'][0]['repeats'] for s in payload['series']], [2, 1])
            self.assertIn('Что поменять в OrcaSlicer', report)
            paths[1].write_bytes(paths[1].read_bytes()[:-2])
            with self.assertRaises(ValueError):
                build_report(paths)
