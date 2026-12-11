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


    def test_batch_step_budget_leaves_remaining_approved_task_ready(self):
        c=self.coordinator
        tasks=[self.submit('budget-'+str(i)) for i in range(3)]
        for task in tasks: c.approve('fixture-owner',task['id'])
        report=c.run_batch('fixture-owner',max_steps=2,max_seconds=10)
        self.assertEqual(report['reason'],'STEP_BUDGET')
        self.assertEqual(len(report['results']),2)
        self.assertEqual(len({r['id'] for r in report['results']}),2)
        self.assertFalse(report['independent_acceptance'])
        remaining=set(t['id'] for t in tasks)-set(r['id'] for r in report['results'])
        self.assertEqual(len(remaining),1)
        self.assertEqual(c.queue.status_for_owner(remaining.pop(),'fixture-owner')['status'],'READY')
        self.assertTrue(c.worker.verify())

    def test_zero_time_budget_never_dispatches(self):
        c=self.coordinator
        task=self.submit()
        c.approve('fixture-owner',task['id'])
        report=c.run_batch('fixture-owner',max_steps=2,max_seconds=0)
        self.assertEqual(report['reason'],'TIME_BUDGET')
        self.assertEqual(report['results'],[])
        self.assertEqual(c.queue.status_for_owner(task['id'],'fixture-owner')['status'],'READY')

    def test_stop_latch_and_wrong_principal(self):
        c=self.coordinator
        task=self.submit()
        c.approve('fixture-owner',task['id'])
        with self.assertRaises(PermissionError): c.request_stop('intruder')
        with self.assertRaises(PermissionError): c.run_batch('intruder',max_steps=1,max_seconds=1)
        c.request_stop('fixture-owner')
        self.assertIsNone(c.run_one('fixture-owner'))
        report=c.run_batch('fixture-owner',max_steps=2,max_seconds=10)
        self.assertEqual(report['reason'],'STOP_REQUESTED')
        self.assertEqual(report['results'],[])
        self.assertEqual(c.queue.status_for_owner(task['id'],'fixture-owner')['status'],'READY')

    def test_empty_and_invalid_budget(self):
        c=self.coordinator
        self.assertEqual(c.run_batch('fixture-owner',max_steps=1,max_seconds=1)['reason'],'QUEUE_EMPTY')
        for steps,seconds in [(0,1),(33,1),(True,1),(1,-1),(1,float('nan')),(1,31)]:
            with self.assertRaises(ValueError): c.run_batch('fixture-owner',max_steps=steps,max_seconds=seconds)

    def test_elapsed_budget_stops_before_next_dispatch(self):
        from unittest.mock import patch
        c=self.coordinator
        tasks=[self.submit('elapsed-'+str(i)) for i in range(2)]
        for task in tasks: c.approve('fixture-owner',task['id'])
        # Patch only the clock boundary; the actual worker and SQLite queue run.
        with patch('omega_runtime.lanes.time.monotonic',side_effect=[100.0,100.0,102.0]):
            report=c.run_batch('fixture-owner',max_steps=2,max_seconds=1)
        self.assertEqual(report['reason'],'TIME_BUDGET')
        self.assertEqual(len(report['results']),1)
        remaining=next(t['id'] for t in tasks if t['id']!=report['results'][0]['id'])
        self.assertEqual(c.queue.status_for_owner(remaining,'fixture-owner')['status'],'READY')


    def test_stop_survives_coordinator_restart(self):
        c=self.coordinator
        task=self.submit()
        c.approve('fixture-owner',task['id'])
        c.request_stop('fixture-owner')
        c.close()
        self.coordinator=LaneCoordinator(self.path,'fixture-owner')
        c=self.coordinator
        self.assertIsNone(c.run_one('fixture-owner'))
        report=c.run_batch('fixture-owner',max_steps=2,max_seconds=10)
        self.assertEqual(report['reason'],'STOP_REQUESTED')
        self.assertEqual(report['results'],[])
        self.assertEqual(c.queue.status_for_owner(task['id'],'fixture-owner')['status'],'READY')
        self.assertTrue(c.worker.verify())

    def test_stop_is_seen_by_already_open_second_coordinator(self):
        c=self.coordinator
        task=self.submit()
        c.approve('fixture-owner',task['id'])
        other=LaneCoordinator(self.path,'fixture-owner')
        self.addCleanup(other.close)
        c.request_stop('fixture-owner')
        self.assertIsNone(other.run_one('fixture-owner'))
        self.assertEqual(other.run_batch('fixture-owner',max_steps=1,max_seconds=1)['reason'],'STOP_REQUESTED')
        self.assertEqual(other.queue.status_for_owner(task['id'],'fixture-owner')['status'],'READY')

    def test_empty_database_control_stays_bound_to_original_owner(self):
        self.coordinator.request_stop('fixture-owner')
        self.coordinator.close()
        with self.assertRaises(PermissionError):
            other=LaneCoordinator(self.path,'different-owner')
            other.close()
        self.coordinator=LaneCoordinator(self.path,'fixture-owner')
        self.assertEqual(self.coordinator.run_batch('fixture-owner',max_steps=1,max_seconds=1)['reason'],'STOP_REQUESTED')


    def test_stop_committed_between_precheck_and_worker_transaction(self):
        from unittest.mock import patch
        c=self.coordinator
        task=self.submit()
        c.approve('fixture-owner',task['id'])
        other=LaneCoordinator(self.path,'fixture-owner')
        self.addCleanup(other.close)
        process_one=c.worker.process_one
        def interleave():
            other.request_stop('fixture-owner')
            return process_one()
        with patch.object(c.worker,'process_one',side_effect=interleave):
            self.assertIsNone(c.run_one('fixture-owner'))
        self.assertEqual(c.queue.status_for_owner(task['id'],'fixture-owner')['status'],'READY')
        self.assertTrue(c.worker.verify())

    def test_external_pause_release_cannot_clear_durable_stop(self):
        paused=[True]
        self.coordinator.close()
        self.coordinator=LaneCoordinator(self.path,'fixture-owner',stop_requested=lambda:paused[0])
        c=self.coordinator
        job=self.submit()
        c.approve('fixture-owner',job['id'])
        self.assertIsNone(c.run_one('fixture-owner'))
        c.request_stop('fixture-owner')
        paused[0]=False
        self.assertIsNone(c.run_one('fixture-owner'))
        self.assertEqual(c.queue.status_for_owner(job['id'],'fixture-owner')['status'],'READY')


    def test_plan_change_before_worker_transaction_cannot_commit_job(self):
        from unittest.mock import patch
        c=self.coordinator
        task=self.submit()
        c.approve('fixture-owner',task['id'])
        other=LaneCoordinator(self.path,'fixture-owner')
        self.addCleanup(other.close)
        original=c.worker.process_one
        def interleave():
            other.queue._tx(lambda: other.queue.db.execute(
                "UPDATE job_plans SET plan_json=? WHERE job_id=?",
                ('{"operation":"sha256_text","expected_sha256":"'+'0'*64+'"}',task['id'])))
            return original()
        with patch.object(c.worker,'process_one',side_effect=interleave):
            with self.assertRaises(ValueError):
                c.run_one('fixture-owner')
        self.assertEqual(c.queue.status_for_owner(task['id'],'fixture-owner')['status'],'READY')
        self.assertEqual(c.queue.status_for_owner(task['id'],'fixture-owner')['attempts'],0)
        self.assertIsNone(c.queue.db.execute(
            "SELECT seq FROM atomic_audit_events WHERE job_id=?",(task['id'],)).fetchone())
        self.assertTrue(c.worker.verify())

    def test_two_connections_complete_40_approved_jobs_once(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        c=self.coordinator
        jobs=[self.submit('concurrent-'+str(i), 'public fixture '+str(i)) for i in range(40)]
        for job in jobs:
            c.approve('fixture-owner',job['id'])
        other=LaneCoordinator(self.path,'fixture-owner')
        self.addCleanup(other.close)
        barrier=Barrier(2,timeout=5)
        def dispatch(coordinator):
            barrier.wait()
            return coordinator.run_batch('fixture-owner',max_steps=32,max_seconds=30)
        with ThreadPoolExecutor(max_workers=2) as pool:
            one=pool.submit(dispatch,c)
            two=pool.submit(dispatch,other)
            results=one.result(timeout=40)['results']+two.result(timeout=40)['results']
        self.assertEqual(len(results),40)
        self.assertEqual({r['id'] for r in results},{j['id'] for j in jobs})
        self.assertTrue(all(r['review']['accepted'] for r in results))
        for i,job in enumerate(jobs):
            self.assertEqual(c.queue.status_for_owner(job['id'],'fixture-owner')['attempts'],1)
            self.assertEqual(c.describe('fixture-owner',job['id'])['audit_event']['status'],'DONE')
            self.assertEqual(next(r['sha256'] for r in results if r['id']==job['id']),
                             hashlib.sha256(('public fixture '+str(i)).encode()).hexdigest())
        self.assertTrue(c.worker.verify())
        self.assertEqual(c.queue.db.execute('SELECT COUNT(*) FROM atomic_audit_events').fetchone()[0],40)

if __name__=='__main__': unittest.main()
