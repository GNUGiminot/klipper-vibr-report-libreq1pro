"""Offline report for ShakeTune speed sweeps. No printer connection required."""
import argparse
from collections import defaultdict
import html
import io
import json
import re
from pathlib import Path

import numpy as np
from vibr_report import F_LO, F_HI, psd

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
                yield angle, speed, float(power.sum() * (bins[1] - bins[0])), float(bins[mask][power.argmax()])

def build_report(paths):
    groups = defaultdict(list)
    for angle, speed, energy, peak in records(paths):
        groups[angle, speed].append((energy, peak))
    if not groups:
        raise ValueError('No speed-sweep measurements found')
    sections = []
    for angle in sorted({angle for angle, _ in groups}):
        rows = []
        for (_, speed), values in sorted((key, vals) for key, vals in groups.items() if key[0] == angle):
            energy = np.median([value[0] for value in values])
            peaks = ', '.join(f'{peak:.1f}' for _, peak in values)
            rows.append(f'<tr><td>{speed:g}</td><td>{energy:.4g}</td><td>{peaks}</td><td>{len(values)}</td></tr>')
        sections.append(f'<h2>{angle:g}°</h2><table><thead><tr><th>мм/с</th><th>Энергия PSD</th><th>Пики, Гц</th><th>Замеры</th></tr></thead><tbody>{"".join(rows)}</tbody></table>')
    sources = ', '.join(html.escape(path.name) for path in paths)
    return ('<!doctype html><html lang="ru"><meta charset="utf-8"><title>ShakeTune — профиль скоростей</title>'
            '<style>body{font:16px system-ui;max-width:860px;margin:2rem auto;padding:0 1rem}td,th{padding:.4rem 1rem;border-bottom:1px solid #ccc;text-align:right}</style>'
            '<h1>Профиль скоростей ShakeTune</h1>'
            f'<p>{sources}</p><p>Абсолютная энергия в полосе {F_LO:g}–{F_HI:g} Гц. '
            'Для одинаковых скорости и угла указана медиана энергии, частоты пиков показаны для каждого замера.</p>'
            + ''.join(sections) + '</html>')

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('files', nargs='+', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    try:
        report = build_report(args.files)
        with args.output.open('x', encoding='utf-8') as output:
            output.write(report)
    except (OSError, ValueError, KeyError) as err:
        parser.exit(1, f'{err}\n')

if __name__ == '__main__':
    main()
