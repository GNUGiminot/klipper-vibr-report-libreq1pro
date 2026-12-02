import configparser
import importlib.util
import math
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
import jinja2
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import vibr_report as report
CFG = configparser.ConfigParser(interpolation=None)
CFG.read(ROOT / 'vibr_test.cfg', encoding='utf-8')
ENV = jinja2.Environment('{%', '%}', '{', '}')
class Rejected(Exception): pass
def reject(message): raise Rejected(message)
def state(printing=False):
 return {'print_stats': {'state':'printing' if printing else 'standby'},'pause_resume':{'is_paused':False},
 'toolhead':{'homed_axes':'xyz','axis_minimum':{'x':-5.5,'y':-4.5,'z':-4},'axis_maximum':{'x':246,'y':258,'z':244},'max_velocity':600,'max_accel':20000,'minimum_cruise_ratio':.5,'square_corner_velocity':8},
 'configfile':{'settings':{'printer':{'max_accel':20000}}},'vibr_report':{'run_id':'20261202_123456_123'}}
def render(name, params=None, printing=False):
 return ENV.from_string(CFG['gcode_macro '+name]['gcode']).render(params=params or {},printer=state(printing),rawparams='',action_raise_error=reject)
class LibreTests(unittest.TestCase):
 def test_no_shell_extension_needed(self):
  self.assertNotIn('gcode_shell_command', CFG.sections());self.assertNotIn('RUN_SHELL_COMMAND',(ROOT/'vibr_test.cfg').read_text())
 def test_all_macro_templates_compile(self):
  for s in CFG:
   if 'gcode' in CFG[s]:ENV.from_string(CFG[s]['gcode'])
 def test_print_guard_before_homing(self):
  with self.assertRaises(Rejected):render('VIBR_TEST',printing=True)
 def test_validation_rejects_bad_step_speed_and_size(self):
  for p in [{'SPEED_INCREMENT':'0'},{'MIN_SPEED':'-1'},{'MAX_SPEED':'1000'},{'SIZE':'1000'},{'ACCEL':'0'},{'PASSES':'20'},{'Z_HEIGHT':'999'},{'QUIET':'90','PEAK':'30'}]:
   with self.subTest(p=p),self.assertRaises(Rejected):render('_VIBR_VALIDATE',p)
 def test_validate_does_not_home(self):
  s=render('_VIBR_VALIDATE');self.assertNotIn('G28',s);self.assertIn('VIBR_REPORT_PREPARE',s)
 def test_modern_velocity_restoration(self):
  s=render('_VIBR_RUN',{'MIN_SPEED':'30','MAX_SPEED':'40','SPEED_INCREMENT':'5'})
  self.assertNotIn('ACCEL_TO_DECEL',s);self.assertIn('MINIMUM_CRUISE_RATIO=0.5',s);self.assertIn('SQUARE_CORNER_VELOCITY=8',s)
 def test_unique_sample_and_report_run(self):
  s=render('_VIBR_RUN',{'MIN_SPEED':'30','MAX_SPEED':'40','SPEED_INCREMENT':'5'})
  self.assertIn('NAME=vibr_20261202_123456_123_sp30_00_p1',s);self.assertIn('VIBR_REPORT_BUILD RUN_ID=20261202_123456_123',s)
 def test_zero_signal_and_disjoint_runs(self):
  rows,_=report.analyse([{'group':'','pass':1,'speed':30,'e':0,'axes':[0,0,0],'dom':80}]);self.assertEqual(rows[0]['level'],0)
  with self.assertRaises(ValueError):report.analyse([])
 def test_modern_dirs_take_priority(self):
  with tempfile.TemporaryDirectory() as td:
   root=Path(td)
   for p in ['gcode_files','klipper_config','printer_data/config','printer_data/gcodes']:(root/p).mkdir(parents=True,exist_ok=True)
   g,o=report.default_dirs(td);self.assertEqual(g,str(root/'printer_data/gcodes'));self.assertEqual(o,str(root/'printer_data/config/vibr_report_results'))
 def test_verified_archive_before_source_removal(self):
  with tempfile.TemporaryDirectory() as td:
   p=Path(td)/'adxl345-vibr_sp30_00_p1.csv';p.write_bytes(b'sample\n');a=report.archive_own([str(p)],td,'20261202_120000')
   self.assertFalse(p.exists())
   with tarfile.open(a) as t:self.assertEqual(t.extractfile(p.name).read(),b'sample\n')
 def test_missing_measurements_are_not_silently_accepted(self):
  with tempfile.TemporaryDirectory() as td:
   with self.assertRaises(ValueError):report.wait_current_run(str(Path(td)/"*.csv"),3,timeout=0)
 def test_synthetic_html_without_printer(self):
  with tempfile.TemporaryDirectory() as td:
   d=Path(td);samples=d/'samples';samples.mkdir()
   for speed,amplitude in [(30,1),(35,3),(40,1.5)]:
    p=samples/('adxl345-vibr_sp%d_00_p1.csv'%speed)
    with p.open('w') as f:
     f.write('#time,accel_x,accel_y,accel_z\n'.replace('\\n','\n'))
     for i in range(4096):
      t=i/3200.;a=amplitude*math.sin(2*math.pi*80*t);f.write('%.7f,%.7f,%.7f,%.7f\n'.replace('\\n','\n')%(t,a,a*.5,a*.2))
   out=d/'out';p=subprocess.run([sys.executable,str(ROOT/'vibr_report.py'),'--input',str(samples),'--out',str(out)],capture_output=True,text=True)
   self.assertEqual(p.returncode,0,p.stdout+p.stderr);self.assertEqual(len(list(out.glob('vibr_report_*.html'))),1)
if __name__=='__main__':unittest.main()
