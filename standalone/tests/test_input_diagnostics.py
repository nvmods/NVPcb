import unittest
from test_controller import mapped,SRC
from autolevel_core import SafetyError,parse_program
from controller import Controller,WorkshopFake
from finishing import load_finish
from fixture_finishes import KNOWN
from multipass import reference_points

class InputTests(unittest.TestCase):
    def controller(self):
        g=Controller(WorkshopFake()); g.connect(); g.home(); return g

    def inject_pin(self,g,pin,condition):
        old=g.t.write
        def tx(b):
            n=old(b)
            if b==b'?' and condition():
                raw=g.t.q.pop()
                g.t.q.append(raw.replace(b'|WCO:',b'|Pn:'+pin.encode('ascii')+b'|WCO:'))
            return n
        g.t.write=tx

    def test_stationary_off_and_on_diagnostic_never_moves(self):
        g=self.controller();n=len(g.t.writes);p=list(g.t.p)
        g.test_inputs(spin=False,duration=.08)
        self.assertNotIn(b'M3 S1000\n',g.t.writes[n:])
        g.test_inputs(spin=True,duration=.08)
        self.assertIn(b'M3 S1000\n',g.t.writes[n:])
        self.assertIn(b'M5\n',g.t.writes[n:])
        self.assertEqual(p,g.t.p);self.assertEqual(g.t.speed,0)
        self.assertFalse(any(b.startswith((b'G0 ',b'G1 ',b'$J',b'G38')) for b in g.t.writes[n:]))
        self.assertTrue(g.homed)

    def test_spin_requires_z_high(self):
        g=self.controller();g.t.p[2]=-5.;n=len(g.t.writes)
        with self.assertRaisesRegex(SafetyError,'Z haut'):g.test_inputs(spin=True,duration=.08)
        self.assertNotIn(b'M3 S1000\n',g.t.writes[n:])

    def test_probe_signal_when_spindle_runs(self):
        g=self.controller();log=[];g.log=log.append;g.probe_verified=True
        self.inject_pin(g,'P',lambda:g.t.speed==1000)
        with self.assertRaisesRegex(SafetyError,'Pn:P.*palpeur Z'):
            g.test_inputs(spin=True,duration=.08)
        self.assertTrue(any('DIAG dernier rapport GRBL' in x and 'Pn:P' in x for x in log))
        self.assertEqual(g.t.speed,0);self.assertFalse(g.homed);self.assertFalse(g.probe_verified)

    def test_xyz_signal_no_bypass_while_machining(self):
        for pin in ('X','Y','Z','P'):
            with self.subTest(pin=pin):
                g,p,m=mapped(p=parse_program(SRC));f=load_finish(list(KNOWN)[0])
                x,y,z=reference_points(p,m)[0]
                g.t.p=[x+g.offset[0],y+g.offset[1],z+m['offset'][2]+.8]
                g.zero_new_tool(p,m,finish=f,use_current=True)
                descent=[0];old=g.t.write
                def tx(b):
                    if b.startswith(b'G1 Z'):descent[0]+=1
                    return old(b)
                g.t.write=tx
                self.inject_pin(g,pin,lambda:descent[0]>=2 and g.t.speed==1000)
                with self.assertRaisesRegex(SafetyError,'Pn:'+pin):
                    g.run_finish(p,f,m,allow_unrecorded=True)
                self.assertEqual(descent[0],2);self.assertEqual(g.t.speed,0)
                self.assertFalse(g.homed);self.assertTrue(m['interrupted'])

    def prepared_drill(self,hard=False):
        t=WorkshopFake();t.settings[21]=int(hard)
        g,p,m=mapped(t=t,p=parse_program(SRC));f=load_finish(list(KNOWN)[0])
        x,y,z=reference_points(p,m)[0]
        g.t.p=[x+g.offset[0],y+g.offset[1],z+m['offset'][2]+.8]
        g.zero_new_tool(p,m,finish=f,use_current=True)
        return g,p,m,f

    def test_one_xy_impulse_during_vertical_drill(self):
        g,p,m,f=self.prepared_drill()
        log=[];g.log=log.append;old=g.t.write;pending=[False];injected=[False]
        def tx(b):
            if b.startswith(b'G1 Z') and not injected[0]:pending[0]=True
            n=old(b)
            if b==b'?' and pending[0]:
                raw=g.t.q.pop();g.t.q.append(raw.replace(b'|WCO:',b'|Pn:X|WCO:'))
                pending[0]=False;injected[0]=True
            return n
        g.t.write=tx
        g.run_finish(p,f,m,allow_unrecorded=True)
        self.assertTrue(injected[0]);self.assertTrue(any('impulsion XY disparue' in x for x in log))
        self.assertNotIn('interrupted',m);self.assertEqual(len(m['drilled_points']),len(f.points))
        self.assertEqual(g.t.speed,0)

    def test_delegation_requires_controller_hard_limits(self):
        g=self.controller()
        with self.assertRaisesRegex(SafetyError,'21=1'):g._job_idle(0,delegate_xyz=True)

    def test_controller_alarm_still_stops_delegated_drilling(self):
        g,p,m,f=self.prepared_drill(hard=True)
        old=g.t.write;descent=[False]
        def tx(b):
            if b.startswith(b'G1 Z'):descent[0]=True
            n=old(b)
            if b==b'?' and descent[0]:
                g.t.q.pop();g.t.line('ALARM:1')
            return n
        g.t.write=tx
        with self.assertRaisesRegex(SafetyError,'ALARM:1'):g.run_finish(p,f,m,allow_unrecorded=True)
        self.assertTrue(m['interrupted']);self.assertFalse(g.homed);self.assertEqual(g.t.speed,0)

    def test_pure_pin_report_delegated_with_hard_limits(self):
        g,p,m,f=self.prepared_drill(hard=True)
        old=g.t.write;pending=[False];injected=[False]
        def tx(b):
            if b.startswith(b'G1 Z') and not injected[0]:pending[0]=True
            n=old(b)
            if b==b'?' and pending[0]:
                raw=g.t.q.pop();g.t.q.append(raw.replace(b'|WCO:',b'|Pn:X|WCO:'))
                pending[0]=False;injected[0]=True
            return n
        g.t.write=tx
        g.run_finish(p,f,m,allow_unrecorded=True)
        self.assertTrue(injected[0]);self.assertNotIn('interrupted',m)
        self.assertEqual(g.t.speed,0)

if __name__=='__main__':unittest.main()
