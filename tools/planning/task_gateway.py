"""Confirmed proposal -> existing Manager request, trusted injection only.

No model can supply confirmation, request identity, execution callback or motion
permission. An uncertain submit is retained and queried, never auto reissued.
"""
import copy
import threading
import time
from framework.authority_protocol import AuthorityError, digest, identifier, json_copy
from framework.readiness_receipt import ReadinessReceipts
from framework.schema_v1 import validate_legacy_task_request
from planning.contracts import confirmation_check


class ConfirmedTaskGateway:
    def __init__(self, *, service_generation, current_context, readiness_binding,
                 submit, query_request, clock=time.monotonic, capacity=1024):
        self.context=current_context
        self.binding=readiness_binding
        self.submit=submit
        self.query=query_request
        self.clock=clock
        self.receipts=ReadinessReceipts(service_generation,clock=clock,capacity=capacity)
        self.lock=threading.RLock()
        self.requests={}
        self.capacity=capacity

    def prepare(self, proposal, *, fresh_ready):
        checked=confirmation_check(proposal,self.context(),proposal.get('plan_digest'),now=self.clock())
        if not checked['valid']:raise AuthorityError('PROPOSAL_INVALID_OR_STALE')
        plan=proposal['plan']
        if plan['action'] not in ('find_object','map_room'):
            # Status/cancel use dedicated existing controls, not a model motion plan.
            raise AuthorityError('PROPOSAL_REQUIRES_DEDICATED_CONTROL')
        binding=json_copy(dict(self.binding(),plan_digest=proposal['plan_digest']))
        return self.receipts.issue(binding,ready=fresh_ready)

    def confirm(self, proposal, receipt_id):
        checked=confirmation_check(proposal,self.context(),proposal.get('plan_digest'),now=self.clock())
        if not checked['valid']:raise AuthorityError('PROPOSAL_INVALID_OR_STALE')
        binding=json_copy(dict(self.binding(),plan_digest=proposal['plan_digest']))
        self.receipts.confirm(receipt_id,binding)

    def dispatch(self,proposal,receipt_id,request_id,*,new_map_confirmed=False):
        identifier(request_id)
        fingerprint=digest(proposal)
        with self.lock:
            if request_id in self.requests:
                row=self.requests[request_id]
                if row['fingerprint']!=fingerprint or row['receipt_id']!=receipt_id:
                    raise AuthorityError('REQUEST_PAYLOAD_CONFLICT')
                return copy.deepcopy(row['receipt'])
            if len(self.requests)>=self.capacity:raise AuthorityError('PROPOSAL_REQUEST_CAPACITY')
            checked=confirmation_check(proposal,self.context(),proposal.get('plan_digest'),now=self.clock())
            if not checked['valid']:raise AuthorityError('PROPOSAL_INVALID_OR_STALE')
            plan=proposal['plan'];action=plan['action']
            if action not in ('find_object','map_room'):raise AuthorityError('UNSUPPORTED_PROPOSAL_ACTION')
            payload=dict(task=action,request_id=request_id,allow_motion=True)
            if action=='find_object':payload['target']=plan['target']
            if action=='map_room':
                if new_map_confirmed is not True:raise AuthorityError('NEW_MAP_CONFIRMATION_REQUIRED')
                payload.update(new_map_confirmed=True,mapping={'mode':'room'})
            validate_legacy_task_request(payload)
            binding=json_copy(dict(self.binding(),plan_digest=proposal['plan_digest']))
            self.receipts.consume(request_id,receipt_id,binding)
            self.requests[request_id]=dict(fingerprint=fingerprint,receipt_id=receipt_id,
                receipt=dict(request_id=request_id,state='SUBMISSION_UNKNOWN',motion_authorized=False))
        # No lock across possibly blocking Manager/HTTP; in-flight repeats see
        # SUBMISSION_UNKNOWN and cannot submit again.
        try: response=self.submit(payload)
        except Exception:
            return self.inspect(request_id)
        with self.lock:
            if not isinstance(response,dict) or not isinstance(response.get('id'),str):
                return copy.deepcopy(self.requests[request_id]['receipt'])
            self.requests[request_id]['receipt']=dict(request_id=request_id,state='ACCEPTED',
                                                       task_id=response['id'],motion_authorized=False)
            return copy.deepcopy(self.requests[request_id]['receipt'])

    def inspect(self,request_id):
        with self.lock:
            if request_id not in self.requests:raise AuthorityError('REQUEST_UNKNOWN')
            return copy.deepcopy(self.requests[request_id]['receipt'])

    def reconcile(self,request_id):
        self.inspect(request_id)
        response=self.query(request_id)
        with self.lock:
            if isinstance(response,dict) and isinstance(response.get('id'),str):
                self.requests[request_id]['receipt']=dict(request_id=request_id,state='ACCEPTED',task_id=response['id'],motion_authorized=False)
            return copy.deepcopy(self.requests[request_id]['receipt'])
