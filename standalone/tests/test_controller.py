import copy
import re
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from controller import Controller, WorkshopFake
from autolevel_core import SafetyError, parse_program, parse_text

SRC=Path(__file__).resolve().parents[1]/'exemples'/'01_Isolation_Z30um.nc'
SMALL='''G21 G90 G17 G94 G54
M5
G0 Z2
M3 S1000
G4 P2
G0 X1 Y1
G1 Z-0.03 F15
G1 X5 Y1 F80
G1 X5 Y5 F80
G1 X1 Y5 F80
G1 X1 Y1 F80
G0 Z2
M5
'''

def setup(t=None):
    g=Controller(t or WorkshopFake());g.connect();g.home()
    for a,d in [('X',50),('X',50),('X',39),('Y',50),('Y',44)]:g.jog(a,d)
    g.zero_xy()
    # Exercise the actual open/closed/open continuity procedure.
    orig=g.idle;n=[0]
    def idle(timeout):
        n[0]+=1;g.t.manual=(n[0]==2)
        return orig(timeout)
    g.idle=idle;g.verify_probe();g.idle=orig
    for d in (-5,-5,-5,-1,-1,-1):g.jog('Z',d)
    return g

def mapped(t=None,p=None):
    g=setup(t);g.zero_z();p=p or parse_text(SMALL)
    m=g.scan_program(p,(p.bounds,3,3,2,-1,15) if p.filename=='NC' else (p.bounds,9,8,2,-1,15))
    return g,p,m

class ControllerTests(unittest.TestCase):
    def test_small_example(self):
        p=parse_program(SRC.parent/'00_Test_20x10_Z30um.nc')
        self.assertEqual(p.bounds,(1,19,1,9))
        self.assertEqual(p.depth,-.03)
        g=setup();g.zero_z();m=g.scan_program(p,(p.bounds,4,3,2,-1,15));g.run_job(p,m,dry=True);g.run_job(p,m)
        self.assertEqual(g.t.speed,0)
    def test_jog_before_home(self):
        g=Controller(WorkshopFake());g.connect()
        with self.assertRaises(SafetyError):g.jog('X',1)
        self.assertFalse(any(w.startswith(b'$J') for w in g.t.writes))
    def test_jog_limit(self):
        g=Controller(WorkshopFake());g.connect();g.home();n=len(g.t.writes)
        with self.assertRaises(SafetyError):g.jog('X',-10)
        self.assertFalse(any(w.startswith(b'$J') for w in g.t.writes[n:]))
    def test_xy_low_rejected(self):
        g=Controller(WorkshopFake());g.connect();g.home();g.jog('Z',-1)
        with self.assertRaisesRegex(SafetyError,'Z haut'):g.jog('X',1)
    def test_probe_short_and_zero(self):
        g=setup();before=g.t.offset[:2];s=g.zero_z(2,10)
        self.assertEqual(g.t.probes,3);self.assertEqual(g.offset[:2],before)
        self.assertAlmostEqual(g.offset[2],-19.92,places=3)
        self.assertAlmostEqual(s['work'][2],2,places=3)
        self.assertTrue(g.z_ready)
        cmds=[w for w in g.t.writes if w.startswith(b'G38.2')]
        self.assertEqual(len(cmds),3);self.assertTrue(all(b'F10.0000' in w for w in cmds))
        self.assertFalse(any(re.match(rb'\$\d+=',w) for w in g.t.writes))
    def test_failed_probe_invalidates(self):
        g=setup(WorkshopFake(fail_at=2))
        with self.assertRaisesRegex(SafetyError,'ALARM:5'):g.zero_z()
        self.assertFalse(g.z_ready);self.assertFalse(g.homed);self.assertFalse(g.xy_ready)
        self.assertNotIn(b'G10 L2 P1 Z-19.9200\n',g.t.writes)
        self.assertEqual(g.t.writes[-2:],[b'!',b'\x18'])
    def test_unsafe_probe_target_never_sent(self):
        g=setup();g.t.p[2]=-29.;n=len(g.t.writes)
        with self.assertRaises(SafetyError):g.zero_z(3)
        self.assertFalse(any(w.startswith(b'G38.2') for w in g.t.writes[n:]))
    def test_scan_requires_new_zero(self):
        g=setup();p=parse_text(SMALL)
        with self.assertRaises(SafetyError):g.scan_program(p,(p.bounds,3,3,2,-1,15))
        self.assertEqual(g.t.probes,0)
    def test_stale_map_rejected(self):
        g,p,m=mapped();n=len(g.t.writes)
        with self.assertRaises(SafetyError):g.run_job(p,copy.deepcopy(m))
        self.assertFalse(any(w.startswith(b'M3') for w in g.t.writes[n:]))
    def test_simulation_mode_mismatch(self):
        g,p,m=mapped();m['simulated']=False
        with self.assertRaises(SafetyError):g.run_job(p,m)
    def test_dry_and_full_engraving(self):
        g,p,m=mapped(p=parse_program(SRC));n=len(g.t.writes)
        g.run_job(p,m,dry=True);dry=g.t.writes[n:]
        self.assertFalse(any(w.startswith(b'M3') for w in dry))
        self.assertTrue(all(b' Z' not in w for w in dry if w.startswith(b'G1 ')))
        self.assertEqual(g.t.speed,0);self.assertIs(g.live_map,m)
        n=len(g.t.writes);g.run_job(p,m);job=g.t.writes[n:]
        self.assertIn(b'M3 S1000\n',job);self.assertEqual(g.t.speed,0)
        self.assertEqual(g.t.state,'Idle');self.assertIs(g.live_map,m);self.assertFalse(g.reference_ok)
        self.assertTrue(any(w.startswith(b'G1 X') and b' Z' in w for w in job))
        self.assertFalse(any(re.match(rb'\$\d+=',w) for w in g.t.writes))
    def test_job_first_xy_before_spindle(self):
        g,p,m=mapped();g.t.p=[-289,-194,-1];n=len(g.t.writes)
        g.run_job(p,m);motions=[w for w in g.t.writes[n:] if w.startswith((b'G0 ',b'M3 '))]
        self.assertTrue(motions[0].startswith(b'G0 Z'))
        self.assertTrue(motions[1].startswith(b'G0 X'))
        self.assertTrue(motions[2].startswith(b'G0 Z'))
        self.assertEqual(motions[3],b'M3 S1000\n')
    def test_changed_offsets_prevent_spindle(self):
        g,p,m=mapped();g.t.offset=(-155.,-100.,-20.);n=len(g.t.writes)
        with self.assertRaises(SafetyError):g.run_job(p,m)
        self.assertFalse(any(w.startswith(b'M3') for w in g.t.writes[n:]))
    def test_cancel_during_job(self):
        g,p,m=mapped()
        def stop(n,total):
            if g.t.speed:g.cancel.set()
        with self.assertRaises(SafetyError):g.run_job(p,m,on_progress=stop)
        self.assertFalse(g.homed);self.assertEqual(g.t.speed,0);self.assertIsNone(g.live_map)
        self.assertEqual(g.t.writes[-2:],[b'!',b'\x18'])
    def test_alarm_during_cut(self):
        class Alarm(WorkshopFake):
            def write(self,b):
                if b.startswith(b'G1 X') and self.speed:
                    self.writes.append(b);self.state='Alarm';self.line('ALARM:2');return len(b)
                return super().write(b)
        g,p,m=mapped(Alarm())
        with self.assertRaisesRegex(SafetyError,'ALARM:2'):g.run_job(p,m)
        self.assertFalse(g.homed);self.assertEqual(g.t.speed,0)
    def test_homing_and_jog_invalidate_map(self):
        g,p,m=mapped();g.raise_z();self.assertIsNone(g.live_map)
        with self.assertRaises(SafetyError):g.run_job(p,m)
        g.home();self.assertFalse(g.xy_ready);self.assertFalse(g.z_ready)

if __name__=='__main__':unittest.main(verbosity=2)
