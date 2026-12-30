import copy
import unittest
from test_controller import mapped,SRC
from autolevel_core import parse_program,SafetyError
from controller import Controller
from finishing import load_finish
from fixture_finishes import KNOWN
from multipass import reference_points

class RecoveryTests(unittest.TestCase):
    def mapped(self):
        return mapped(p=parse_program(SRC))
    def mount(self,g,p,m,f):
        x,y,z=reference_points(p,m)[0]
        g.t.p=[x+g.offset[0],y+g.offset[1],z+m['offset'][2]+.8]
        g.probe_verified=True
        return g.zero_new_tool(p,m,finish=f,use_current=True)
    def test_error3_on_third_descent_and_recovery(self):
        g,p,m=self.mapped();f=load_finish(list(KNOWN)[0]);self.mount(g,p,m,f)
        log=[];g.log=log.append;raw_write=g.t.write;n=[0]
        def fail(b):
            if b.startswith(b'G1 Z'):
                n[0]+=1
                if n[0]==3:
                    g.t.writes.append(b);g.t.line('error:3');return len(b)
            return raw_write(b)
        g.t.write=fail
        with self.assertRaisesRegex(SafetyError,'error:3 ; attente OK de G1 Z'):
            g.run_finish(p,f,m,allow_unrecorded=True)
        self.assertEqual(n[0],3);self.assertFalse(g.homed);self.assertEqual(g.t.speed,0)
        self.assertTrue(m['interrupted']);self.assertEqual(m['interrupted_job'],{'mode':'drill','digest':f.digest})
        self.assertTrue(any('DIAG dernier état' in line for line in log))
        self.assertEqual(g.t.writes[-2:],[b'!',b'\x18'])
        # Restore transport, reconnect as in the actual app, and home.
        g.t.write=raw_write
        h=Controller(g.t);h.connect();h.home();start=len(h.t.writes)
        recovered=h.recover_drill(p,m,f,confirmed=True)
        self.assertTrue(m['interrupted'])
        self.assertNotIn('interrupted',recovered)
        self.assertEqual(recovered['recovery_drill'],f.digest)
        self.assertEqual(recovered['z'],m['z'])
        self.assertTrue(all(b in (b'?',b'$#\n',b'$$\n') for b in h.t.writes[start:]))
        self.assertFalse(h.reference_ok)
        with self.assertRaises(SafetyError):h.run_finish(p,f,recovered,allow_unrecorded=True)
        with self.assertRaises(SafetyError):h.prepare_tool(p,recovered,load_finish(list(KNOWN)[1]))
        with self.assertRaises(SafetyError):h.run_job(p,recovered)
        self.mount(h,p,recovered,f)
        h.run_finish(p,f,recovered,dry=True);self.assertEqual(recovered['recovery_drill'],f.digest)
        h.run_finish(p,f,recovered,allow_unrecorded=True)
        self.assertNotIn('recovery_drill',recovered)
        self.assertNotIn('interrupted_job',recovered)
        self.assertIn(f.digest,recovered['done_finish'])
        self.assertEqual(len(recovered['drilled_points']),32)
    def test_legacy_requires_confirmation_and_known_first_operation(self):
        g,p,m=self.mapped();m['interrupted']=True;f=load_finish(list(KNOWN)[0])
        for confirm,legacy,tool in [(False,True,f),(True,False,f),(True,True,load_finish(list(KNOWN)[1]))]:
            with self.assertRaises(SafetyError):g.recover_drill(p,m,tool,confirmed=confirm,legacy_first_hole=legacy)
        candidate=g.recover_drill(p,m,f,confirmed=True,legacy_first_hole=True)
        self.assertEqual(candidate['recovery_drill'],f.digest)
        self.assertTrue(m['interrupted'])
    def test_outline_or_isolation_interruption_refused(self):
        g,p,m=self.mapped();m['interrupted']=True;f=load_finish(list(KNOWN)[0])
        for mode in ('outline','isolation'):
            m['interrupted_job']={'mode':mode,'digest':f.digest}
            with self.assertRaises(SafetyError):g.recover_drill(p,m,f,confirmed=True,legacy_first_hole=True)
        m.pop('interrupted_job');m['outline_done']=True
        with self.assertRaises(SafetyError):g.recover_drill(p,m,f,confirmed=True,legacy_first_hole=True)
    def test_changed_origin_recovery_refused(self):
        g,p,m=self.mapped();m['interrupted']=True;m['offset'][0]+=1
        with self.assertRaises(SafetyError):g.recover_drill(p,m,load_finish(list(KNOWN)[0]),confirmed=True,legacy_first_hole=True)
    def test_unexpected_ack_during_status(self):
        g,p,m=self.mapped();g.t.line('ok')
        with self.assertRaisesRegex(SafetyError,'Acquittement série inattendu'):g.status()

if __name__=='__main__':unittest.main()
