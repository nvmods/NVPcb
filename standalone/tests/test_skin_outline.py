import re
import unittest
from dataclasses import replace
from test_controller import mapped,SRC
from autolevel_core import SafetyError,parse_program
from finishing import load_finish,compile_finish,surface
from fixture_finishes import SKIN_NAME,THROUGH_NAME
from multipass import reference_points

class SkinTests(unittest.TestCase):
    def test_nominal_passes_and_tabs(self):
        f=load_finish(SKIN_NAME)
        self.assertTrue(f.skin)
        self.assertEqual(f.max_depth,1.4)
        self.assertEqual(len(f.points),5)
        first_depths=[];first=False;last=[]
        for line in f.lines:
            if line.startswith('G0 X'):
                first=True;last=[]
            if line.startswith('G1 Z'):
                depth=float(re.search(r'Z(-?\d+(?:\.\d+)?)',line).group(1))
                if first:first_depths.append(depth);first=False
                last.append(depth)
        self.assertEqual(first_depths,[-.3,-.6,-.9,-1.2,-1.4])
        self.assertEqual(last.count(-1.2),4)
        self.assertEqual(last.count(-1.4),5)
        old=load_finish(THROUGH_NAME)
        self.assertEqual(old.max_depth,1.8);self.assertEqual(len(old.points),6)
        self.assertNotEqual(old.digest,f.digest)
    def test_compensated_skin_and_final_state(self):
        g,p,m=mapped(p=parse_program(SRC));f=load_finish(SKIN_NAME)
        with self.assertRaises(SafetyError):compile_finish(f,m)
        x,y,z=reference_points(p,m)[0]
        g.t.p=[x+g.offset[0],y+g.offset[1],z+m['offset'][2]+.8]
        g.zero_new_tool(p,m,finish=f,use_current=True)
        g.measure_edges(p,m)
        self.assertEqual(len(m['edge_map']),22)
        txt,stats=compile_finish(f,m);h=surface(f,m)
        self.assertEqual(stats['max_depth'],1.4)
        x=y=None;ds=[]
        for line in txt.splitlines():
            if line.startswith(('G0 X','G1 X','G1 Z')):
                vals={a:float(v) for a,v in re.findall(r'([XYZ])(-?\d+(?:\.\d+)?)',line)}
                x=vals.get('X',x);y=vals.get('Y',y)
                if line.startswith('G1 '):
                    ds.append(h(x,y)-vals['Z'])
        self.assertTrue(ds);self.assertAlmostEqual(max(ds),1.4,places=3)
        self.assertTrue(all(d<=1.4001 for d in ds))
        self.assertTrue(any(abs(d-1.2)<.0001 for d in ds))
        # A modified skin program is independently rejected if a plunge is too deep.
        bad=replace(f,lines=[l.replace('Z-1.400','Z-1.500') for l in f.lines])
        with self.assertRaisesRegex(SafetyError,'Profondeur de finition'):compile_finish(bad,m)
        g.run_finish(p,f,m,dry=True);self.assertFalse(m.get('outline_done',False))
        g.run_finish(p,f,m,allow_unrecorded=True)
        self.assertTrue(m['outline_done'])
        self.assertIn(f.digest,m['done_finish']);self.assertIsNone(g.live_map)
        self.assertEqual(g.t.speed,0)
        with self.assertRaises(SafetyError):g.prepare_tool(p,m,load_finish(THROUGH_NAME))

if __name__=='__main__':unittest.main()
