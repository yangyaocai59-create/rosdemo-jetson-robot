"""Bounded cleanup steps; failures never skip subsequent stop verification.

No ROS imports or motion commands. Callers supply existing stop operations.
"""
import math
import os
import signal
import subprocess

from nav_cancel_identity import cancellation_acknowledged,navigation_terminal
from search_evidence_process import EvidenceWriteJob


def cleanup(steps):
    errors=[]
    for name,operation in steps:
        try:
            operation()
        except Exception as exc:
            errors.append({'step':name,'error':repr(exc)})
    return errors


def terminate_capture(child,signal_group=os.killpg):
    """Only signal the process group created for this capture subprocess."""
    if child is None:return
    if isinstance(child,EvidenceWriteJob):
        child.cancel_and_wait()
        return
    def group_alive():
        try:signal_group(child.pid,0);return True
        except ProcessLookupError:return False
    if child.poll() is not None:
        if group_alive():raise RuntimeError('Capture process group still exists after parent exit')
        return
    try:signal_group(child.pid,signal.SIGTERM)
    except ProcessLookupError:pass
    try:child.wait(timeout=3)
    except subprocess.TimeoutExpired:
        # If the leader exited, never signal a possibly reused process group.
        if child.poll() is not None:raise RuntimeError('Capture group exit unconfirmed')
        try:signal_group(child.pid,signal.SIGKILL)
        except ProcessLookupError:pass
        child.wait(timeout=2)
    if group_alive():raise RuntimeError('Capture process group exit unconfirmed')


def cancel_navigation(handle,spin_until_complete):
    # ROS action terminal statuses: SUCCEEDED, CANCELED, ABORTED.
    if handle is None:return None
    if navigation_terminal(getattr(handle,'status',None)):return handle.status
    future=handle.cancel_goal_async()
    spin_until_complete(future,timeout_sec=2)
    if not future.done():
        if navigation_terminal(getattr(handle,'status',None)):return handle.status
        raise TimeoutError('Navigation cancel response timed out')
    response=future.result()
    if navigation_terminal(getattr(handle,'status',None)):return handle.status
    if not cancellation_acknowledged(response,handle.goal_id):
        # A concurrent supervisor may already have canceled this very goal.
        # Only its own result is evidence; another goal's state or rejection
        # alone never proves that navigation has stopped.
        terminal=handle.get_result_async()
        spin_until_complete(terminal,timeout_sec=3)
        if navigation_terminal(getattr(handle,'status',None)):return handle.status
        if terminal.done():
            result=terminal.result()
            if result is not None and navigation_terminal(getattr(result,'status',None)):return result.status
        raise RuntimeError('Navigation cancel was not accepted for the owned goal and terminal result is unconfirmed')
    # Acceptance alone does not mean the goal finished; await its terminal
    # result. Even that result is not stop proof: collect wheel feedback too.
    terminal=handle.get_result_async()
    spin_until_complete(terminal,timeout_sec=3)
    if not terminal.done():
        if navigation_terminal(getattr(handle,'status',None)):return handle.status
        raise TimeoutError('Navigation terminal result timed out after cancel acceptance')
    result=terminal.result()
    if result is None or not navigation_terminal(getattr(result,'status',None)):raise RuntimeError('Navigation terminal result invalid')
    return result.status


def resolve_pending_navigation(future,submission_uncertain,spin_until_complete):
    """Resolve an in-flight goal submission; a timeout is not a rejection."""
    if submission_uncertain:raise RuntimeError('Navigation goal submission outcome unknown')
    if future is None:return None
    spin_until_complete(future,timeout_sec=3)
    if not future.done():raise TimeoutError('Navigation goal acceptance still pending')
    handle=future.result()
    if handle is None:raise RuntimeError('Navigation goal acceptance response missing')
    if type(getattr(handle,'accepted',None)) is not bool:raise RuntimeError('Navigation goal acceptance response invalid')
    if handle.accepted is False:return None
    return cancel_navigation(handle,spin_until_complete)


def supervisor_pause_evidence(rows,now,pause_ack_time):
    """Require a recent disabled state received after the pause response."""
    numeric=lambda v:type(v) in (int,float) and math.isfinite(v)
    if not numeric(now) or not numeric(pause_ack_time) or not 0<=pause_ack_time<=now:
        return {'verified':False,'reason':'pause_ack_missing'}
    if not isinstance(rows,(list,tuple)) or not rows or not isinstance(rows[-1],dict):
        return {'verified':False,'reason':'state_missing'}
    row=rows[-1];stamp=row.get('elapsed_s')
    if not numeric(stamp) or not pause_ack_time<=stamp<=now:
        return {'verified':False,'reason':'state_not_after_pause_ack'}
    age=now-stamp
    if age>1.5:return {'verified':False,'reason':'state_stale','last_age_s':age}
    if row.get('enabled') is not False:
        return {'verified':False,'reason':'supervisor_not_paused','last_age_s':age}
    return {'verified':True,'reason':'disabled_state_observed','last_age_s':age}


def wheel_stop_evidence(rows,now,not_before):
    """Assess post-cleanup, monotonic receive times, not physical stop itself."""
    numeric=lambda v:type(v) in (int,float) and math.isfinite(v)
    def fail(reason):return {'verified':False,'reason':reason,'sample_count':0,'span_s':0.0}
    if not numeric(now) or not numeric(not_before) or not 0<=not_before<=now:
        return fail('invalid_collection_time')
    if not isinstance(rows,(list,tuple)) or not rows:return fail('no_samples')
    stamps=[];previous=None;last_source=None
    for row in rows:
        if not isinstance(row,dict):return fail('invalid_sample')
        stamp=row.get('elapsed_s')
        if not numeric(stamp) or stamp<0 or stamp>now:return fail('invalid_sample_time')
        if previous is not None and stamp<=previous:return fail('non_monotonic_samples')
        previous=stamp
        if stamp<not_before:continue
        velocity=row.get('velocity');source=row.get('stamp')
        if (not isinstance(velocity,(list,tuple)) or len(velocity)!=4
            or any(not numeric(v) or abs(v)>=1e-6 for v in velocity)
            or not numeric(source) or source<=0):
            stamps=[];last_source=None;continue
        if stamps and (stamp-stamps[-1]>.2 or source<=last_source):
            stamps=[]
        stamps.append(stamp)
        last_source=source
    if not stamps:return fail('no_post_cleanup_zero_samples')
    span=stamps[-1]-stamps[0]
    result={'verified':False,'sample_count':len(stamps),'span_s':span,'last_age_s':now-stamps[-1]}
    if now-stamps[-1]>=.5:result['reason']='latest_sample_stale'
    elif len(stamps)<4 or span<.5:result['reason']='insufficient_continuous_samples'
    else:result.update(verified=True,reason='continuous_zero_observed')
    return result
