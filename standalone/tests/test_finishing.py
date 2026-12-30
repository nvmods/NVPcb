import copy
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from test_controller import mapped,SRC
from autolevel_core import parse_program,SafetyError
from finishing import load_finish,compile_finish,edge_nodes,covers
from fixture_finishes import KNOWN,SKIN_NAME,GENTLE_SKIN_NAME,OUTLINE
from multipass import reference_points,at_depth

class FinishTests(unittest.TestCase):
    def test_complete_sequence(self):
        g,p,m=mapped(p=parse_program(SRC))
        g.run_job(p,m);n=g.t.probes
        self.assertAlmostEqual(m['last_depth'],.03)
        with self.assertRaises(SafetyError):g.run_job(p,m,depth=.04)
        g.probe_verified=True;g.recheck_map(p,m)
        self.assertLessEqual(g.t.probes-n,6)
        g.run_job(p,m,depth=.04);self.assertAlmostEqual(m['last_depth'],.04)
        out=load_finish(list(KNOWN)[3])
        self.assertFalse(covers(m,OUTLINE))
        with self.assertRaises(SafetyError):compile_finish(out,m)
        # Re-reference Z after a simulated change of tool length (+0.30 mm).
        for i,name in enumerate(n for n in KNOWN if n not in (SKIN_NAME,GENTLE_SKIN_NAME)):
            f=load_finish(name)
            old=tuple(g.offset);g.prepare_tool(p,m,f)
            x,y,z=g.tool_pending[2]
            g.t.board_offset=(*g.t.board_offset[:2],g.t.board_offset[2]+.3)
            target=old[2]+z+.3+.8
            while g.t.p[2]-target>5:g.jog('Z',-5)
            g.jog('Z',target-g.t.p[2]);g.probe_verified=True
            g.zero_new_tool(p,m)
            self.assertAlmostEqual(g.offset[2]-old[2],.3,places=3)
            self.assertEqual(g.offset[:2],old[:2])
            if f.mode=='outline':
                n=g.t.probes;g.measure_edges(p,m)
                self.assertEqual(g.t.probes-n,23)
                self.assertEqual(len(m['edge_map']),22)
                self.assertEqual(len(m['drilled_points']),66)
            text,st=compile_finish(f,m)
            self.assertIn('M3 S1000',text)
            g.run_finish(p,f,m,dry=True);self.assertEqual(g.t.speed,0)
            g.run_finish(p,f,m);self.assertEqual(g.t.speed,0)
            with self.assertRaises(SafetyError):g.run_finish(p,f,m)
        self.assertTrue(m['outline_done'])
        self.assertEqual(len(m['done_finish']),4)
        self.assertIsNone(g.live_map)

    def test_changed_xy_rejected(self):
        g,p,m=mapped(p=parse_program(SRC));g.run_job(p,m)
        m['offset'][0]+=1
        with self.assertRaises(SafetyError):g.prepare_tool(p,m,load_finish(list(KNOWN)[0]))
    def test_interrupted_rejected(self):
        g,p,m=mapped(p=parse_program(SRC));m['interrupted']=True
        with self.assertRaises(SafetyError):g.prepare_tool(p,m,load_finish(list(KNOWN)[0]))
    def test_full_area(self):
        from test_controller import setup
        g=setup();g.zero_z();p=parse_program(SRC)
        m=g.scan_program(p,(OUTLINE,9,9,2,-1,15))
        self.assertTrue(covers(m,OUTLINE))
        f=load_finish(list(KNOWN)[3]);txt,st=compile_finish(f,m)
        self.assertGreater(len(txt),10000)
        self.assertEqual(len(reference_points(p,m)),3)

if __name__=='__main__':unittest.main()
