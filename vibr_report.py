# -*- coding: utf-8 -*-
"""klipper-vibr-report: отчёт «вибрации по скоростям» для Klipper (QIDI Q1 Pro и др.).

Собирает замеры макроса VIBR_TEST (/tmp/<датчик>-vibr_sp<скорость>.csv) — или
ShakeTune VIBRATIONS_CALIBRATION (*-sp<скорость>n1.csv, папка/архив через --input) —
в одну таблицу «скорость -> вибрации», берёт текущие скорости из последнего G-code
OrcaSlicer и пишет в папку vibr_report_results:
  vibr_report_<дата>.html          — график, таблица «что поменять в слайсере»;
  vibr_summary_<дата>.csv          — вибрации по каждой скорости;
  vibr_recommendations_<дата>.csv  — текущие скорости слайсера и что поставить;
  vibr_data_<дата>.tar.gz          — сами замеры (из /tmp они убираются), для пересборки отчёта.

Работает на Python 2.7 и 3.x, нужен только numpy (есть в ~/klippy-env).
Запуск: bash vibr_report.sh  (или python vibr_report.py --help)
"""
from __future__ import absolute_import, division, print_function, unicode_literals

import argparse
import codecs
import glob
import io
import json
import math
import os
import re
import sys
import tarfile
import time
import hashlib

import numpy as np

if sys.version_info[0] == 2:  # klippy-env на стоковом QIDI — Python 2.7, терминал может быть ASCII
    sys.stdout = codecs.getwriter("utf-8")(sys.stdout)


def say(msg):
    """Вывод в консоль — только ASCII: gcode_shell_command в Klipper на Python 2.7 декодирует вывод
    как ASCII, и русская буква роняет обработчик в Klipper."""
    print(msg.encode("ascii", "replace").decode("ascii"))
    sys.stdout.flush()

HOME = os.path.expanduser("~")
# VIBR_TEST: vibr_sp30_00_p1 (проход 1), старые vibr_sp30_00; ShakeTune: sp30_00n1
FNAME_RE = re.compile(r"sp(\d+)_(\d+)(?:n\d+|_p(\d+))?\.csv$")
OWN_GLOB = "/tmp/*-vibr_sp*.csv"
KEEP_RUNS = 6  # сколько последних прогонов хранить в папке результатов
SERIES_FILE = "vibr_series_start.txt"  # с какого теста начинается текущая серия (после CLEAN=1)
F_LO, F_HI = 5.0, 1000.0  # полоса, в которой суммируется энергия вибраций, Гц

# Параметры OrcaSlicer: ключ в G-code, название, ключ ширины линии (None — без предела расхода)
FEATURES = [
    ("outer_wall_speed", "Внешние стенки", "outer_wall_line_width"),
    ("inner_wall_speed", "Внутренние стенки", "inner_wall_line_width"),
    ("sparse_infill_speed", "Заполнение (разреженное)", "sparse_infill_line_width"),
    ("internal_solid_infill_speed", "Сплошное заполнение", "internal_solid_infill_line_width"),
    ("top_surface_speed", "Верхняя поверхность", "top_surface_line_width"),
    ("gap_infill_speed", "Заполнение щелей", "line_width"),
    ("support_speed", "Поддержки", "support_line_width"),
    ("bridge_speed", "Мосты", "line_width"),
    ("initial_layer_speed", "Первый слой", "initial_layer_line_width"),
    ("travel_speed", "Перемещения", None),
]


# ---------- замеры ----------

def find_csv(inputs):
    """Пути к CSV замеров. inputs — папки, файлы или архивы .tar/.tar.gz."""
    found = []
    for item in inputs:
        item = os.path.expanduser(item)
        if os.path.isdir(item):
            found += [(p, None) for p in glob.glob(os.path.join(item, "*-*sp*.csv"))]
        elif item.endswith((".tar", ".tar.gz", ".tgz")) and os.path.isfile(item):
            with tarfile.open(item) as tf:
                found += [(item, m.name) for m in tf.getmembers() if FNAME_RE.search(m.name)]
        elif os.path.isfile(item):
            found.append((item, None))
        else:
            found += [(p, None) for p in glob.glob(item)]
    return [f for f in found if FNAME_RE.search(f[1] or f[0])]


def load_accel(path, member):
    if member:
        with tarfile.open(path) as tf:
            fh = tf.extractfile(member)
            lines = fh.read().decode("utf-8", "ignore").splitlines()
    else:
        with io.open(path, encoding="utf-8", errors="ignore") as fh:
            lines = fh.read().splitlines()
    rows = []
    for ln in lines:
        if not ln or ln[0] == "#" or ln[0].isalpha():
            continue
        parts = ln.split(",")
        if len(parts) >= 4:
            try:
                rows.append([float(v) for v in parts[:4]])
            except ValueError:
                pass
    return np.array(rows)


def psd(x, fs, nfft):
    """Односторонняя спектральная плотность методом Уэлча (окно Ханна, перекрытие 50 %)."""
    x = x - x.mean()
    if len(x) < nfft:
        nfft = 2 ** int(math.log(max(len(x), 16), 2))
    win = np.hanning(nfft)
    step = nfft // 2
    acc = None
    n = 0
    for i in range(0, len(x) - nfft + 1, step):
        spec = np.abs(np.fft.rfft(x[i:i + nfft] * win)) ** 2
        acc = spec if acc is None else acc + spec
        n += 1
    p = acc / n / (fs * (win ** 2).sum())
    p[1:-1] *= 2
    return np.fft.rfftfreq(nfft, 1.0 / fs), p


def measure(files, group=""):
    """Энергия вибраций каждого файла замера -> список записей (это и кэшируется рядом с архивом)."""
    recs = []
    for path, member in files:
        m = FNAME_RE.search(member or path)
        speed = float("%s.%s" % (m.group(1), m.group(2)))
        d = load_accel(path, member)
        if len(d) < 256:
            continue
        if not np.isfinite(d).all() or not (np.diff(d[:, 0]) > 0).all():
            raise ValueError("Invalid/non-monotonic accelerometer samples: " + path)
        fs = 1.0 / np.median(np.diff(d[:, 0]))
        nfft = 2 ** int(round(math.log(fs * 0.5, 2)))  # как в Klipper: окно ~0,5 с
        total = None
        axes = []
        for k in (1, 2, 3):
            f, p = psd(d[:, k], fs, nfft)
            band = (f >= F_LO) & (f <= min(F_HI, fs / 2))
            df = f[1] - f[0]
            axes.append(float(p[band].sum() * df))
            total = p if total is None else total + p
        band = (f >= F_LO) & (f <= min(F_HI, fs / 2))
        dom = float(f[band][np.argmax(total[band])])
        recs.append({"group": group, "pass": int(m.group(3) or 1), "speed": speed,
                     "e": sum(axes), "axes": axes, "dom": dom})
    return recs


def analyse(recs):
    """Записи measure() -> (rows, labels). Каждая кривая (тест, проход) нормируется к своему максимуму;
    проходы усредняются внутри теста, тесты — между собой, чтобы «громкий» замер не перетягивал
    среднее. labels — подписи кривых в rows[i]["passes"] (проходы или тесты)."""
    by_pass = {}
    for r in recs:
        by_pass.setdefault((r["group"], r["pass"]), {})[r["speed"]] = (r["e"], r["axes"], r["dom"])
    if not by_pass:
        raise ValueError("No valid measurements")
    passes = sorted(by_pass)
    speeds = sorted(set.intersection(*[set(by_pass[k]) for k in passes]))  # скорости, замеренные во всех кривых
    if not speeds:
        raise ValueError("Runs have no speeds in common")
    pmax = dict((k, max(max(by_pass[k][v][0] for v in speeds), 1e-30)) for k in passes)
    groups = sorted(set(k[0] for k in passes))
    if len(groups) > 1:  # сравнение тестов: кривая = среднее проходов теста
        curves = [[k for k in passes if k[0] == g] for g in groups]
        labels = groups
    else:
        curves = [[k] for k in passes]
        labels = ["проход %d" % k[1] for k in passes]
    rows = []
    for v in speeds:
        recs = [by_pass[k][v] for k in passes]
        lv = [sum(100.0 * by_pass[k][v][0] / pmax[k] for k in c) / len(c) for c in curves]
        rows.append({"speed": v,
                     "energy": sum(x[0] for x in recs) / len(recs),
                     "ex": sum(x[1][0] for x in recs) / len(recs),
                     "ey": sum(x[1][1] for x in recs) / len(recs),
                     "ez": sum(x[1][2] for x in recs) / len(recs),
                     "dom": max(recs, key=lambda x: x[0])[2],
                     "passes": lv})
    lmax = max(sum(r["passes"]) / len(r["passes"]) for r in rows)
    for r in rows:
        r["level"] = 100.0 * (sum(r["passes"]) / len(r["passes"])) / max(lmax, 1e-30)
    return rows, labels


def stamp_of(path):
    m = re.search(r"(\d{8}_\d{6})", os.path.basename(path))
    return m.group(1) if m else ""


def series_archives(out_dir):
    """Архивы замеров текущей серии (начиная с последнего теста с CLEAN=1), от старых к новым."""
    arch = sorted(glob.glob(os.path.join(out_dir, "vibr_data_*.tar.gz")))
    try:
        with io.open(os.path.join(out_dir, SERIES_FILE), encoding="utf-8") as fh:
            start = fh.read().strip()
        arch = [x for x in arch if stamp_of(x) >= start]
    except (IOError, OSError):
        pass
    return arch


def wait_written(paths, timeout=30.0):
    """Klipper может ещё дописывать последний CSV: ждём, пока размеры файлов перестанут меняться."""
    end = time.time() + timeout
    last = None
    while time.time() < end:
        cur = [os.path.getsize(p) for p in paths if os.path.exists(p)]
        if cur == last:
            return
        last = cur
        time.sleep(1.0)


def wait_current_run(pattern, expected, timeout=30.):
    end = time.time() + timeout
    while True:
        paths = sorted(glob.glob(pattern))
        if not expected or len(paths) == expected:
            wait_written(paths)
            return paths
        if len(paths) > expected or time.time() >= end:
            raise ValueError("Incomplete measurement run: expected %d CSVs, found %d" % (expected, len(paths)))
        time.sleep(.25)


def cache_path(arch):
    return arch.replace("vibr_data_", "vibr_energy_").replace(".tar.gz", ".json")


def save_cache(arch, recs):
    """Посчитанная энергия рядом с архивом: сравнение тестов не пересчитывает старые замеры."""
    with io.open(cache_path(arch), "w", encoding="utf-8") as fh:
        fh.write(json.dumps([dict(r, group="") for r in recs]).decode("ascii") if sys.version_info[0] == 2
                 else json.dumps([dict(r, group="") for r in recs]))


def archive_recs(arch, group):
    """Записи энергии теста из кэша, а если кэша нет — посчитать по архиву и сохранить кэш."""
    try:
        with io.open(cache_path(arch), encoding="utf-8") as fh:
            recs = json.load(fh)
    except (IOError, OSError, ValueError):
        recs = measure(find_csv([arch]))
        save_cache(arch, recs)
    for r in recs:
        r["group"] = group
    return recs


def sha256_file(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def archive_own(paths, out_dir, stamp):
    """Замеры VIBR_TEST — в архив рядом с отчётом, из /tmp убрать (чтобы следующий тест не смешался со старым)."""
    arch = os.path.join(out_dir, "vibr_data_%s.tar.gz" % stamp)
    temp = arch + ".partial"
    digests = {os.path.basename(p): sha256_file(p) for p in paths}
    with tarfile.open(temp, "w:gz") as tf:
        for p in paths:
            if os.path.islink(p):
                raise ValueError("Refuse symlink sample: " + p)
            tf.add(p, arcname=os.path.basename(p))
    with open(temp, "r+b") as fh:
        os.fsync(fh.fileno())
    with tarfile.open(temp) as tf:
        for member in tf.getmembers():
            if hashlib.sha256(tf.extractfile(member).read()).hexdigest() != digests[member.name]:
                raise ValueError("Archive integrity verification failed")
    os.replace(temp, arch)
    for p in paths:
        # Do not remove a CSV which changed while it was archived.
        if sha256_file(p) == digests[os.path.basename(p)]:
            os.remove(p)
    return arch


def prune(out_dir, keep):
    """Оставить последние keep тестов (с архивом замеров) и отдельно последние keep отчётов без нового
    теста (сравнения, пересборки) — чтобы отчёты не вытесняли сами замеры."""
    files = [f for f in os.listdir(out_dir) if f.startswith("vibr_") and re.search(r"_(\d{8}_\d{6})\.", f)]
    stamps = sorted({re.search(r"_(\d{8}_\d{6})\.", f).group(1) for f in files})
    tests = [st for st in stamps if "vibr_data_%s.tar.gz" % st in files]
    reports = [st for st in stamps if st not in tests]
    for st in tests[:-keep] + reports[:-keep]:
        for f in files:
            if st in f:
                os.remove(os.path.join(out_dir, f))


def default_dirs(home):
    """Папки G-code и отчёта: стоковый QIDI (~/gcode_files, ~/klipper_config) или обычный Klipper (~/printer_data)."""
    gcode = next((p for p in (os.path.join(home, "printer_data", "gcodes"), os.path.join(home, "gcode_files"))
                  if os.path.isdir(p)), None)
    cfg = next((p for p in (os.path.join(home, "printer_data", "config"), os.path.join(home, "klipper_config"))
                if os.path.isdir(p)), None)
    out = os.path.join(cfg if cfg else home, "vibr_report_results")
    return gcode, out


# ---------- слайсер ----------

def latest_gcode(path):
    path = os.path.expanduser(path)
    if os.path.isfile(path):
        return path
    files = glob.glob(os.path.join(path, "*.gcode")) + glob.glob(os.path.join(path, "*", "*.gcode"))
    return max(files, key=os.path.getmtime) if files else None


def read_slicer(gcode):
    """Настройки OrcaSlicer/QIDI Studio из блока «; ключ = значение» в конце G-code."""
    cfg = {}
    with io.open(gcode, "rb") as fh:
        fh.seek(0, 2)
        size = fh.tell()
        fh.seek(max(0, size - 400000))
        tail = fh.read().decode("utf-8", "ignore")
    for ln in tail.splitlines():
        m = re.match(r";\s*([a-z_0-9]+)\s*=\s*(.*)$", ln.strip())
        if m:
            cfg[m.group(1)] = m.group(2).strip()
    return cfg


def num(cfg, key, base=None):
    """Первое число параметра; «120%» считается от base."""
    val = cfg.get(key)
    if val is None:
        return None
    val = val.split(",")[0].strip()
    try:
        if val.endswith("%"):
            return float(val[:-1]) / 100.0 * base if base else None
        return float(val)
    except ValueError:
        return None


def slicer_inputs(cfg, maxvol_override):
    nozzle = num(cfg, "nozzle_diameter") or 0.4
    lw_def = num(cfg, "line_width", nozzle) or nozzle * 1.05
    layer = num(cfg, "layer_height") or 0.2
    layer0 = num(cfg, "initial_layer_print_height") or layer
    maxvol = maxvol_override or num(cfg, "filament_max_volumetric_speed")
    feats = []
    for key, name, lw_key in FEATURES:
        speed = num(cfg, key)
        if key == "gap_infill_speed" and speed is None:
            continue
        lw = None
        if lw_key:
            lw = num(cfg, lw_key, nozzle) or lw_def
        feats.append({"key": key, "name": name, "speed": speed, "lw": lw,
                      "layer": layer0 if key == "initial_layer_speed" else layer})
    filament = (cfg.get("filament_type") or "").split(";")[0].split(",")[0].strip() or None
    return {"maxvol": maxvol, "filament": filament, "nozzle": nozzle, "layer": layer, "features": feats}


# ---------- рекомендации (та же логика в HTML) ----------

def flow_cap(maxvol, lw, layer):
    if not maxvol or not lw or not layer:
        return None
    area = layer * (lw - layer * (1 - math.pi / 4))  # сечение валика, как в OrcaSlicer
    return maxvol / area


def level_at(rows, v):
    s = [r["speed"] for r in rows]
    if v < s[0] or v > s[-1]:
        return None
    return float(np.interp(v, s, [r["level"] for r in rows]))


PEAK_PROM = 5.0  # местный пик: выше обеих соседних низин хотя бы на 5 процентных пунктов
PEAK_FLOOR = 10.0  # и не ниже 10 % от максимума


def find_peaks(rows):
    """Местные пики кривой (как отдельные пики у ShakeTune): бугор, даже если он ниже главного резонанса."""
    lv = [r["level"] for r in rows]
    peaks = []
    for i in range(1, len(lv) - 1):
        if not (lv[i] >= lv[i - 1] and lv[i] > lv[i + 1]) or lv[i] < PEAK_FLOOR:
            continue
        lmin = rmin = lv[i]
        for j in range(i - 1, -1, -1):  # влево до первой точки выше пика
            if lv[j] > lv[i]:
                break
            lmin = min(lmin, lv[j])
        for j in range(i + 1, len(lv)):
            if lv[j] > lv[i]:
                break
            rmin = min(rmin, lv[j])
        if lv[i] - max(lmin, rmin) >= PEAK_PROM:
            peaks.append(rows[i]["speed"])
    return peaks


def speed_step(rows):
    return float(np.median(np.diff([r["speed"] for r in rows]))) if len(rows) > 1 else 1.0


def verdict(level, v, peaks, step, quiet, peak):
    """Оценка скорости: рядом с местным пиком (±1 шаг теста) — не тихо, даже при низком уровне."""
    d = min([abs(v - p) for p in peaks] or [1e9])
    if d <= step / 2 or level >= peak:
        return "резонанс"
    if d <= step * 1.01 or level > quiet:
        return "повышенные"
    return "тихо"


def zones(rows, quiet, peak=60.0):
    peaks, step = find_peaks(rows), speed_step(rows)
    out, start = [], None
    for i, r in enumerate(rows):
        if verdict(r["level"], r["speed"], peaks, step, quiet, peak) == "тихо":
            start = r["speed"] if start is None else start
            end = r["speed"]
        elif start is not None:
            out.append((start, end))
            start = None
    if start is not None:
        out.append((start, end))
    return out


def recommend(rows, feat, maxvol, quiet, peak, allow_up=False):
    v = feat["speed"]
    cap = flow_cap(maxvol, feat["lw"], feat["layer"]) if feat["lw"] else None
    res = {"cap": cap, "eff": None, "level": None, "verdict": "", "rec": None, "note": ""}
    if v is None:
        res["verdict"] = "нет в G-code"
        return res
    eff = min(v, cap) if cap else v
    res["eff"] = eff
    lv = level_at(rows, eff)
    res["level"] = lv
    if cap and v > cap:
        res["note"] = "слайсер всё равно снизит до %.0f мм/с из-за предела расхода. " % cap
    if lv is None:
        lo, hi = rows[0]["speed"], rows[-1]["speed"]
        res["verdict"] = "вне теста"
        if feat["key"] == "travel_speed":
            res["note"] = "на перемещениях пластик не выдавливается, на качество это почти не влияет."
            return res
        res["note"] += ("тест был %.0f–%.0f мм/с. " % (lo, hi)) + (
            "Для этой скорости повторите тест с MAX_SPEED=%d." % (int(eff / 10 + 1) * 10) if eff > hi else
            "Медленные скорости вибраций почти не дают.")
        return res
    peaks, step = find_peaks(rows), speed_step(rows)
    res["verdict"] = verdict(lv, eff, peaks, step, quiet, peak)
    if res["verdict"] == "тихо":
        return res
    near = [p for p in peaks if abs(eff - p) <= step * 1.01]
    if near:
        res["note"] += "рядом пик вибраций %.0f мм/с. " % near[0]
    ok = [verdict(r["level"], r["speed"], peaks, step, quiet, peak) == "тихо" and (cap is None or r["speed"] <= cap)
          for r in rows]
    # с запасом: соседние скорости тоже тихие, чтобы не встать на край резонанса
    safe = [i for i in range(len(rows)) if ok[i] and all(ok[j] for j in (i - 1, i + 1) if 0 <= j < len(rows))]
    cand = [rows[i]["speed"] for i in (safe or [i for i in range(len(rows)) if ok[i]])]
    if not cand:
        res["note"] += "тихих скоростей ниже предела расхода нет: оставьте или снизьте скорость."
        return res
    down = [c for c in cand if c <= eff]
    if not allow_up:  # по умолчанию только снижаем: скорость из профиля могли занизить ради качества
        if not down:
            res["note"] += ("ниже тихих скоростей нет; ближайшая тихая выше — %.0f мм/с "
                            "(разрешите повышение, если это допустимо)." % min(cand))
            return res
        cand = down
    best = min(cand, key=lambda s: (abs(s - eff), -s))
    res["rec"] = best
    for a, b in zones(rows, quiet, peak):
        if a <= best <= b:
            res["note"] += ("тихая зона %.0f–%.0f мм/с." % (a, b)) if a != b else ("тихая точка %.0f мм/с." % a)
    return res


# ---------- вывод ----------

def fmt(x, nd=1):
    return "" if x is None else ("%.*f" % (nd, x)).replace(".", ",")


def write_csv(path, header, rows):
    with io.open(path, "w", encoding="utf-8-sig", newline="") as fh:
        fh.write(";".join(header) + "\r\n")
        for r in rows:
            fh.write(";".join(r) + "\r\n")


def render_html(data):
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vibr_report_template.html")
    with io.open(path, encoding="utf-8") as template:
        return template.read().replace("/*__DATA__*/null", json.dumps(data, allow_nan=False).replace("</", "<\\/"))


def main():
    ap = argparse.ArgumentParser(description="Отчёт «вибрации по скоростям» (VIBR_TEST / ShakeTune)")
    ap.add_argument("--input", nargs="*",
                    help="папка, CSV или архив с замерами (по умолчанию замеры VIBR_TEST в /tmp, "
                         "а если их нет — последний архив vibr_data_*.tar.gz в папке результатов)")
    ap.add_argument("--gcode", help="G-code или папка; берётся самый свежий "
                                    "(по умолчанию ~/gcode_files или ~/printer_data/gcodes)")
    ap.add_argument("--out", help="куда сохранить отчёт (по умолчанию vibr_report_results "
                                  "в ~/klipper_config или ~/printer_data/config)")
    ap.add_argument("--maxvol", type=float, help="макс. объёмный расход, мм³/с (иначе из G-code)")
    ap.add_argument("--accel", type=int, default=5000, help="ACCEL теста (для подписи), по умолчанию 5000")
    ap.add_argument("--quiet", type=float, default=35.0, help="порог «тихо», %% от максимума (35)")
    ap.add_argument("--peak", type=float, default=60.0, help="порог «резонанс», %% от максимума (60)")
    ap.add_argument("--allow-up", action="store_true",
                    help="разрешить советовать скорость выше текущей (по умолчанию только снижение)")
    ap.add_argument("--compare", type=int, metavar="N",
                    help="без нового теста: отчёт по последним N тестам текущей серии (среднее)")
    ap.add_argument("--clean", action="store_true",
                    help="этот тест начинает новую серию: прежние тесты в сравнение не попадают")
    ap.add_argument("--run-id", help="Only CSVs of this exact LibreQ1Pro measurement run")
    ap.add_argument("--expected-count", type=int, default=0, help="Required CSV count of the current run")
    a = ap.parse_args()
    if a.run_id and not re.match(r"^[0-9_]+$", a.run_id):
        ap.error("invalid run ID")
    if not 0 <= a.quiet < a.peak <= 100:
        ap.error("require 0 <= quiet < peak <= 100")
    u = lambda s: s.decode("utf-8") if isinstance(s, bytes) else s  # Python 2: пути с русскими буквами
    a.input, a.gcode, a.out = [u(s) for s in (a.input or [])], u(a.gcode), u(a.out)
    gcode_dir, out_dir = default_dirs(HOME)
    a.gcode = a.gcode or gcode_dir
    a.out = a.out or out_dir

    own, recs = [], []
    if a.compare:  # несколько тестов серии; энергия — из кэша рядом с архивами
        arch = series_archives(a.out)[-max(a.compare, 1):]
        for x in arch:
            recs += archive_recs(x, stamp_of(x))
        say("vibr_report: comparing %d test(s): %s" % (len(arch), ", ".join(os.path.basename(x) for x in arch)))
        if len(arch) < 2:
            say("vibr_report: only %d test in the current series - run VIBR_TEST again later to compare" % len(arch))
    elif a.input:
        recs = measure(find_csv(a.input))
    else:
        own = wait_current_run("/tmp/*-vibr_%s_sp*.csv" % a.run_id if a.run_id else OWN_GLOB, a.expected_count)
        if len(own) >= 3:
            recs = measure([(p, None) for p in own])
        elif a.run_id:
            say("vibr_report: incomplete current run; old archives are not a replacement")
        else:
            own = []
            arch = sorted(glob.glob(os.path.join(a.out, "vibr_data_*.tar.gz")))
            if arch:
                say("vibr_report: no fresh measurements in /tmp, using the last archive " + os.path.basename(arch[-1]))
                recs = archive_recs(arch[-1], "")
    if len(recs) < 3:
        say("vibr_report: found %d measurements. Run VIBR_TEST first "
            "(or pass --input with a folder/archive of measurements)." % len(recs))
        sys.exit(1)
    rows, labels = analyse(recs)
    is_cmp = bool(a.compare) and len(set(r["group"] for r in recs)) > 1  # в выборке несколько тестов
    if is_cmp:  # 20261114_143958 -> «тест 14.11 14:39»
        labels = ["тест %s.%s %s:%s" % (st[6:8], st[4:6], st[9:11], st[11:13]) for st in labels]

    gcode = latest_gcode(a.gcode) if a.gcode else None
    cfg = read_slicer(gcode) if gcode else {}
    sl = slicer_inputs(cfg, a.maxvol)
    for f in sl["features"]:
        f.update(recommend(rows, f, sl["maxvol"], a.quiet, a.peak, a.allow_up))

    peaks, step = find_peaks(rows), speed_step(rows)
    npass = len(labels)
    if not os.path.isdir(a.out):
        os.makedirs(a.out)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    write_csv(os.path.join(a.out, "vibr_summary_%s.csv" % stamp),
              ["Скорость, мм/с", "Уровень, % от макс.", "Оценка", "Местный пик"]
              + ["%s, %%" % (l[:1].upper() + l[1:]) for l in labels]
              + ["Энергия (сумма)", "X", "Y", "Z", "Главная частота, Гц"],
              [[fmt(r["speed"], 0), fmt(r["level"]), verdict(r["level"], r["speed"], peaks, step, a.quiet, a.peak),
                "да" if r["speed"] in peaks else ""]
               + [fmt(x) for x in r["passes"]]
               + [("%.4g" % r[k]).replace(".", ",") for k in ("energy", "ex", "ey", "ez")] + [fmt(r["dom"], 0)]
               for r in rows])
    write_csv(os.path.join(a.out, "vibr_recommendations_%s.csv" % stamp),
              ["Что", "Параметр OrcaSlicer", "Сейчас, мм/с", "Предел расхода, мм/с", "Фактически, мм/с",
               "Вибрации, %", "Оценка", "Поставить, мм/с", "Пояснение"],
              [[f["name"], f["key"], fmt(f["speed"], 0), fmt(f["cap"], 0), fmt(f["eff"], 0), fmt(f["level"]),
                f["verdict"], fmt(f["rec"], 0) if f["rec"] else "оставить", f["note"]] for f in sl["features"]])

    data = {"rows": rows, "slicer": sl, "gcode": os.path.basename(gcode) if gcode else None,
            "files": len(recs), "npass": npass, "labels": labels, "compare": is_cmp, "allow_up": bool(a.allow_up), "accel": a.accel, "quiet": a.quiet, "peak": a.peak, "peaks": peaks, "step": step,
            "date": time.strftime("%Y-%m-%d %H:%M")}
    html = render_html(data)
    out_html = os.path.join(a.out, "vibr_report_%s.html" % stamp)
    with io.open(out_html, "w", encoding="utf-8") as fh:
        fh.write(html)
    if own:
        save_cache(archive_own(own, a.out, stamp), recs)
        if a.clean:
            with io.open(os.path.join(a.out, SERIES_FILE), "w", encoding="utf-8") as fh:
                fh.write(stamp)
            say("vibr_report: new series started - older tests are excluded from VIBR_COMPARE")
    prune(a.out, KEEP_RUNS)

    say("vibr_report: %d measurements, %d %s, speeds %.0f-%.0f mm/s"
        % (len(recs), npass, "test(s)" if is_cmp else "pass(es)", rows[0]["speed"], rows[-1]["speed"]))
    say("Vibration peaks: " + (", ".join("%.0f" % p for p in peaks) or "none") + " mm/s")
    say("Quiet zones: " + (", ".join(("%.0f" % z[0]) if z[0] == z[1] else ("%.0f-%.0f" % z) for z in zones(rows, a.quiet, a.peak)) or "none"))
    say("G-code: %s" % (os.path.basename(gcode) if gcode else "not found - enter speeds in the report"))
    if sl["maxvol"]:
        say("Max volumetric speed: %g mm3/s" % sl["maxvol"])
    for f in sl["features"]:
        if f["rec"]:
            say("  change %s: %s -> %s mm/s" % (f["key"], fmt(f["eff"], 0), fmt(f["rec"], 0)))
    say("Report: " + out_html)


if __name__ == "__main__":
    main()
