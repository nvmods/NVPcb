import threading
import unittest
from test_controller import mapped,SRC,setup
from autolevel_core import parse_program,SafetyError
from finishing import load_finish
from fixture_finishes import KNOWN,OUTLINE
from multipass import reference_points

class IndependentTests(unittest.TestCase):
    def position(self,g,p,m,delta=.2):
        """Already mounted bit and manual position at an intact measured point."""
        x,y,z=reference_points(p,m)[0]
        g.t.board_offset=(*g.t.board_offset[:2],g.t.board_offset[2]+delta)
        g.t.p=[x+g.offset[0],y+g.offset[1],z+m['offset'][2]+delta+.8]
        g.probe_verified=True

    def test_direct_mounted_tool_no_prepare_no_recorded_isolation(self):
        g,p,m=mapped(p=parse_program(SRC));f=load_finish(list(KNOWN)[1])
        self.assertEqual(m['last_depth'],0)
        self.position(g,p,m);old=tuple(g.offset);n=len(g.t.writes)
        g.zero_new_tool(p,m,finish=f,use_current=True)
        self.assertAlmostEqual(g.offset[2]-old[2],.2,places=3)
        self.assertEqual(g.offset[:2],old[:2])
        self.assertNotIn(b'G10 L20 P1 X0 Y0\n',g.t.writes[n:])
        g.run_finish(p,f,m,dry=True)
        with self.assertRaises(SafetyError):g.run_finish(p,f,m)
        g.run_finish(p,f,m,allow_unrecorded=True)
        self.assertEqual(m['done_finish'],[f.digest])
        self.assertEqual(len(m['drilled_points']),30)

    def test_manual_z_changed_and_references_recover(self):
        g,p,m=mapped(p=parse_program(SRC));f=load_finish(list(KNOWN)[0])
        self.position(g,p,m);old=tuple(g.offset)
        # User previously zeroed Z manually; saved map XYZ is unchanged.
        g.offset=(*old[:2],old[2]+.45);g.t.offset=g.offset
        g.zero_new_tool(p,m,finish=f,use_current=True)
        self.assertAlmostEqual(g.offset[2]-old[2],.2,places=3)

    def test_direct_wrong_xy_refused(self):
        g,p,m=mapped(p=parse_program(SRC));f=load_finish(list(KNOWN)[0])
        g.t.p[0]+=2.3;g.probe_verified=True;n=g.t.probes
        with self.assertRaises(SafetyError):g.zero_new_tool(p,m,finish=f,use_current=True)
        self.assertEqual(g.t.probes,n)

    def test_outline_without_history_requires_confirm_and_invalidates(self):
        g=setup();g.zero_z();p=parse_program(SRC);m=g.scan_program(p,(OUTLINE,9,9,2,-1,15))
        f=load_finish(list(KNOWN)[3]);self.position(g,p,m)
        g.zero_new_tool(p,m,finish=f,use_current=True)
        with self.assertRaises(SafetyError):g.run_finish(p,f,m)
        g.run_finish(p,f,m,allow_unrecorded=True)
        self.assertTrue(m['outline_done'])
        with self.assertRaises(SafetyError):g.prepare_tool(p,m,f)

    def test_reengrave_after_drilling_with_V_reference(self):
        g,p,m=mapped(p=parse_program(SRC));f=load_finish(list(KNOWN)[2])
        self.position(g,p,m);g.zero_new_tool(p,m,finish=f,use_current=True)
        g.run_finish(p,f,m,allow_unrecorded=True)
        self.position(g,p,m);g.zero_new_tool(p,m,use_current=True)
        self.assertEqual(g.tool_digest,'isolation')
        with self.assertRaises(SafetyError):g.run_job(p,m)
        g.run_job(p,m,allow_after_drill=True);self.assertAlmostEqual(m['last_depth'],.03)

    def test_redrill_requires_confirm_without_duplicate_history(self):
        g,p,m=mapped(p=parse_program(SRC));f=load_finish(list(KNOWN)[2])
        self.position(g,p,m);g.zero_new_tool(p,m,finish=f,use_current=True)
        g.run_finish(p,f,m,allow_unrecorded=True)
        self.position(g,p,m);g.zero_new_tool(p,m,finish=f,use_current=True)
        with self.assertRaises(SafetyError):g.run_finish(p,f,m,allow_unrecorded=True)
        g.run_finish(p,f,m,allow_unrecorded=True,allow_repeat=True)
        self.assertEqual(m['done_finish'],[f.digest]);self.assertEqual(len(m['drilled_points']),4)

    def test_hold_releases_one_segment_at_a_time(self):
        g=setup();g.raise_z();start=tuple(g.t.p);e=threading.Event();e.set();count=[]
        def update(s):
            count.append(s)
            if len(count)==4:e.clear()
        n=len(g.t.writes);g.hold_jog('X',1,e.is_set,update)
        cmds=[v for v in g.t.writes[n:] if v.startswith(b'$J')]
        self.assertEqual(len(cmds),4);self.assertTrue(all(b'X0.5000' in c for c in cmds))
        self.assertAlmostEqual(g.t.p[0]-start[0],2.0)
        self.assertTrue(g.homed)
        n=len(g.t.writes);g.hold_jog('X',1,e.is_set)
        self.assertFalse(any(v.startswith(b'$J') for v in g.t.writes[n:]))

    def test_hold_course_limit_no_extra_move(self):
        g=setup();g.raise_z();g.t.p[0]=-.5;n=len(g.t.writes)
        g.hold_jog('X',1,lambda:True)
        self.assertFalse(any(v.startswith(b'$J') for v in g.t.writes[n:]))
        self.assertTrue(g.homed)
if __name__=='__main__':unittest.main()
