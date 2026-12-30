import unittest
from test_controller import mapped,SRC
from autolevel_core import SafetyError,parse_program
from controller import MapCheckError,EDGE_DRIFT_TOL,TOL
from finishing import load_finish,compile_finish
from fixture_finishes import SKIN_NAME
from multipass import reference_points

class EdgeClosureTests(unittest.TestCase):
    def mounted(self):
        g,p,m=mapped(p=parse_program(SRC))
        f=load_finish(SKIN_NAME)
        x,y,z=reference_points(p,m)[0]
        g.t.p=[x+g.offset[0],y+g.offset[1],z+m['offset'][2]+.8]
        g.zero_new_tool(p,m,finish=f,use_current=True)
        return g,p,m,f

    def change_final_contact(self,g,delta):
        # Alter the actual simulated copper location on the final probe only.
        old=g._probe_at
        n=[0]
        def probe(start,distance,feed):
            n[0]+=1
            orig=g.t.board_offset
            if n[0]==23:g.t.board_offset=(*orig[:2],orig[2]+delta)
            try:return old(start,distance,feed)
            finally:g.t.board_offset=orig
        g._probe_at=probe

    def test_18_micron_closure_accepted(self):
        self.assertEqual(TOL,.010)
        self.assertEqual(EDGE_DRIFT_TOL,.050)
        g,p,m,f=self.mounted()
        self.change_final_contact(g,-.018)
        progress=[];n=g.t.probes
        g.measure_edges(p,m,lambda a,b:progress.append((a,b)))
        self.assertEqual(g.t.probes-n,23)
        self.assertEqual(progress[-2:],[(22,23),(23,23)])
        self.assertEqual(len(m['edge_map']),22)
        self.assertTrue(g.reference_ok)
        self.assertEqual(compile_finish(f,m)[1]['max_depth'],1.4)

    def test_60_micron_closure_refused_without_reset(self):
        g,p,m,f=self.mounted()
        old=tuple(g.offset);n=len(g.t.writes)
        self.change_final_contact(g,-.060)
        with self.assertRaisesRegex(MapCheckError,'0.060'):
            g.measure_edges(p,m)
        self.assertTrue(g.homed);self.assertTrue(g.probe_verified)
        self.assertEqual(g.offset,old)
        self.assertFalse(g.reference_ok);self.assertFalse(g.z_ready)
        self.assertIsNone(g.live_map);self.assertNotIn('edge_map',m)
        self.assertEqual(g.t.speed,0)
        self.assertAlmostEqual(g.t.p[2]-g.offset[2],max(m['top'],max(v for row in m['z'] for v in row)+2),places=3)
        self.assertNotIn(b'\x18',g.t.writes[n:])
        self.assertEqual(g.tool_digest,f.digest)
        with self.assertRaises(SafetyError):compile_finish(f,m)

    def test_final_probe_alarm_still_stops(self):
        g,p,m,f=self.mounted()
        g.t.fail_at=g.t.probes+23
        with self.assertRaisesRegex(SafetyError,'ALARM:5'):
            g.measure_edges(p,m)
        self.assertFalse(g.homed)
        self.assertNotIn('edge_map',m)
        self.assertIn(b'\x18',g.t.writes)

if __name__=='__main__':unittest.main()
