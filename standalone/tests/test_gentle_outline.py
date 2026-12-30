import copy
import re
import unittest
from test_controller import mapped,SRC
from autolevel_core import SafetyError,parse_program
from controller import Controller
from finishing import load_finish,compile_finish,surface
from fixture_finishes import SKIN_NAME,GENTLE_SKIN_NAME,THROUGH_NAME,KNOWN,OUTLINE
from multipass import reference_points

class GentleOutlineTests(unittest.TestCase):
    def prepared(self):
        g,p,m=mapped(p=parse_program(SRC));f=load_finish(SKIN_NAME)
        x,y,z=reference_points(p,m)[0]
        g.t.p=[x+g.offset[0],y+g.offset[1],z+m['offset'][2]+.8]
        g.zero_new_tool(p,m,finish=f,use_current=True)
        g.measure_edges(p,m)
        m['interrupted']=True
        m['interrupted_job']={'mode':'outline','digest':f.digest}
        return g,p,m

    def test_nominal_passes_and_tabs(self):
        old=load_finish(SKIN_NAME);f=load_finish(GENTLE_SKIN_NAME)
        self.assertTrue(f.skin and f.gentle)
        self.assertEqual(f.max_depth,1.4)
        self.assertEqual(f.points,old.points[:1]*10)
        depths=[];paths=[];zs=[]
        for line in f.lines:
            if line.startswith('G0 X'):
                paths.append([]);zs.append([])
            if line.startswith('G1 Z'):
                self.assertTrue(line.endswith('F10'))
                zs[-1].append(float(re.search(r'Z(-?\d+(?:\.\d+)?)',line).group(1)))
            if line.startswith('G1 X'):
                self.assertTrue(line.endswith('F60'))
                paths[-1].append(line[:-3])
        depths=[z[0] for z in zs]
        self.assertEqual(depths,[-.15,-.3,-.45,-.6,-.75,-.9,-1.05,-1.2,-1.35,-1.4])
        self.assertTrue(all(b-a<=.150001 for a,b in zip([0]+[-z for z in depths],[-z for z in depths])))
        self.assertEqual(len(paths[0]),12)
        self.assertTrue(all(path==paths[0] for path in paths))
        self.assertEqual(zs[-1].count(-1.2),4);self.assertEqual(zs[-2].count(-1.2),4)
        self.assertEqual(zs[-1].count(-1.4),5)

    def test_restart_same_tool_unchanged_map_and_offsets(self):
        g,p,m=self.prepared();f=load_finish(GENTLE_SKIN_NAME);old=copy.deepcopy(m)
        h=Controller(g.t);h.connect();h.home();start=len(h.t.writes)
        recovered=h.recover_outline(p,m,confirmed=True)
        self.assertEqual(m,old)
        self.assertEqual(recovered['offset'],old['offset'])
        self.assertEqual(recovered['edge_map'],old['edge_map'])
        self.assertEqual(recovered['z'],old['z'])
        self.assertEqual(h.tool_digest,f.digest)
        self.assertFalse(h.reference_ok)
        self.assertTrue(all(b in (b'?',b'$#\n',b'$$\n') for b in h.t.writes[start:]))
        self.assertEqual(len(reference_points(p,recovered)),3)
        self.assertTrue(all(OUTLINE[0]+2<=x<=OUTLINE[1]-2 and OUTLINE[2]+2<=y<=OUTLINE[3]-2 for x,y,z in reference_points(p,recovered)))
        with self.assertRaises(SafetyError):h.run_finish(p,f,recovered,allow_unrecorded=True)
        with self.assertRaises(SafetyError):h.prepare_tool(p,recovered,load_finish(SKIN_NAME))
        with self.assertRaises(SafetyError):h.measure_edges(p,recovered)
        with self.assertRaises(SafetyError):h.run_job(p,recovered)
        h.probe_verified=True;start=len(h.t.writes);probes=h.t.probes
        h.recheck_map(p,recovered,'finish')
        self.assertEqual(h.t.probes-probes,6)
        self.assertFalse(any(b.startswith(b'G10') for b in h.t.writes[start:]))
        self.assertEqual(recovered['edge_map'],old['edge_map'])
        self.assertEqual(recovered['offset'],old['offset'])
        txt,stats=compile_finish(f,recovered);surf=surface(f,recovered)
        x=y=None;ds=[]
        for line in txt.splitlines():
            if line.startswith(('G0 X','G1 X','G1 Z')):
                vals={a:float(v) for a,v in re.findall(r'([XYZ])(-?\d+(?:\.\d+)?)',line)}
                x=vals.get('X',x);y=vals.get('Y',y)
                if line.startswith('G1 '):
                    ds.append(surf(x,y)-vals['Z'])
                    self.assertEqual(float(line.split(' F')[-1]),60 if line.startswith('G1 X') else 10)
        self.assertAlmostEqual(max(ds),1.4,places=3)
        h.run_finish(p,f,recovered,dry=True)
        self.assertEqual(recovered['recovery_outline'],f.digest)
        h.run_finish(p,f,recovered,allow_unrecorded=True)
        self.assertTrue(recovered['outline_done'])
        self.assertNotIn('recovery_outline',recovered)
        self.assertEqual(h.t.speed,0)

    def test_refusals(self):
        g,p,m=self.prepared()
        variants=[dict(m,interrupted_job={'mode':'outline','digest':KNOWN[THROUGH_NAME][0]}),
                  dict(m,outline_done=True),dict(m,edge_map=[]),
                  dict(m,offset=[m['offset'][0]+1,*m['offset'][1:]]),
                  dict(m,offset=[*m['offset'][:2],m['offset'][2]+1])]
        for bad in variants:
            with self.assertRaises(SafetyError):g.recover_outline(p,bad,confirmed=True)
        with self.assertRaises(SafetyError):g.recover_outline(p,m,confirmed=False)
        new=g.recover_outline(p,m,confirmed=True,keep_tool=False)
        self.assertIsNone(g.tool_digest)
        self.assertEqual(new['edge_map'],m['edge_map'])

if __name__=='__main__':unittest.main()
