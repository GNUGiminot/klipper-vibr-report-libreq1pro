"""Offline report for ShakeTune speed sweeps. No printer connection required."""
import argparse
from collections import defaultdict
import io
import json
import re
import time
from pathlib import Path

import numpy as np
from vibr_report import F_LO, F_HI, psd, find_peaks, speed_step, read_slicer, slicer_inputs, render_html, latest_gcode, default_dirs

NAME = re.compile(r'^vib_an(\d+)_(\d+)sp(\d+)_(\d+)(?:_|$)')

def verify_stdata_frames(filename):
    # stream_reader may accept a truncated frame; require actual end-of-frame.
    # Old recordings can contain a trailing empty frame, so support concatenation.
    from zstandard import ZstdDecompressor
    decoder = ZstdDecompressor().decompressobj()
    seen = False
    with open(filename, 'rb') as stream:
        while True:
            block = stream.read(65536)
            if not block:
                break
            seen = True
            while block:
                if decoder.eof:
                    decoder = ZstdDecompressor().decompressobj()
                decoder.decompress(block)
                block = decoder.unused_data
    if not seen or not decoder.eof:
        raise ValueError('Incomplete STDATA compressed frame; raw file preserved')

def records(paths):
    from zstandard import ZstdDecompressor
    for path in paths:
        verify_stdata_frames(path)
        with path.open('rb') as raw, ZstdDecompressor().stream_reader(raw) as stream:
            for line in io.TextIOWrapper(stream, encoding='utf-8'):
                if not line.strip():
                    continue
                measurement = json.loads(line)
                name = measurement['name']
                match = NAME.match(name)
                if not match:
                    raise ValueError(f'{path.name}: {name} is not a ShakeTune speed-sweep measurement')
                a, da, v, dv = match.groups()
                angle, speed = float(f'{a}.{da}'), float(f'{v}.{dv}')
                if not np.isfinite([angle, speed]).all() or speed <= 0:
                    raise ValueError(f'Invalid angle or speed: {name}')
                data = np.asarray(measurement['samples'], dtype=float)
                if data.ndim != 2 or data.shape[1] != 4 or len(data) < 256 or not np.isfinite(data).all():
                    raise ValueError(f'Invalid sample data: {name}')
                intervals = np.diff(data[:, 0])
                if np.any(intervals <= 0):
                    raise ValueError(f'Nonmonotonic samples: {name}')
                rate = 1.0 / np.median(intervals)
                nfft = min(2 ** int(np.log2(len(data))), 2 ** max(4, int(round(np.log2(rate / 2)))))
                spectra = [psd(data[:, axis], rate, nfft) for axis in (1, 2, 3)]
                bins = spectra[0][0]
                mask = (bins >= F_LO) & (bins <= F_HI)
                if not mask.any():
                    raise ValueError(f'No samples in the analysis frequency band: {name}')
                power = sum(spectrum for _, spectrum in spectra)[mask]
                energies = [float(spectrum[mask].sum() * (bins[1] - bins[0])) for _, spectrum in spectra]
                yield angle, speed, energies, float(bins[mask][power.argmax()])

def build_report(paths, gcode=None, accel=None):
    groups = defaultdict(list)
    for angle, speed, energies, peak in records(paths):
        groups[angle, speed].append((energies, peak))
    if not groups:
        raise ValueError('No speed-sweep measurements found')

    series = []
    for angle in sorted({angle for angle, _ in groups}):
        rows = []
        for (measured_angle, speed), values in sorted(groups.items()):
            # Each physical direction is normalized separately. Never merge 45° with 135°.
            if measured_angle != angle:
                continue
            energies = [sum(axes) for axes, _peak in values]
            median = float(np.median(energies))
            axes, peak = min(values, key=lambda item: abs(sum(item[0]) - median))
            rows.append(dict(speed=speed, energy=median, ex=axes[0], ey=axes[1], ez=axes[2],
                             dom=peak, passes=[], repeats=len(values)))
        maximum = max(max(row['energy'] for row in rows), 1e-30)
        for row in rows:
            row['level'] = 100.0 * row['energy'] / maximum
            row['passes'] = [row['level']]
        series.append(dict(label=f'{angle:g}°', rows=rows, peaks=find_peaks(rows),
                           step=speed_step(rows), files=sum(row['repeats'] for row in rows)))
    return render_html(dict(
        **{key: series[0][key] for key in ('rows', 'peaks', 'step', 'files')},
        series=series, labels=['медиана'], npass=1, compare=False, allow_up=False,
        sources=[path.name for path in paths], slicer=slicer_inputs(read_slicer(str(gcode)) if gcode else {}, None),
        gcode=gcode.name if gcode else None, accel=accel, quiet=35, peak=60,
        date=time.strftime('%Y-%m-%d %H:%M'),
    ))

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('files', nargs='+', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--gcode', type=Path, help='Orca G-code for current profile data')
    parser.add_argument('--accel', type=int, help='Known measurement acceleration in mm/s²')
    args = parser.parse_args()
    if args.gcode is None:
        folder, _ = default_dirs(str(Path.home()))
        selected = latest_gcode(folder)
        args.gcode = Path(selected) if selected else None
    elif args.gcode.is_dir():
        selected = latest_gcode(str(args.gcode))
        args.gcode = Path(selected) if selected else None
    try:
        report = build_report(args.files, args.gcode, args.accel)
        with args.output.open('x', encoding='utf-8') as output:
            output.write(report)
    except (OSError, ValueError, KeyError) as err:
        parser.exit(1, f'{err}\n')

if __name__ == '__main__':
    main()
