# klipper-vibr-report-libreq1pro

- vibr_test.cfg: measurement macros for modern Klipper.
- extras/vibr_report.py: stdlib-only Klipper bridge; no NumPy imports.
- vibr_report.py / template: original report algorithm and standalone HTML.
- offline/linux-aarch64-cp313: pinned NumPy wheel for isolated analyzer.
- install.sh, start.sh, stop.sh, uninstall.sh: local installation and scoped worker lifecycle.
- tests/: synthetic and configuration checks, no hardware movement.
- conversations/: task notes, no access tokens.

- `stdata_report.py` — автономный HTML-отчёт по скоростным замерам ShakeTune, запуск через `start.sh --stdata`.

- `README.en.md`, `docs/images/` — публичные инструкции и реальные изображения для GitHub.
