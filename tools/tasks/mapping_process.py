"""One original Popen owner; process cleanup is never wheel-stop evidence.

Only the mapping adapter's original start_new_session child belongs here.
Once a leader is reaped/exited, do not signal its possibly reused numeric
PGID. A remaining group is UNKNOWN and must keep task ownership reserved.
"""
import os
import signal
import subprocess
from framework.authority_protocol import number


def finish_mapping_child(process,*,interrupt_timeout_s=12.,terminate_timeout_s=5.,
                         killpg=os.killpg,getpgid=os.getpgid):
    number(interrupt_timeout_s,'mapping interrupt wait',minimum=.001,maximum=30)
    number(terminate_timeout_s,'mapping terminate wait',minimum=.001,maximum=30)
    result=dict(schema_version=1,scope='registered_mapping_launch_group_only',
        created=process is not None,leader_exited=None,process_group_gone=None,
        cleanup_verified=False,signals_sent=[],reason_code=None,stopped_verified=None)
    if process is None:
        result['cleanup_verified']=True
        return result
    pid=getattr(process,'pid',None)
    if type(pid) is not int or pid<=1:
        result['reason_code']='MAPPING_PROCESS_IDENTITY_UNVERIFIED'
        return result
    def group_gone():
        try:killpg(pid,0)
        except ProcessLookupError:return True
        except OSError:return None
        return False
    try:
        for sig,budget in ((signal.SIGINT,interrupt_timeout_s),(signal.SIGTERM,terminate_timeout_s)):
            if process.poll() is not None:break
            if getpgid(pid)!=pid:
                result['reason_code']='MAPPING_PROCESS_IDENTITY_UNVERIFIED'
                return result
            # No wait/poll between identity check and signal: the dedicated
            # owner has not reaped this live child and its PID cannot be reused.
            killpg(pid,sig);result['signals_sent'].append(int(sig))
            try:process.wait(timeout=budget)
            except subprocess.TimeoutExpired:continue
        result['leader_exited']=process.poll() is not None
        result['process_group_gone']=group_gone()
        result['cleanup_verified']=result['leader_exited'] is True and result['process_group_gone'] is True
        if not result['cleanup_verified']:result['reason_code']='MAPPING_PROCESS_GROUP_UNRESOLVED'
    except (OSError,subprocess.SubprocessError):
        result['reason_code']='MAPPING_PROCESS_CLEANUP_UNCONFIRMED'
        result['leader_exited']=process.poll() is not None
        result['process_group_gone']=group_gone()
    return result
