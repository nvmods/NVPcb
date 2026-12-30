"""Presentation status feed must not create another serial reader or change errors."""
import unittest
from grbl import GRBL, FakeTransport
from controller import Controller, WorkshopFake
from autolevel_core import SafetyError

class StatusObserverTests(unittest.TestCase):
    def test_existing_reports_only(self):
        t=WorkshopFake()
        g=Controller(t)
        g.connect()
        before=len(t.writes)
        reports=[]
        g.on_status=reports.append
        answer=g.status()
        self.assertEqual(t.writes[before:],[b'?'])
        self.assertEqual(reports,[answer])
        self.assertEqual(reports[0]['MPos'],answer['MPos'])

    def test_observer_failure_does_not_change_home_or_serial_traffic(self):
        def fail(s):raise RuntimeError('UI gone')
        a=WorkshopFake();b=WorkshopFake()
        g1=Controller(a);g2=Controller(b)
        g1.connect();g2.connect()
        g2.on_status=fail
        g1.home();g2.home()
        self.assertEqual(a.writes,b.writes)
        self.assertTrue(g2.homed)
        self.assertEqual(g1.offset,g2.offset)
