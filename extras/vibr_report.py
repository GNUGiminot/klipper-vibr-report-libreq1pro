# Правка LibreQ1Pro: в Klipper остаётся только мост запуска.
# Расчёт с собственным NumPy выполняется в .venv, штатная среда не меняется.
# LibreQ1Pro vibration report bridge. GPL-3.0.
# Only this module loads in Klipper; NumPy runs in a separate Python environment.
import datetime
import os
import re
import subprocess
import time
from pathlib import Path


class VibrReport:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.gcode = self.printer.lookup_object('gcode')
        self.reactor = self.printer.get_reactor()
        self.root = Path(config.get('project_path', '~/klipper-vibr-report-libreq1pro')).expanduser().resolve()
        self.results = Path(config.get('results_path', '~/printer_data/config/vibr_report_results')).expanduser().resolve()
        self.gcodes = Path(config.get('gcode_path', '~/printer_data/gcodes')).expanduser().resolve()
        self.timeout = config.getfloat('timeout', 600., above=0.)
        self.process = None
        self.log = None
        self.phase = 'idle'
        self.run_id = ''
        self.last_returncode = None
        self.started = 0.
        for name, callback in [('VIBR_REPORT_PREPARE', self.prepare), ('VIBR_REPORT_BUILD', self.build), ('VIBR_REPORT_STATUS', self.status), ('VIBR_REPORT_STOP', self.stop)]:
            self.gcode.register_command(name, callback, desc='LibreQ1Pro vibration report: ' + name)
        self.timer = self.reactor.register_timer(self.poll, self.reactor.NEVER)
        self.printer.register_event_handler('klippy:disconnect', self.disconnect)

    def get_status(self, eventtime):
        return {'phase': self.phase, 'run_id': self.run_id, 'last_returncode': self.last_returncode}

    def check_idle(self, gcmd):
        if self.process is not None and self.process.poll() is None:
            raise gcmd.error('A vibration report is already running')
        pause = self.printer.lookup_object('pause_resume').get_status(self.reactor.monotonic())
        stats = self.printer.lookup_object('print_stats').get_status(self.reactor.monotonic())
        if pause['is_paused'] or stats['state'] in ('printing', 'paused'):
            raise gcmd.error('VIBR_TEST is unavailable during printing or a paused print')

    def prepare(self, gcmd):
        self.check_idle(gcmd)
        self.run_id = datetime.datetime.now().strftime('%Y%m%d_%H%M%S_') + str(time.monotonic_ns())
        self.phase = 'measuring'
        self.last_returncode = None
        gcmd.respond_info('VIBR_TEST run: ' + self.run_id)

    def build(self, gcmd):
        self.check_idle(gcmd)
        compare = gcmd.get_int('COMPARE', 0, minval=0, maxval=20)
        quiet = gcmd.get_float('QUIET', 35., minval=0., maxval=100.)
        peak = gcmd.get_float('PEAK', 60., minval=0., maxval=100.)
        if not quiet < peak:
            raise gcmd.error('QUIET must be smaller than PEAK')
        accel = gcmd.get_int('ACCEL', 5000, minval=1)
        argv = [str(self.root / '.venv/bin/python'), str(self.root / 'vibr_report.py'), '--out', str(self.results), '--gcode', str(self.gcodes), '--quiet', str(quiet), '--peak', str(peak), '--accel', str(accel)]
        if compare:
            argv += ['--compare', str(compare)]
        else:
            run_id = gcmd.get('RUN_ID', '')
            if not re.fullmatch(r'[0-9_]+', run_id) or run_id != self.run_id:
                raise gcmd.error('Missing or mismatched run ID; use VIBR_TEST')
            argv += ['--run-id', run_id, '--expected-count', str(gcmd.get_int('EXPECTED', minval=1, maxval=750))]
        if gcmd.get_int('CLEAN', 0, minval=0, maxval=1):
            argv.append('--clean')
        if gcmd.get_int('ALLOW_UP', 0, minval=0, maxval=1):
            argv.append('--allow-up')
        self.results.mkdir(parents=True, exist_ok=True)
        self.log = open(self.results / 'last_report.log', 'wb')
        env = dict(os.environ, PYTHONNOUSERSITE='1', MPLBACKEND='Agg', OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1', MKL_NUM_THREADS='1')
        try:
            self.process = subprocess.Popen(argv, cwd=self.root, stdout=self.log, stderr=subprocess.STDOUT, env=env, start_new_session=True)
        except Exception:
            self.log.close()
            self.log = None
            raise
        self.phase = 'reporting'
        self.started = self.reactor.monotonic()
        self.reactor.update_timer(self.timer, self.started + .5)
        gcmd.respond_info('Measurements finished; report building in isolated Python. See VIBR_REPORT_STATUS.')

    def poll(self, eventtime):
        if self.process is None:
            return self.reactor.NEVER
        code = self.process.poll()
        if code is None and eventtime - self.started > self.timeout:
            self.process.kill()
            code = self.process.wait(timeout=5)
        if code is None:
            return eventtime + .5
        self.last_returncode = code
        self.phase = 'done' if code == 0 else 'error'
        self.process = None
        self.log.close()
        self.log = None
        self.gcode.respond_info('VIBR_REPORT %s; results: %s; log: last_report.log' % (self.phase, self.results))
        return self.reactor.NEVER

    def status(self, gcmd):
        gcmd.respond_info('VIBR_REPORT phase=%s run=%s exit=%s' % (self.phase, self.run_id, self.last_returncode))

    def stop(self, gcmd):
        self.disconnect()
        self.process = None
        self.log = None
        self.phase = "cancelled"
        gcmd.respond_info("Only report worker stopped; no printer motion command sent")

    def disconnect(self):
        # Stop only our own analyzer. No system services or printer actions.
        if self.process is not None and self.process.poll() is None:
            self.process.kill()
            self.process.wait(timeout=5)
        if self.log is not None:
            self.log.close()


def load_config(config):
    return VibrReport(config)
