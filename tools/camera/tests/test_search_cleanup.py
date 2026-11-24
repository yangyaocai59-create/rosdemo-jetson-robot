import subprocess
import sys
import unittest
import signal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from search_cleanup import cleanup,terminate_capture,cancel_navigation,resolve_pending_navigation,wheel_stop_evidence,supervisor_pause_evidence


def matching_cancel(handle):
    handle.goal_id=SimpleNamespace(uuid=list(range(1,17)))
    return SimpleNamespace(return_code=0,goals_canceling=[SimpleNamespace(goal_id=handle.goal_id)])


class SearchCleanup(unittest.TestCase):
    def test_pause_needs_ack_and_recent_disabled_state_after_ack(self):
        rows=[{'elapsed_s':10.5,'enabled':False}]
        self.assertTrue(supervisor_pause_evidence(rows,10.6,10.2)['verified'])
        for bad_rows,now,ack in (
            (rows,10.6,None),([],10.6,10.2),
            ([{'elapsed_s':10.1,'enabled':False}],10.6,10.2),
            ([{'elapsed_s':10.5,'enabled':True}],10.6,10.2),
            ([{'elapsed_s':10.5,'enabled':0}],10.6,10.2),
            (rows,12.1,10.2),([{'elapsed_s':11.,'enabled':False}],10.6,10.2)):
            self.assertFalse(supervisor_pause_evidence(bad_rows,now,ack)['verified'])

    def test_malformed_acceptance_cannot_release_pending_goal(self):
        for accepted in (None, 0, 1, '', 'false'):
            with self.subTest(accepted=accepted):
                future=Mock();future.done.return_value=True
                handle=SimpleNamespace(accepted=accepted);future.result.return_value=handle
                collect=Mock()
                errors=cleanup([('pending',lambda:resolve_pending_navigation(future,False,Mock())),('stop',collect)])
                self.assertEqual([e['step'] for e in errors],['pending'])
                collect.assert_called_once()

    def test_numeric_lookalike_terminal_does_not_prove_cleanup(self):
        for status in (4.0, 5.0, 6.0, '4', True, None):
            with self.subTest(status=status):
                handle=Mock(status=status)
                cancel=handle.cancel_goal_async.return_value;cancel.done.return_value=True
                cancel.result.return_value=matching_cancel(handle)
                terminal=handle.get_result_async.return_value;terminal.done.return_value=True
                terminal.result.return_value=SimpleNamespace(status=status)
                with self.assertRaisesRegex(RuntimeError,'terminal result invalid'):
                    cancel_navigation(handle,Mock())

    def test_pending_acceptance_is_not_treated_as_rejection(self):
        future=Mock();future.done.return_value=False
        collect=Mock()
        errors=cleanup([('pending',lambda:resolve_pending_navigation(future,False,Mock())),('stop',collect)])
        self.assertEqual([e['step'] for e in errors],['pending']);collect.assert_called_once()
        with self.assertRaises(RuntimeError):resolve_pending_navigation(None,True,Mock())

    def test_late_accepted_goal_is_cancelled_and_terminal_checked(self):
        future=Mock();future.done.return_value=True
        handle=Mock(accepted=True,status=2);future.result.return_value=handle
        cancel=handle.cancel_goal_async.return_value;cancel.done.return_value=True
        cancel.result.return_value=matching_cancel(handle)
        terminal=handle.get_result_async.return_value;terminal.done.return_value=True;terminal.result.return_value=Mock(status=5)
        self.assertEqual(resolve_pending_navigation(future,False,Mock()),5)
        handle.cancel_goal_async.assert_called_once()
        handle.accepted=False;handle.cancel_goal_async.reset_mock()
        self.assertIsNone(resolve_pending_navigation(future,False,Mock()))
        handle.cancel_goal_async.assert_not_called()

    def test_cancel_timeout_still_collects_stop_feedback(self):
        handle=Mock(status=2)
        handle.cancel_goal_async.return_value.done.return_value=False
        collect=Mock();spin=Mock()
        errors=cleanup([('cancel_navigation',lambda:cancel_navigation(handle,spin)),('stop_feedback',collect)])
        self.assertEqual([e['step'] for e in errors],['cancel_navigation'])
        collect.assert_called_once()
        self.assertEqual(spin.call_args.kwargs,{'timeout_sec':2})

    def test_cancel_timeout_allows_only_owned_handle_terminal_race(self):
        handle=Mock(status=2)
        handle.cancel_goal_async.return_value.done.return_value=False
        def finish_own_goal(*args,**kwargs):
            handle.status=6
        # No cancel reply arrived, but this very handle reached ABORTED while
        # waiting. That is a terminal result, not a wheel-stop confirmation.
        self.assertEqual(cancel_navigation(handle,finish_own_goal),6)
        self.assertFalse(wheel_stop_evidence([],100.,99.)['verified'])

    def test_cancel_response_without_owned_uuid_is_not_a_receipt(self):
        handle=Mock(status=2,goal_id=None)
        cancel=handle.cancel_goal_async.return_value
        cancel.done.return_value=True
        cancel.result.return_value=SimpleNamespace(return_code=0,goals_canceling=[])
        handle.get_result_async.return_value.done.return_value=False
        collect=Mock()
        errors=cleanup([('cancel_navigation',lambda:cancel_navigation(handle,Mock())),
                        ('stop_feedback',collect)])
        self.assertEqual([error['step'] for error in errors],['cancel_navigation'])
        collect.assert_called_once()

    def test_cancel_rejection_and_finished_goal_race(self):
        handle=Mock(status=2);spin=Mock()
        future=handle.cancel_goal_async.return_value
        future.done.return_value=True
        future.result.return_value=Mock(return_code=1,goals_canceling=[])
        with self.assertRaises(RuntimeError):cancel_navigation(handle,spin)
        spin.side_effect=lambda *a,**kw:setattr(handle,'status',4)
        cancel_navigation(handle,spin) # Goal completed while cancellation was pending.
        handle.cancel_goal_async.reset_mock()
        cancel_navigation(handle,spin)
        handle.cancel_goal_async.assert_not_called()

    def test_cancel_rejection_requires_same_goal_terminal_result(self):
        handle=Mock(status=2)
        cancel=handle.cancel_goal_async.return_value
        cancel.done.return_value=True
        cancel.result.return_value=Mock(return_code=1,goals_canceling=[])
        terminal=handle.get_result_async.return_value
        terminal.done.return_value=True
        terminal.result.return_value=Mock(status=5)
        self.assertEqual(cancel_navigation(handle,Mock()),5)
        terminal.done.return_value=False
        with self.assertRaisesRegex(RuntimeError,'terminal result is unconfirmed'):
            cancel_navigation(handle,Mock())
        terminal.done.return_value=True
        terminal.result.return_value=Mock(status=2)
        with self.assertRaisesRegex(RuntimeError,'terminal result is unconfirmed'):
            cancel_navigation(handle,Mock())

    def test_cancel_acceptance_is_separate_from_stop_proof(self):
        handle=Mock(status=2)
        future=handle.cancel_goal_async.return_value
        future.done.return_value=True
        future.result.return_value=matching_cancel(handle)
        terminal=handle.get_result_async.return_value
        terminal.done.return_value=True
        terminal.result.return_value=Mock(status=5)
        cancel_navigation(handle,Mock())
        self.assertFalse(wheel_stop_evidence([],100.,99.)['verified'])

    def test_accepted_cancel_without_terminal_is_not_complete(self):
        handle=Mock(status=2)
        future=handle.cancel_goal_async.return_value
        future.done.return_value=True
        future.result.return_value=matching_cancel(handle)
        handle.get_result_async.return_value.done.return_value=False
        collect=Mock()
        errors=cleanup([('cancel_navigation',lambda:cancel_navigation(handle,Mock())),('stop_feedback',collect)])
        self.assertEqual([x['step'] for x in errors],['cancel_navigation'])
        self.assertIn('terminal result timed out',errors[0]['error'])
        collect.assert_called_once()

    def test_terminal_result_after_cancel_must_have_valid_status(self):
        handle=Mock(status=2)
        future=handle.cancel_goal_async.return_value;future.done.return_value=True
        future.result.return_value=matching_cancel(handle)
        terminal=handle.get_result_async.return_value;terminal.done.return_value=True
        terminal.result.return_value=Mock(status=2)
        with self.assertRaises(RuntimeError):cancel_navigation(handle,Mock())

    def test_other_goal_receipt_never_substitutes_for_owned_goal_terminal(self):
        handle=Mock(status=2)
        matching_cancel(handle)
        other=SimpleNamespace(uuid=list(range(2,18)))
        response=SimpleNamespace(return_code=0,goals_canceling=[SimpleNamespace(goal_id=other)])
        future=handle.cancel_goal_async.return_value
        future.done.return_value=True;future.result.return_value=response
        terminal=handle.get_result_async.return_value
        terminal.done.return_value=False
        with self.assertRaisesRegex(RuntimeError,'owned goal.*terminal result is unconfirmed'):
            cancel_navigation(handle,Mock())
        # A concurrent completion of this handle is valid even if the server's
        # cancel response names another goal; it is still not wheel-stop proof.
        terminal.done.return_value=True;terminal.result.return_value=Mock(status=4)
        self.assertEqual(cancel_navigation(handle,Mock()),4)
        self.assertFalse(wheel_stop_evidence([],100.,99.)['verified'])

    def test_pause_and_capture_failures_do_not_skip_stop_feedback(self):
        events=[]
        def fail():
            raise RuntimeError('pause unavailable')
        child=Mock()
        child.poll.return_value=None
        child.wait.side_effect=subprocess.TimeoutExpired('capture',3)
        errors=cleanup([
            ('heartbeat',lambda:events.append('heartbeat_disabled')),
            ('pause',fail),
            ('capture',lambda:terminate_capture(child,lambda pid,sig:None)),
            ('stop_feedback',lambda:events.append('stop_checked')),
        ])
        self.assertEqual(events,['heartbeat_disabled','stop_checked'])
        self.assertEqual([e['step'] for e in errors],['pause','capture'])
        self.assertEqual(child.wait.call_count,2)

    def test_child_exit_race_is_reaped(self):
        child=Mock();child.poll.return_value=None
        def gone(*_):raise ProcessLookupError()
        self.assertEqual(cleanup([('capture',lambda:terminate_capture(child,gone))]),[])
        child.wait.assert_called_once_with(timeout=3)

    def test_already_finished_child_is_not_signalled(self):
        child=Mock();child.poll.return_value=0
        def gone(*_):raise ProcessLookupError()
        terminate_capture(child,gone);child.terminate.assert_not_called()
        terminate_capture(None)

    def test_exited_parent_with_lingering_group_is_not_treated_as_clean(self):
        child=Mock();child.poll.return_value=0
        signals=[]
        def group(pid,sig):signals.append(sig)
        with self.assertRaises(RuntimeError):terminate_capture(child,group)
        self.assertEqual(signals,[0])

    def test_capture_only_signals_its_owned_group(self):
        child=Mock(pid=12345);child.poll.return_value=None
        signals=[]
        def group(pid,sig):
            self.assertEqual(pid,12345);signals.append(sig)
            if sig==0:raise ProcessLookupError()
        terminate_capture(child,group)
        self.assertEqual(signals,[signal.SIGTERM,0])

    def test_real_owned_capture_stub_exits_without_ros(self):
        child=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)'],start_new_session=True)
        try:
            terminate_capture(child)
            self.assertIsNotNone(child.poll())
        finally:
            if child.poll() is None:child.kill();child.wait(timeout=2)

    def test_stop_needs_continuous_post_cleanup_finite_four_wheel_feedback(self):
        rows=[{'elapsed_s':t,'stamp':t,'velocity':[0.,0.,0.,0.]} for t in (10.,10.15,10.3,10.45,10.6)]
        self.assertTrue(wheel_stop_evidence(rows,10.65,10.)['verified'])
        self.assertFalse(wheel_stop_evidence(rows[-1:],10.65,10.)['verified'])
        self.assertFalse(wheel_stop_evidence(rows,11.1,10.)['verified'])
        self.assertFalse(wheel_stop_evidence(rows,10.65,10.5)['verified'])
        self.assertFalse(wheel_stop_evidence([],10.65,10.)['verified'])
        for change in ({'elapsed_s':11.},{'elapsed_s':10.3},
                       {'stamp':10.45},{'stamp':0},{'stamp':float('nan')},
                       {'velocity':[0,0,0,float('nan')]},{'velocity':[0,0,0,True]},
                       {'velocity':[0,0,0,.01]},{'velocity':[0,0,0]}):
            with self.subTest(change=change):
                altered=[dict(row) for row in rows];altered[-1].update(change)
                self.assertFalse(wheel_stop_evidence(altered,10.65,10.)['verified'])
        sparse=[{'elapsed_s':t,'stamp':t,'velocity':[0,0,0,0]} for t in (10.,10.3,10.45,10.6)]
        self.assertFalse(wheel_stop_evidence(sparse,10.65,10.)['verified'])
        self.assertFalse(wheel_stop_evidence(rows,10.65,None)['verified'])

    def test_stop_can_recover_only_after_new_continuous_samples(self):
        rows=[{'elapsed_s':t,'stamp':t,'velocity':[0,0,0,0]} for t in (10.,10.15,10.3,10.45,10.6)]
        rows[1]['velocity']=[0,.01,0,0]
        self.assertFalse(wheel_stop_evidence(rows,10.65,10.)['verified'])
        rows.extend({'elapsed_s':t,'stamp':t,'velocity':[0,0,0,0]} for t in (10.75,10.9))
        self.assertTrue(wheel_stop_evidence(rows,10.95,10.)['verified'])


if __name__=='__main__':unittest.main()
