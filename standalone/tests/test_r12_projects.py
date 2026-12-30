"""Generic PCB jobs and initial Z-high probe; all I/O simulated."""
import copy
import re
import unittest
from dataclasses import replace
from pathlib import Path
from autolevel_core import SafetyError, parse_program, parse_text
from controller import Controller, WorkshopFake
from finishing import (parse_finish, board_bounds, project_key, covers, compile_finish,
                       edge_nodes, recovery_outline, load_finish)
from multipass import reference_points,validate_reuse,rebind_project
from test_controller import SRC, setup, SMALL

HEAD='G21 G90 G17 G94\nG54\nM5\nG0 Z2\nM3 S1000\nG4 P2\n'
TAIL='G0 Z2\nM5\n'

def generic():
    p=parse_text(SMALL,'unrelated.nc')
    d=parse_finish(HEAD+'G0 X3 Y3\nG1 Z-0.4 F20\nG0 Z2\nG1 Z-0.8 F20\nG0 Z2\nG0 X4 Y4\nG1 Z-0.4 F20\n'+TAIL,'trous.nc',.8)
    o=parse_finish(HEAD+'G0 X0.5 Y0.5\nG1 Z-0.15 F10\nG1 X7 Y0.5 F45\nG1 X7 Y6 F45\nG1 X0.5 Y6 F45\nG1 X0.5 Y0.5 F45\n'+TAIL,'forme.nc',1.5)
    p.finishes=(d,o)
    return p,d,o

class R12Projects(unittest.TestCase):
    def mapped(self,p):
        g=setup();g.raise_z();g.probe_verified=True;g.zero_z_from_top()
        b=board_bounds(p);nx=max(5,int((b[1]-b[0])/8)+2);ny=max(5,int((b[3]-b[2])/8)+2)
        m=g.scan_program(p,(b,nx,ny,2,-1,15))
        return g,m

    def mount(self,g,p,m,f,delta=0):
        g.prepare_tool(p,m,f)
        g.t.board_offset=(*g.t.board_offset[:2],g.t.board_offset[2]+delta)
        g.probe_verified=True
        before=len(g.t.writes);old=g.offset[:2];grid=copy.deepcopy(m['z'])
        g.zero_new_tool(p,m,10,10,finish=f,use_current=True,from_top=True,search_feed=70)
        self.assertEqual(g.offset[:2],old);self.assertEqual(m['z'],grid)
        self.assertTrue(any(b.startswith(b'G38.2') and b'F70.0000' in b for b in g.t.writes[before:]))
        self.assertTrue(g.reference_ok)

    def test_v1_v2_r03_profiles_detected(self):
        for folder,count,bounds in [(SRC.parent,66,(1.,79.,1.,69.)),(SRC.parent/'Carrefour_V2_R02',90,(1.,97.,1.,97.)),(SRC.parent/'Carrefour_V2_R03',90,(1.,97.,1.,97.))]:
            p=parse_program(folder/'01_Isolation_Z30um.nc')
            self.assertEqual(board_bounds(p),bounds)
            self.assertEqual(sum(f.count for f in p.finishes if f.mode=='drill'),count)
            self.assertTrue(all(f.rectangular for f in p.finishes if f.mode=='outline'))
        self.assertEqual(len(edge_nodes((1.,97.,1.,97.))),32)

    def test_v2_r03_complete_surface_and_each_finishing_profile(self):
        p=parse_program(SRC.parent/'Carrefour_V2_R03'/'01_Isolation_Z30um.nc')
        g,m=self.mapped(p)
        self.assertEqual(m['project_digest'],project_key(p));self.assertTrue(covers(m,board_bounds(p)))
        r03_drills=[f for f in p.finishes if f.mode=='drill']
        gentle=next(f for f in p.finishes if f.gentle)
        # Entire R03 isolation and contour compiled from the real NC; real
        # drilling sequence simulated and all 90 centres accounted for.
        from autolevel_core import compile_program
        text,stats=compile_program(p,m)
        self.assertGreater(len(text),10000)
        for f in r03_drills:
            self.mount(g,p,m,f,.05)
            g.run_finish(p,f,m,allow_unrecorded=True)
        self.assertEqual(len(m['drilled_points']),90)
        self.mount(g,p,m,gentle,.10)
        text,stats=compile_finish(gentle,m)
        self.assertEqual(stats['max_depth'],1.4)
        self.assertGreater(len(text),10000)
        self.assertEqual(recovery_outline(p,next(f.digest for f in p.finishes if f.skin and not f.gentle)),gentle)
        # Tool-reference and contour geometry validated without a real spindle.
        self.assertTrue(g.reference_ok)

    def test_generic_complete_sequence_and_reengrave(self):
        p,d,o=generic()
        g,m=self.mapped(p)
        self.assertEqual(board_bounds(p),(.5,7.,.5,6.))
        # Verify initial isolation, generic drill, tool swap back to isolation,
        # and final outline, with no board-specific file names.
        g.run_job(p,m)
        self.mount(g,p,m,d,.4);g.run_finish(p,d,m)
        self.assertEqual(len(m['drilled_points']),2)
        self.mount(g,p,m,None,-.3);g.run_job(p,m,depth=.04,allow_after_drill=True)
        self.mount(g,p,m,o,.15);g.run_finish(p,o,m)
        self.assertTrue(m['outline_done'])
        self.assertEqual(g.t.speed,0)

    def test_no_mixing_v1_v2_or_changed_diameter(self):
        p,d,o=generic();g,m=self.mapped(p)
        wrong=load_finish(SRC.parent/'03_Percage_0p9mm_PCB1p6.nc')
        n=len(g.t.writes)
        with self.assertRaises(SafetyError):g.prepare_tool(p,m,wrong)
        self.assertEqual(n,len(g.t.writes))
        altered=replace(p,finishes=(replace(d,diameter=1.0),o))
        with self.assertRaises(SafetyError):validate_reuse(altered,m)

    def test_rebind_covered_operations_without_new_scan(self):
        p,d,o=generic()
        g,m=self.mapped(p)
        extra=parse_finish(HEAD+'G0 X3 Y2\nG1 Z-0.4 F20\n'+TAIL,'trou-sup.nc',.8)
        new=replace(p,finishes=(d,o,extra))
        n=g.t.probes;candidate=rebind_project(p,new,m)
        self.assertEqual(g.t.probes,n)
        self.assertEqual(candidate['z'],m['z'])
        self.assertEqual(candidate['offset'],m['offset'])
        validate_reuse(new,candidate)
        far=parse_finish(HEAD+'G0 X30 Y20\nG1 Z-0.4 F20\n'+TAIL,'hors.nc',.8)
        with self.assertRaises(SafetyError):rebind_project(p,replace(p,finishes=(d,o,far)),m)

    def test_bad_finish_programs(self):
        valid=HEAD+'G0 X3 Y3\nG1 Z-0.4 F20\n'+TAIL
        for bad in [valid.replace('G90','G91'),valid.replace('Z-0.4','Z-0.9'),
                    valid.replace('M5\nG0','G10 L20 P1 Z0\nG0',1),
                    valid.replace('G0 Z2\nM5','G0 X1 Y2\nM5'),
                    valid.replace('M3 S1000','M3 S1100')]:
            with self.subTest(bad=bad), self.assertRaises(SafetyError):parse_finish(bad,'bad.nc',.8)
        bad=HEAD+'G0 X0 Y0\nG1 Z-0.3 F10\nG1 X3 Y0 F45\nG1 X3 Y3 F45\nG1 X0 Y0 F45\nG0 Z2\nG0 X0 Y0\nG1 Z-0.8 F10\nG1 X3 Y0 F45\nG1 X3 Y3 F45\nG1 X0 Y0 F45\n'+TAIL
        with self.assertRaises(SafetyError):parse_finish(bad,'deep.nc',2.)

    def test_nonrectangular_full_grid_only(self):
        p,d,o=generic()
        s=HEAD+'G0 X0.5 Y0.5\nG1 Z-0.15 F10\nG1 X7 Y0.5 F45\nG1 X3 Y6 F45\nG1 X0.5 Y0.5 F45\n'+TAIL
        o=parse_finish(s,'triangle.nc',2.);self.assertFalse(o.rectangular)
        p.finishes=(d,o)
        g,m=self.mapped(p)
        self.assertIn('G1 X',compile_finish(o,m)[0])

    def test_initial_top_from_home_and_low_position(self):
        for low in (False,True):
            g=setup()
            if not low:g.raise_z()
            g.probe_verified=True
            before=len(g.t.writes);old=g.offset;probes=g.t.probes
            s=g.zero_z_from_top(30,10,70)
            self.assertEqual(g.t.probes-probes,4)
            self.assertAlmostEqual(g.offset[2],-19.92,places=3)
            self.assertEqual(g.offset[:2],old[:2]);self.assertAlmostEqual(s['work'][2],2.,places=3)
            moves=[w for w in g.t.writes[before:] if w.startswith((b'G0 ',b'G38.2 '))]
            self.assertTrue(moves[0].startswith(b'G0 Z'));self.assertIn(b'F70.0000',moves[1])
            self.assertEqual(len([w for w in moves if w.startswith(b'G38.2 ') and b'F10.0000' in w]),3)
            search=float(re.search(rb'Z(-?\d+\.\d+)',moves[1])[1])+old[2]
            self.assertAlmostEqual(search,-29.75,places=3)
            self.assertFalse(any(w.startswith(b'M3') for w in g.t.writes[before:]))

    def test_initial_no_contact_no_offset_write(self):
        g=setup();g.raise_z();g.probe_verified=True;g.t.fail_at=g.t.probes+1
        n=len(g.t.writes);old=g.offset
        with self.assertRaisesRegex(SafetyError,'ALARM:5'):g.zero_z_from_top()
        self.assertEqual(g.offset,old)
        self.assertFalse(any(w.startswith(b'G10') for w in g.t.writes[n:]))
        self.assertFalse(g.homed);self.assertFalse(g.z_ready)

if __name__=='__main__':unittest.main()
