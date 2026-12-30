"""Automatic reference at homing height, retaining the existing map."""
import copy
import re
import unittest
from test_controller import mapped, SRC
from autolevel_core import SafetyError, parse_program, MARGIN
from finishing import load_finish
from fixture_finishes import KNOWN
from controller import tool_search_window
from multipass import reference_points

class TopReferenceTests(unittest.TestCase):
    def setup_mapped(self, delta=0.0, idx=1, interrupted=False):
        g,p,m=mapped(p=parse_program(SRC))
        f=load_finish(list(KNOWN)[idx])
        if interrupted:
            m['interrupted']=True
            m['interrupted_job']={'mode':'drill','digest':f.digest}
        old=tuple(g.offset)
        g.home()
        if interrupted:
            m=g.recover_drill(p,m,f,confirmed=True)
        g.t.board_offset=(*g.t.board_offset[:2],g.t.board_offset[2]+delta)
        g.prepare_tool(p,m,f)
        g.probe_verified=True # explicit continuity test simulated as already passed
        return g,p,m,f,old

    def test_longer_and_shorter_tool_from_home(self):
        for delta in (-2.0,2.0):
            with self.subTest(delta=delta):
                g,p,m,f,old=self.setup_mapped(delta)
                grid=copy.deepcopy(m['z'])
                start=len(g.t.writes);probes=g.t.probes
                self.assertAlmostEqual(g.t.p[2],-g.settings[27])
                g.zero_new_tool(p,m,3,10,finish=f,from_top=True)
                cmds=g.t.writes[start:]
                motion=[w for w in cmds if w.startswith((b'G0 ',b'G38.2 ',b'G1 '))]
                self.assertTrue(motion[0].startswith(b'G0 Z'))
                self.assertTrue(motion[1].startswith(b'G38.2 '))
                # 1 search, 3 precise contacts, 6 recheck contacts.
                self.assertEqual(g.t.probes-probes,10)
                searches=[w for w in cmds if w.startswith(b"G38.2 ")]
                self.assertIn(b"F70.0000",searches[0])
                self.assertTrue(all(b"F10.0000" in w for w in searches[1:]))
                self.assertAlmostEqual(g.offset[2]-old[2],delta,places=3)
                self.assertEqual(g.offset[:2],old[:2])
                self.assertEqual(m['z'],grid)
                self.assertTrue(g.reference_ok)
                self.assertEqual(g.tool_digest,f.digest)
                self.assertEqual(g.t.speed,0)
                self.assertFalse(any(re.match(rb'\$\d+=',w) for w in cmds))
                self.assertFalse(any(w.startswith(b'M3') for w in cmds))

    def test_call_from_lower_point_raises_before_probe(self):
        g,p,m,f,old=self.setup_mapped(.5)
        g.t.p[2]=-10
        start=len(g.t.writes)
        g.zero_new_tool(p,m,3,10,finish=f,from_top=True)
        motion=[w for w in g.t.writes[start:] if w.startswith((b'G0 ',b'G38.2 '))]
        self.assertEqual(motion[0],('G0 Z{:.4f}\n'.format(-g.settings[27]-old[2])).encode())
        self.assertTrue(motion[1].startswith(b'G38.2 '))

    def test_no_contact_inside_window_invalidates_no_offset_write(self):
        g,p,m,f,old=self.setup_mapped(-4.)
        before=copy.deepcopy(m);start=len(g.t.writes)
        with self.assertRaisesRegex(SafetyError,'ALARM:5'):
            g.zero_new_tool(p,m,3,10,finish=f,from_top=True)
        cmds=g.t.writes[start:]
        self.assertFalse(any(w.startswith(b'G10') for w in cmds))
        self.assertFalse(g.reference_ok);self.assertFalse(g.homed)
        self.assertEqual(g.offset,old);self.assertEqual(m,before)
        self.assertEqual(g.t.speed,0)
        self.assertEqual(cmds[-2:],[b'!',b'\x18'])

    def test_refuses_missing_continuity_or_wrong_xy(self):
        g,p,m,f,old=self.setup_mapped()
        g.probe_verified=False
        n=g.t.probes
        with self.assertRaises(SafetyError):g.zero_new_tool(p,m,3,10,finish=f,from_top=True)
        g.probe_verified=True;g.t.p[0]+=2
        with self.assertRaisesRegex(SafetyError,'hors des points'):g.zero_new_tool(p,m,3,10,finish=f,from_top=True)
        self.assertEqual(g.t.probes,n)

    def test_refuses_active_pin_before_motion(self):
        g,p,m,f,old=self.setup_mapped()
        g.t.manual=True;n=len(g.t.writes)
        with self.assertRaisesRegex(SafetyError,'palpeur Z'):
            g.zero_new_tool(p,m,3,10,finish=f,from_top=True)
        self.assertFalse(any(w.startswith((b'G0 ',b'G38.2 ')) for w in g.t.writes[n:]))
        self.assertFalse(g.probe_verified)

    def test_recover_drill_then_replay_entire_file(self):
        g,p,m,f,old=self.setup_mapped(.5,interrupted=True)
        self.assertEqual(m['recovery_drill'],f.digest)
        g.zero_new_tool(p,m,3,10,finish=f,from_top=True)
        self.assertTrue(g.reference_ok)
        g.run_finish(p,f,m,dry=True)
        self.assertEqual(m['recovery_drill'],f.digest)
        g.run_finish(p,f,m,allow_unrecorded=True)
        self.assertEqual(len(m['drilled_points']),30)
        self.assertNotIn('recovery_drill',m)
        self.assertIn(f.digest,m['done_finish'])

    def test_extended_measured_margin_for_shorter_tool(self):
        g,p,m,f,old=self.setup_mapped(-7.)
        g.zero_new_tool(p,m,9,10,finish=f,from_top=True,search_feed=40)
        self.assertAlmostEqual(g.offset[2]-old[2],-7.,places=3)
        self.assertTrue(g.reference_ok)

    def test_extended_margin_clamped_to_travel(self):
        g,p,m,f,old=self.setup_mapped()
        n=len(g.t.writes);logs=[];g.log=logs.append
        g.zero_new_tool(p,m,12,10,finish=f,from_top=True)
        search=next(w for w in g.t.writes[n:] if w.startswith(b'G38.2 '))
        z=float(re.search(rb'Z(-?\d+\.\d+)',search)[1])+old[2]
        self.assertAlmostEqual(z,-g.travel[2]+MARGIN+.05,places=3)
        self.assertTrue(g.reference_ok)
        self.assertTrue(any('automatiquement limitée' in l for l in logs))

    def test_same_requested_margin_after_shorter_tool(self):
        g,p,m,f,old=self.setup_mapped(-7.)
        g.zero_new_tool(p,m,10,10,finish=f,from_top=True)
        first=tuple(g.offset);self.assertAlmostEqual(first[2]-old[2],-7.,places=3)
        g.prepare_tool(p,m,f)
        g.zero_new_tool(p,m,10,10,finish=f,from_top=True)
        self.assertEqual(first,g.offset)
        self.assertTrue(g.reference_ok)

    def test_search_window_keeps_smaller_requested_margin(self):
        self.assertEqual(tool_search_window(-23,2,30),(-25,2))
        bottom,margin=tool_search_window(-25.65,10,30)
        self.assertAlmostEqual(bottom,-29.75)
        self.assertAlmostEqual(margin,4.1)
        with self.assertRaisesRegex(SafetyError,'moins de 0,5'):
            tool_search_window(-29.5,10,30)

    def test_reject_excess_search_feed(self):
        g,p,m,f,old=self.setup_mapped()
        n=len(g.t.writes)
        with self.assertRaisesRegex(SafetyError,'Avance première recherche'):
            g.zero_new_tool(p,m,3,10,finish=f,from_top=True,search_feed=150)
        self.assertEqual(len(g.t.writes),n)

    def test_coarse_hit_excluded_from_precise_reference(self):
        g,p,m,f,old=self.setup_mapped()
        raw=g.t.write
        def coarse_displacement(b):
            if b.startswith(b'G38.2 ') and b'F70.0000' in b:
                # Coarse contact 0.03 mm away from the actual fine reference.
                board=g.t.board_offset
                g.t.board_offset=(*board[:2],board[2]+.03)
                try:return raw(b)
                finally:g.t.board_offset=board
            return raw(b)
        g.t.write=coarse_displacement
        g.zero_new_tool(p,m,3,10,finish=f,from_top=True)
        self.assertAlmostEqual(g.offset[2],old[2],places=3)
        self.assertTrue(g.reference_ok)

    def test_false_early_coarse_hit_not_used_for_g54(self):
        g,p,m,f,old=self.setup_mapped()
        raw=g.t.write;n=len(g.t.writes)
        def false_hit(b):
            if b.startswith(b'G38.2 ') and b'F70.0000' in b:
                board=g.t.board_offset
                g.t.board_offset=(*board[:2],board[2]+.3)
                try:return raw(b)
                finally:g.t.board_offset=board
            return raw(b)
        g.t.write=false_hit
        with self.assertRaisesRegex(SafetyError,'ALARM:5'):
            g.zero_new_tool(p,m,3,10,finish=f,from_top=True)
        self.assertFalse(any(w.startswith(b'G10') for w in g.t.writes[n:]))
        self.assertEqual(g.offset,old)
        self.assertFalse(g.reference_ok)

    def test_stop_after_coarse_contact_uses_stop_not_precision_tolerance(self):
        for feed,overshoot in ((70,.12),(100,.20)):
            with self.subTest(feed=feed):
                g,p,m,f,old=self.setup_mapped()
                raw=g.t.write;log=[]
                g.log=log.append
                def coast(b):
                    result=raw(b)
                    if b.startswith(b'G38.2 ') and ('F{:.4f}'.format(feed)).encode() in b:
                        # PRB is captured at contact; the following MPos reports the
                        # stop after deceleration, not the trigger position.
                        g.t.p[2]-=overshoot
                    return result
                g.t.write=coast
                g.zero_new_tool(p,m,3,10,finish=f,from_top=True,search_feed=feed)
                self.assertAlmostEqual(g.offset[2],old[2],places=3)
                self.assertTrue(g.reference_ok)
                self.assertTrue(any('Contact recherche' in line and ('delta Z{:+.4f}'.format(-overshoot)) in line for line in log))

    def test_large_coarse_overshoot_is_not_treated_as_tool_reference(self):
        g,p,m,f,old=self.setup_mapped()
        raw=g.t.write;n=len(g.t.writes)
        def coast(b):
            result=raw(b)
            if b.startswith(b'G38.2 ') and b'F70.0000' in b:g.t.p[2]-=.40
            return result
        g.t.write=coast
        with self.assertRaisesRegex(SafetyError,'Écart Z après recherche'):
            g.zero_new_tool(p,m,3,10,finish=f,from_top=True)
        self.assertFalse(any(w.startswith(b'G10') for w in g.t.writes[n:]))
        self.assertEqual(g.offset,old)
        self.assertFalse(g.reference_ok)

    def test_precision_keeps_original_stop_tolerance(self):
        g,p,m,f,old=self.setup_mapped()
        raw=g.t.write;n=len(g.t.writes)
        def coast(b):
            result=raw(b)
            if b.startswith(b'G38.2 ') and b'F10.0000' in b:g.t.p[2]-=.08
            return result
        g.t.write=coast
        with self.assertRaisesRegex(SafetyError,'contact précis'):
            g.zero_new_tool(p,m,3,10,finish=f,from_top=True)
        self.assertFalse(any(w.startswith(b'G10') for w in g.t.writes[n:]))
        self.assertFalse(g.reference_ok)
        self.assertEqual(g.offset,old)

    def test_limit_pin_after_coarse_contact_remains_fatal(self):
        g,p,m,f,old=self.setup_mapped()
        status=g.status;n=len(g.t.writes)
        def status_with_limit(*a,**kw):
            s=status(*a,**kw)
            if g.t.pin:s['pins']='PX'
            return s
        g.status=status_with_limit
        with self.assertRaisesRegex(SafetyError,'fin de course X'):
            g.zero_new_tool(p,m,3,10,finish=f,from_top=True)
        self.assertFalse(any(w.startswith(b'G10') for w in g.t.writes[n:]))
        self.assertFalse(g.reference_ok)
        self.assertEqual(g.offset,old)

    def test_short_repeat_failure_does_not_set_g54(self):
        g,p,m,f,old=self.setup_mapped()
        g.t.fail_at=g.t.probes+2;n=len(g.t.writes)
        with self.assertRaisesRegex(SafetyError,'ALARM:5'):
            g.zero_new_tool(p,m,3,10,finish=f,from_top=True)
        self.assertEqual(g.offset,old)
        self.assertFalse(any(w.startswith(b'G10') for w in g.t.writes[n:]))
        self.assertFalse(g.reference_ok)
        self.assertFalse(g.homed)

if __name__=='__main__':unittest.main()
