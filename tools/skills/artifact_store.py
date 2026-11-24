"""Bounded task-local immutable evidence references. No historical target lookup."""
from copy import deepcopy
from dataclasses import asdict, is_dataclass
import secrets
import threading
from framework.authority_protocol import AuthorityError, identifier, integer, json_copy, number


class TaskArtifactStore:
    def __init__(self, task_id, *, capacity=128):
        self.task_id=identifier(task_id)
        if type(capacity) is not int or not 1<=capacity<=1024:raise ValueError('invalid artifact capacity')
        self.capacity=capacity
        self.lock=threading.RLock()
        self.rows={}

    def put_confirmation(self, evidence):
        if getattr(evidence,'task_id',None)!=self.task_id:raise AuthorityError('EVIDENCE_TASK_MISMATCH')
        first=getattr(evidence,'first_stamp_ns',None);second=getattr(evidence,'second_stamp_ns',None)
        integer(first,'first frame',minimum=1);integer(second,'second frame',minimum=1)
        if first>=second:raise ValueError('two distinct ordered source images required')
        # Confirmation metadata only; original pixels stay in the existing
        # bounded frame cache, not this reference store.
        if not is_dataclass(evidence):raise ValueError('typed confirmation metadata required')
        json_copy(asdict(evidence))
        return self._put('confirmation',evidence)

    def put_departure(self, reference):
        if (not isinstance(reference,dict) or set(reference)!={'task_id','frame','context_ref','pose'}
            or reference.get('task_id')!=self.task_id or reference.get('frame')!='map'):
            raise ValueError('task/context-bound departure required')
        identifier(reference['context_ref'])
        pose=reference['pose']
        if not isinstance(pose,(list,tuple)) or len(pose)!=3:raise ValueError('departure pose required')
        for value in pose:number(value,'departure coordinate',minimum=-100000,maximum=100000)
        return self._put('departure',reference)

    def _put(self,kind,value):
        with self.lock:
            if len(self.rows)>=self.capacity:raise AuthorityError('ARTIFACT_CAPACITY_REACHED')
            ref=secrets.token_hex(16)
            self.rows[ref]=(kind,deepcopy(value))
            return ref

    def get(self,reference,*,kind,task_id):
        identifier(reference)
        with self.lock:
            if task_id!=self.task_id or reference not in self.rows or self.rows[reference][0]!=kind:
                raise AuthorityError('ARTIFACT_REFERENCE_MISMATCH')
            return deepcopy(self.rows[reference][1])
