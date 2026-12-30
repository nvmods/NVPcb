import unittest
from test_controller import mapped,SRC
from autolevel_core import parse_program,SafetyError
from controller import MapCheckError,FINISH_TOL
from finishing import load_finish
from fixture_finishes import KNOWN
from multipass import reference_points

class ProfileTests(unittest.TestCase):
    def mapped(self):
        return mapped(p=parse_program(SRC))

    def local_drift(self,g,p,m,delta,unstable=False):
        """Actual simulated PCB deflection at the second measured reference.
        The real controller still sees genuine PRB positions, not forged results.
        """
        node=reference_points(p,m)[1]
        old=g._probe_at;count=[0]
        def probe(start,distance,feed):
            if abs(start[0]-g.offset[0]-node[0])<.02 and abs(start[1]-g.offset[1]-node[1])<.02:
                count[0]+=1
                orig=g.t.board_offset
                g.t.board_offset=(*orig[:2],orig[2]+(delta if not unstable or count[0]%2 else 0))
                try:return old(start,distance,feed)
                finally:g.t.board_offset=orig
            return old(start,distance,feed)
        g._probe_at=probe
        return count

    def mount(self,g,p,m,f):
        x,y,z=reference_points(p,m)[0]
        g.t.board_offset=(*g.t.board_offset[:2],g.t.board_offset[2]+.2)
        g.t.p=[x+g.offset[0],y+g.offset[1],z+m['offset'][2]+.2+.8]
        # deliberately rely on the original test from initial mapping
        self.assertTrue(g.probe_verified)
        return g.zero_new_tool(p,m,finish=f,use_current=True)

    def test_user_18_micron_drift_accepted_for_drill(self):
        g,p,m=self.mapped();f=load_finish(list(KNOWN)[0]);count=self.local_drift(g,p,m,-.018)
        self.mount(g,p,m,f)
        self.assertEqual(count[0],2);self.assertEqual(g.reference_profile,'finish')
        self.assertTrue(g.reference_ok);self.assertTrue(g.homed)
        g.run_finish(p,f,m,allow_unrecorded=True)
        self.assertTrue(g.probe_verified)
        self.assertFalse(g.reference_ok)

    def test_18_micron_drift_refused_for_engraving_without_reset(self):
        g,p,m=self.mapped();count=self.local_drift(g,p,m,-.018)
        n=len(g.t.writes);old=tuple(g.offset);before=g.t.probes
        with self.assertRaises(MapCheckError):g.recheck_map(p,m)
        self.assertTrue(g.homed);self.assertTrue(g.probe_verified)
        self.assertEqual(g.t.probes-before,2*len(reference_points(p,m)))
        self.assertFalse(g.reference_ok);self.assertIsNone(g.live_map)
        self.assertEqual(g.offset,old)
        self.assertNotIn(b'\x18',g.t.writes[n:]);self.assertEqual(g.t.speed,0)
        self.assertGreaterEqual(g.t.p[2]-g.offset[2],2.-1e-6)

    def test_larger_drift_finish_refused_without_reset(self):
        g,p,m=self.mapped();f=load_finish(list(KNOWN)[0]);self.local_drift(g,p,m,-.055)
        with self.assertRaises(MapCheckError):self.mount(g,p,m,f)
        self.assertTrue(g.homed)
        self.assertFalse(g.reference_ok)
        self.assertEqual(g.tool_digest,f.digest)
        self.assertNotIn(b'M3 S1000\n',g.t.writes)

    def test_unstable_contact_requires_fresh_clip_test(self):
        g,p,m=self.mapped();f=load_finish(list(KNOWN)[0]);self.local_drift(g,p,m,-.018,unstable=True)
        with self.assertRaises(MapCheckError):self.mount(g,p,m,f)
        self.assertTrue(g.homed)
        self.assertFalse(g.probe_verified);self.assertFalse(g.reference_ok)

    def test_finish_profile_cannot_authorize_engraving(self):
        g,p,m=self.mapped();f=load_finish(list(KNOWN)[0]);self.mount(g,p,m,f)
        # Even with an engraving identity erroneously set, the profile guard holds.
        g.tool_digest='isolation'
        with self.assertRaises(SafetyError):g.run_job(p,m)
        self.assertNotIn(b'M3 S1000\n',g.t.writes)

    def test_clip_test_reused_across_jobs_and_normal_home(self):
        g,p,m=self.mapped()
        self.assertTrue(g.probe_verified)
        g.run_job(p,m)
        self.assertTrue(g.probe_verified)
        g.prepare_tool(p,m,load_finish(list(KNOWN)[0]))
        self.assertTrue(g.probe_verified)
        g.cancel_tool();self.assertTrue(g.probe_verified)
        g.home();self.assertTrue(g.probe_verified)
        g.emergency();self.assertFalse(g.probe_verified)

    def test_real_probe_alarm_still_forces_homing(self):
        g,p,m=self.mapped()
        g.t.fail_at=g.t.probes+1
        with self.assertRaises(SafetyError):g.recheck_map(p,m)
        self.assertFalse(g.homed);self.assertFalse(g.probe_verified)
        self.assertIn(b'\x18',g.t.writes)
if __name__=='__main__':unittest.main()
