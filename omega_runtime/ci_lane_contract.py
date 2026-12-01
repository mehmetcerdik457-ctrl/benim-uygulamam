import hashlib
import tempfile
import unittest
from pathlib import Path
from omega_runtime.lanes import LaneCoordinator, Lane, Unavailable

class LaneTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'jobs.sqlite3'
        self.coordinator=LaneCoordinator(self.path,'fixture-owner')
        self.addCleanup(lambda:self.coordinator.close())

    def submit(self, idem='fixture-1', text='public fixture'):
        return self.coordinator.submit('fixture-owner',Lane.CODE_EXECUTION,idem,text)

    def test_approval_and_review(self):
        c=self.coordinator
        task=self.submit()
        self.assertEqual(task['status'],'WAITING_APPROVAL')
        self.assertIsNone(c.run_one('fixture-owner'))
        c.approve('fixture-owner',task['id'])
        result=c.run_one('fixture-owner')
        self.assertEqual(result['id'],task['id'])
        self.assertEqual(result['sha256'],hashlib.sha256(b'public fixture').hexdigest())
        self.assertTrue(result['review']['accepted'])
        self.assertFalse(result['independent_acceptance'])
        self.assertTrue(c.worker.verify())

    def test_wrong_principal(self):
        c=self.coordinator
        task=self.submit()
        for op,args in [(c.submit,('intruder',Lane.CODE_EXECUTION,'other','fixture')),(c.approve,('intruder',task['id'])),(c.run_one,('intruder',))]:
            with self.assertRaises(PermissionError): op(*args)
        self.assertIsNone(c.run_one('fixture-owner'))

    def test_unavailable_and_inspector_not_dispatchable(self):
        for lane in (Lane.DEEP_RESEARCH,Lane.INSPECTOR_AUDIT):
            with self.assertRaises(Unavailable): self.coordinator.submit('fixture-owner',lane,'other','fixture')
        self.assertIsNone(self.coordinator.run_one('fixture-owner'))

    def test_idempotency_and_cancellation(self):
        a=self.submit()
        self.assertEqual(a['id'],self.submit()['id'])
        with self.assertRaises(ValueError): self.submit(text='different')
        self.coordinator.cancel('fixture-owner',a['id'])
        self.assertIsNone(self.coordinator.run_one('fixture-owner'))

    def test_reopen_persists_job_and_audit(self):
        a=self.submit()
        self.coordinator.approve('fixture-owner',a['id'])
        self.coordinator.close()
        self.coordinator=LaneCoordinator(self.path,'fixture-owner')
        self.assertTrue(self.coordinator.run_one('fixture-owner')['review']['accepted'])
        self.assertTrue(self.coordinator.worker.verify())

    def test_audit_tampering_denies_next_execution(self):
        a=self.submit(); self.coordinator.approve('fixture-owner',a['id']); self.coordinator.run_one('fixture-owner')
        self.coordinator.queue.db.execute("UPDATE atomic_audit_events SET event_hash='bad'")
        b=self.submit('fixture-2'); self.coordinator.approve('fixture-owner',b['id'])
        with self.assertRaises(RuntimeError): self.coordinator.run_one('fixture-owner')
        self.assertEqual(self.coordinator.queue.status_for_owner(b['id'],'fixture-owner')['status'],'READY')

if __name__=='__main__': unittest.main()
