"""Accuracy-only closure refusal and recovery, entirely simulated."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from autolevel_core import SafetyError, fmt, parse_text, load_map, compile_program
from controller import Controller, WorkshopFake, MapCheckError
from multipass import validate_reuse
from test_controller import setup, SMALL

class Drift(WorkshopFake):
    shifts={}
    def line(self,text):
        if text.startswith('[PRB:') and self.probes in self.shifts:
            v=list(map(float,text[5:-3].split(',')))
            v[2]+=self.shifts[self.probes]; self.p[2]+=self.shifts[self.probes]
            text='[PRB:'+','.join(fmt(x) for x in v)+':1]'
        super().line(text)

class R13(unittest.TestCase):
    def mapped(self,delta=.030,tol=.020,at_end=None):
        t=Drift();t.shifts={};g=setup(t);g.zero_z_from_top()
        p=parse_text(SMALL)
        n=t.probes
        # 3x3 mesh = 11 contacts at start/grid, then 3 closure contacts.
        t.shifts={n+12:delta,n+13:delta,n+14:delta} if at_end is None else {n+12+i:v for i,v in enumerate(at_end)}
        m=g.scan_program(p,(p.bounds,3,3,2,-1,15),tolerance=tol)
        return g,p,m

    def test_refused_complete_grid_saved_and_revalidated_without_new_scan(self):
        g,p,m=self.mapped()
        self.assertTrue(m['scan_pending']);self.assertTrue(g.homed)
        self.assertFalse(g.reference_ok);self.assertIsNone(g.live_map)
        grid=copy.deepcopy(m['z']);off=g.offset
        self.assertAlmostEqual(m['scan_initial_closure']['drift'],.03,places=4)
        self.assertEqual(len(m['reference_final_samples']),3)
        n=len(g.t.writes)
        for f in (lambda:validate_reuse(p,m),lambda:compile_program(p,m),lambda:g.run_job(p,m),lambda:g.prepare_tool(p,m)):
            with self.assertRaises(SafetyError):f()
        self.assertFalse(any(w.startswith(b'M3') for w in g.t.writes[n:]))
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'pending.json';path.write_text(json.dumps(m))
            m=load_map(path)
        # Rehome with the same offsets, as after restarting the application.
        g.home();g.probe_verified=True;g.t.shifts={}
        count=g.t.probes;n=len(g.t.writes)
        g.revalidate_scan(p,m)
        self.assertEqual(g.t.probes-count,12)
        self.assertEqual(m['z'],grid);self.assertEqual(g.offset,off)
        self.assertFalse(m['scan_pending']);self.assertTrue(g.reference_ok)
        self.assertFalse(any(w.startswith(b'G10') for w in g.t.writes[n:]))
        self.assertAlmostEqual(m['scan_initial_closure']['drift'],.03,places=4)
        g.run_job(p,m,dry=True)

    def test_recheck_failure_preserves_map_homing_and_blocks_cut(self):
        g,p,m=self.mapped();grid=copy.deepcopy(m['z']);n=g.t.probes
        g.t.shifts={i:.035 for i in range(n+1,n+13)}
        with self.assertRaises(MapCheckError):g.revalidate_scan(p,m)
        self.assertTrue(g.homed);self.assertTrue(m['scan_pending'])
        self.assertEqual(m['z'],grid);self.assertFalse(g.reference_ok)
        self.assertFalse(m['scan_last_recheck']['accepted'])

    def test_unstable_final_even_if_median_ok(self):
        g,p,m=self.mapped(at_end=[0,.018,0])
        self.assertTrue(m['scan_pending'])
        self.assertAlmostEqual(m['scan_initial_closure']['repeat'],.018,places=4)

    def test_small_final_shift_and_bounded_tolerance(self):
        g,p,m=self.mapped(delta=.015)
        self.assertFalse(m['scan_pending']);validate_reuse(p,m)
        self.assertTrue(g.reference_ok)
        n=g.t.probes
        with self.assertRaises(SafetyError):g.scan_program(p,(p.bounds,3,3,2,-1,15),tolerance=.05)
        self.assertEqual(n,g.t.probes)

    def test_pending_offset_mismatch_no_motion(self):
        g,p,m=self.mapped();m['offset'][0]+=.1
        n=g.t.probes
        with self.assertRaises(SafetyError):g.revalidate_scan(p,m)
        self.assertEqual(n,g.t.probes)

    def test_alarm_in_final_contacts_remains_fatal(self):
        t=Drift();t.shifts={};g=setup(t);g.zero_z_from_top()
        p=parse_text(SMALL);t.fail_at=t.probes+13
        with self.assertRaisesRegex(SafetyError,"ALARM:5"):
            g.scan_program(p,(p.bounds,3,3,2,-1,15))
        self.assertFalse(g.homed);self.assertIsNone(g.live_map)

    def test_z_before_xy_and_explicit_g54_reuse(self):
        g=setup();g.raise_z();g.xy_ready=False;off=g.offset[:2]
        g.zero_z_from_top()
        self.assertTrue(g.z_ready);self.assertFalse(g.xy_ready)
        n=len(g.t.writes);g.use_saved_xy()
        self.assertTrue(g.xy_ready);self.assertTrue(g.z_ready)
        self.assertEqual(off,g.offset[:2])
        self.assertFalse(any(w.startswith(b'G10') for w in g.t.writes[n:]))
        g.zero_xy(preserve_z=True);self.assertTrue(g.z_ready)

    def test_custom_jog_bounds(self):
        g=setup();g.raise_z()
        start=g.snapshot()['MPos'][0]
        g.jog('X',1.375)
        self.assertAlmostEqual(g.snapshot()['MPos'][0],start+1.375,places=3)
        g.jog('Z',-.037)
        with self.assertRaises(SafetyError):g.jog('Z',-5.01)
        with self.assertRaises(SafetyError):g.jog('Z',0.00001)
