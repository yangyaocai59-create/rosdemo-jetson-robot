"""Typed production call journal on the existing ROS-owning thread.

No new executor, ROS client, thread, motion authorization or resource cleanup.
The existing caller enforces deadlines/cancellation. This first migration step
exposes uniform identities while preserving the synchronous spin ownership.
"""
from dataclasses import asdict
import secrets
import threading
from framework.authority_protocol import AuthorityError,identifier,json_copy
from skills.contracts import SkillRequest,SkillResult


class SynchronousSearchContracts:
    def __init__(self,existing,*,task_id,target,context_ref,policy_digest,check_context,
                 record,timeout_s=600.,capacity=1024):
        if type(capacity) is not int or not 1<=capacity<=2048:raise ValueError('invalid journal capacity')
        self.existing=existing
        self.task_id=identifier(task_id);self.target=target
        self.context_ref=identifier(context_ref);self.policy_digest=identifier(policy_digest)
        self.check_context,self.record=check_context,record
        self.timeout=timeout_s;self.capacity=capacity
        self.thread_id=threading.get_ident();self.stack=[];self.rows=[];self.references={}

    def _invoke(self,skill,arguments,action,*,flags=None):
        if threading.get_ident()!=self.thread_id:
            raise AuthorityError('SYNCHRONOUS_SKILL_THREAD_MISMATCH')
        if len(self.rows)>=self.capacity:raise AuthorityError('SKILL_JOURNAL_CAPACITY')
        request=SkillRequest.create(task_id=self.task_id,invocation_id=secrets.token_hex(16),
            skill=skill,arguments=arguments,context_ref=self.context_ref,
            policy_digest=self.policy_digest,timeout_s=self.timeout)
        self.check_context()
        row=dict(request=asdict(request),parent_invocation_id=self.stack[-1] if self.stack else None,
                 execution_mode='existing_ros_owner_thread',deadline_enforcement='existing_executor',
                 motion_authorized=False,result=None,options=json_copy(flags or {}))
        self.rows.append(row)
        self.record('skill_invocation_started',json_copy(row))
        self.stack.append(request.invocation_id)
        try:
            value=action()
            self.check_context()
            outcome='SUCCEEDED'
            reason=None
            if skill=='observe_target' and value is None:outcome='NOT_FOUND'
            elif skill=='navigate_to' and value is False:outcome,reason='PARTIAL','NAVIGATION_INTERRUPTED'
            elif skill=='save_visual_evidence' and getattr(value,'photo',None) is None:
                outcome,reason='FAILED','CAPTURE_FAILED'
            stopped=value.get('stopped_verified') if skill=='stop_and_verify' and isinstance(value,dict) else None
            row['result']=asdict(SkillResult(self.task_id,request.invocation_id,'TERMINAL',outcome,
                                           reason_code=reason,stopped_verified=stopped))
            self.record('skill_invocation_finished',json_copy(row))
            return value
        except BaseException:
            # Keep the original error/cleanup owner. Logging must not replace
            # KeyboardInterrupt, safety failures or cancellation exceptions.
            row['result']=asdict(SkillResult(self.task_id,request.invocation_id,'FINALIZING','UNKNOWN',
                                           reason_code='EXISTING_SKILL_INTERRUPTED'))
            try:self.record('skill_invocation_interrupted',json_copy(row))
            except Exception:pass
            raise
        finally:self.stack.pop()

    def _pose(self,pose):
        if not isinstance(pose,(tuple,list)) or len(pose)!=3:raise ValueError('planar pose required')
        return dict(frame='map',x=pose[0],y=pose[1],yaw=pose[2])

    def navigate_to(self,pose,*,watch_candidates=False):
        if type(watch_candidates) is not bool:raise ValueError('boolean observation option required')
        return self._invoke('navigate_to',self._pose(pose),
            lambda:self.existing.navigate_to(list(pose),watch_candidates=watch_candidates),
            flags={'watch_candidates':watch_candidates})

    def observe_target(self):
        return self._invoke('observe_target',{'target':self.target},self.existing.observe_target)

    def save_visual_evidence(self,evidence):
        if getattr(evidence,'task_id',None)!=self.task_id or getattr(evidence,'target_class',None)!=self.target:
            raise AuthorityError('EVIDENCE_TASK_MISMATCH')
        key=(evidence.first_stamp_ns,evidence.second_stamp_ns)
        # Reference only; pinned pixels and evidence validation stay with the
        # existing VisualEvidenceSkill. No extra depth/centering gate is added.
        if key not in self.references:self.references[key]=secrets.token_hex(16)
        return self._invoke('save_visual_evidence',{'confirmation_ref':self.references[key]},
                            lambda:self.existing.save_visual_evidence(evidence))

    def return_to_departure(self,pose):
        self._pose(pose)
        reference=secrets.token_hex(16)
        return self._invoke('return_to_departure',{'departure_ref':reference},
                            lambda:self.existing.return_to_departure(list(pose)))

    def stop_and_verify(self):
        return self._invoke('stop_and_verify',{},self.existing.stop_and_verify)

    def summary(self):
        return dict(schema_version=1,execution_mode='existing_ros_owner_thread',
                    calls=[json_copy(row) for row in self.rows[-32:]],call_count=len(self.rows),
                    summary_truncated=len(self.rows)>32,
                    independent_authority=False,cleanup_owned_by='existing_executor',
                    loaded_epoch_assurance='caller_supplied_context_reference')
