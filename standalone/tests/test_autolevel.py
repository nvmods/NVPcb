import copy
import math
import re
import sys
import tempfile
import threading
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from autolevel_core import *
from grbl import GRBL,FakeTransport,status_parse

BASE=Path(__file__).resolve().parents[1]
SRC=BASE/"exemples/01_Isolation_Z30um.nc"

def ready(t=None):
    g=GRBL(t or FakeTransport())
    g.connect();g.home();g.probe_verified=True
    return g

class Core(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p=parse_program(SRC)
        cls.g=ready()
        cls.m=cls.g.scan(cls.p.bounds,9,8,2,-1,15)
    def test_source(self):
        self.assertEqual(self.p.contours,37)
        self.assertEqual(self.p.depth,-.03)
        self.assertEqual(self.p.bounds,(7.05,66.715,3.05,63.025))
    def test_map(self):
        self.assertEqual(self.g.t.probes,77)
        self.assertEqual(self.m["reference_samples"][0],self.m["reference_final"])
        lo,hi=validate_grid(self.m)
        self.assertAlmostEqual(hi-lo,.271,places=3)
    def test_compensated_geometry(self):
        text,s=compile_program(self.p,self.m)
        self.assertLessEqual(s["max_segment"],.5000001)
        self.assertGreaterEqual(s["safe"],max(max(row) for row in self.m["z"])+2)
        self.assertTrue(text.endswith("M5\n"))
        # Every cut target and midpoint follows interpolated surface to <= 1 micron.
        xy=None;z=None;vertex_count=0;last_cut=None
        for line in text.splitlines():
            if line.startswith("G0 Z"): z=float(line.split("Z")[1]);last_cut=None
            elif line.startswith("G0 X"):
                self.assertAlmostEqual(z,s["safe"],places=4)
                xy=tuple(map(float,re.findall(r"[XY](-?\d+\.\d+)",line)))
            elif line.startswith("G1 Z"):
                z=float(re.search(r"Z(-?\d+\.\d+)",line).group(1))
                self.assertLess(abs(z-height(self.m,*xy)-self.p.depth),.0002)
                last_cut=(*xy,z);vertex_count+=1
            elif line.startswith("G1 X"):
                x,y,z=map(float,re.findall(r"[XYZ](-?\d+\.\d+)",line));xy=(x,y)
                self.assertLess(abs(z-height(self.m,x,y)-self.p.depth),.0002)
                if last_cut:
                    a,b,c=last_cut
                    self.assertLessEqual(math.hypot(x-a,y-b),.5002)
                    self.assertLess(abs((z+c)/2-height(self.m,(x+a)/2,(y+b)/2)-self.p.depth),.0011)
                last_cut=(x,y,z)
        self.assertEqual(vertex_count,37)
    def test_flat(self):
        m=copy.deepcopy(self.m)
        m["z"]=[[.0]*len(m["x"]) for _ in m["y"]]
        text,s=compile_program(self.p,m)
        self.assertEqual(s["z_min"],-.03);self.assertEqual(s["z_max"],-.03)
        self.assertEqual(s["safe"],2)
    def test_bilinear_saddle(self):
        m=copy.deepcopy(self.m)
        m["x"]=[0.,1.];m["y"]=[0.,1.];m["z"]=[[0.,.3],[.3,0.]]
        self.assertAlmostEqual(height(m,.5,.5),.15)
        prev=(0.,0.)
        H=lambda p:height(m,*p)
        for q in interpolate_segment(m,prev,(1.,1.)):
            midpoint=((q[0]+prev[0])/2,(q[1]+prev[1])/2)
            self.assertLessEqual(abs(H(midpoint)-(H(prev)+H(q))/2),.00080001)
            prev=q
    def test_reject_bad_nc(self):
        raw=SRC.read_text()
        for bad in [raw.replace("G21 G90","G21 G91",1),
                    raw.replace("G1 Z-0.030 F15","G1 Z-1.800 F15",1),
                    raw.replace("M3 S1000","M6",1),
                    raw.replace("G1 X","G2 X",1),
                    raw.replace("G0 Z2.000","G0 Z-0.2",1),
                    raw.replace("F80","F900",1)]:
            with self.assertRaises(SafetyError):parse_text(bad)
    def test_reject_invalid_map(self):
        for kind in ("missing","jump","bounds","travel"):
            m=copy.deepcopy(self.m)
            if kind=="missing":m["z"][0][0]=None
            elif kind=="jump":m["z"][0][0]=.95
            elif kind=="bounds":m["x"][0]+=1
            else:m["offset"][2]=-1
            with self.assertRaises(SafetyError):compile_program(self.p,m)
    def test_demo_cannot_export(self):
        with tempfile.TemporaryDirectory() as d:
            target=Path(d)/"TEST.nc"
            with self.assertRaises(SafetyError):save_compensated(target,self.p,self.m)
            self.assertFalse(target.exists())
    def test_real_flag_guard_and_no_overwrite(self):
        # Temporary file exclusively for unit tests; never delivered as an actual job.
        m=copy.deepcopy(self.m);m["simulated"]=False
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/"TEST_ONLY.nc"
            save_compensated(f,self.p,m)
            self.assertGreater(f.stat().st_size,1000)
            with self.assertRaises(SafetyError):save_compensated(f,self.p,m)
    def test_automatic_no_firmware_writes(self):
        writes=self.g.t.writes
        self.assertFalse(any(re.match(rb"\$\d+=",w) for w in writes))
        self.assertFalse(any(b"M3" in w or b"G10" in w or b"G92" in w for w in writes))

class Hardware(unittest.TestCase):
    def setUp(self):self.p=parse_program(SRC)
    def test_alarm_stops(self):
        t=FakeTransport(fail_at=4);g=ready(t)
        with self.assertRaisesRegex(SafetyError,"ALARM:5"):g.scan(self.p.bounds,9,8,2,-1,15)
        self.assertEqual(t.probes,4);self.assertFalse(g.homed)
        self.assertEqual(t.writes[-2:],[b"!",b"\x18"])
    def test_reset_stops(self):
        t=FakeTransport(reset_at=3);g=ready(t)
        with self.assertRaisesRegex(SafetyError,"redémarré"):g.scan(self.p.bounds,9,8,2,-1,15)
        self.assertEqual(t.probes,3);self.assertFalse(g.homed)
    def test_cancel_stops(self):
        t=FakeTransport();g=ready(t)
        def cancel(*a):g.cancel.set()
        with self.assertRaisesRegex(SafetyError,"annulée"):g.scan(self.p.bounds,9,8,2,-1,15,on_point=cancel)
        self.assertEqual(t.probes,3);self.assertFalse(g.homed)
    def test_no_scan_without_home(self):
        t=FakeTransport();g=GRBL(t);g.connect()
        with self.assertRaises(SafetyError):g.scan(self.p.bounds,9,8,2,-1,15)
        self.assertEqual(t.probes,0)
    def test_refuse_wrong_settings(self):
        t=FakeTransport();t.settings[20]=0;g=GRBL(t)
        with self.assertRaisesRegex(SafetyError,r"\$20"):g.connect()
        self.assertNotIn(b"$H\n",t.writes)
    def test_bounds_checked_before_motion(self):
        t=FakeTransport();g=ready(t)
        with self.assertRaises(SafetyError):g.scan((150,210,0,60),9,8,2,-1,15)
        self.assertEqual(t.probes,0)
    def test_offset_change(self):
        t=FakeTransport();g=ready(t);t.offset=(-150.,-100.,-21.)
        with self.assertRaisesRegex(SafetyError,"G54 modifié"):g.scan(self.p.bounds,9,8,2,-1,15)
        self.assertEqual(t.probes,0)
    def test_drift_reject(self):
        class Drift(FakeTransport):
            def line(self,s):
                if s.startswith("[PRB:") and self.probes==75:
                    vals=list(map(float,s[5:-3].split(",")))
                    self.p[2]+=0.025;vals[2]+=.025
                    s="[PRB:"+",".join(fmt(x) for x in vals)+":1]"
                super().line(s)
        t=Drift();g=ready(t)
        m=g.scan(self.p.bounds,9,8,2,-1,15)
        self.assertTrue(m['scan_pending'])
        self.assertTrue(g.homed)
        self.assertAlmostEqual(m['scan_initial_closure']['drift'],0,places=4)
        self.assertAlmostEqual(m['scan_initial_closure']['repeat'],.025,places=4)
        with self.assertRaises(SafetyError):compile_program(self.p,m)
    def test_first_point_repeatability(self):
        class Unstable(FakeTransport):
            def line(self,s):
                if s.startswith("[PRB:") and self.probes==2:
                    vals=list(map(float,s[5:-3].split(",")))
                    self.p[2]+=.02; vals[2]+=.02
                    s="[PRB:"+",".join(fmt(x) for x in vals)+":1]"
                super().line(s)
        t=Unstable();g=ready(t)
        with self.assertRaisesRegex(SafetyError,"3 palpages"):g.scan(self.p.bounds,9,8,2,-1,15)
        self.assertEqual(t.probes,3);self.assertFalse(g.homed)
    def test_missing_prb(self):
        class NoPRB(FakeTransport):
            def line(self,s):
                if s.startswith("[PRB:") and self.probes==1:return
                super().line(s)
        t=NoPRB();g=ready(t)
        with self.assertRaisesRegex(SafetyError,"PRB"):g.scan(self.p.bounds,9,8,2,-1,15)
        self.assertEqual(t.probes,1);self.assertFalse(g.homed)
    def test_probe_flag_sequence(self):
        t=FakeTransport();g=ready(t);g.probe_verified=False
        orig=g.idle
        calls=[0]
        def idle(timeout):
            calls[0]+=1
            t.manual=(calls[0]==2)
            return orig(timeout)
        g.idle=idle;g.verify_probe()
        self.assertTrue(g.probe_verified)
    def test_status(self):
        self.assertEqual(status_parse("<Idle|MPos:-1,-2,-3|FS:0,0|Pn:ZP>")["pins"],"ZP")
        self.assertEqual(status_parse("<Idle|MPos:-1,-2,-3|FS:0,0>")["pins"],"")

if __name__=="__main__":unittest.main(verbosity=2)
