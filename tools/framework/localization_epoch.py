"""Controlled localization changes. Cooperative adapters, no implicit ROS proof."""
import copy
import secrets
import threading
from framework.authority_protocol import AuthorityError, digest, identifier, json_copy


class LocalizationContextAuthority:
    def __init__(self, boot_id, *, revoke):
        self.boot_id = identifier(boot_id)
        self.generation = secrets.token_hex(16)
        self.revoke = revoke
        self.lock = threading.RLock()
        self.seq = 0
        self.state = 'INVALID'
        self.context = None
        self.pending = None
        self.reason = 'NOT_INITIALIZED'
        self.mapping_ticket = None
        self.mapping_retired = None
        self.mapping_startup = None
        self.mapping_invalidation_lock = threading.Lock()

    def current(self):
        with self.lock:
            return dict(state=self.state, reason_code=self.reason, authority_generation=self.generation,
                        epoch_seq=self.seq, context=copy.deepcopy(self.context))

    def require(self, context_id):
        with self.lock:
            if self.state != 'READY' or self.context is None or context_id != self.context['context_id']:
                raise AuthorityError('LOCALIZATION_EPOCH_CHANGED')
            return copy.deepcopy(self.context)

    def begin_change(self, operation):
        if operation not in ('load_map', 'initial_pose', 'reset', 'publisher_replaced', 'mode_change', 'clock_reset','initialize_mapping'):
            raise ValueError('unsupported localization operation')
        with self.lock:
            if self.pending is not None:
                raise AuthorityError('LOCALIZATION_CHANGE_BUSY')
            previous = copy.deepcopy(self.context)
            self.seq += 1
            ticket = dict(change_id=secrets.token_hex(16), epoch_seq=self.seq, operation=operation)
            self.pending = ticket
            self.mapping_ticket = copy.deepcopy(ticket) if operation=='initialize_mapping' else None
            self.mapping_retired = None
            self.mapping_startup = None
            self.state, self.reason = 'INVALIDATING', operation
        # Invalidate under the lock before a potentially blocking revoke callback.
        try:
            self.revoke(previous)
        except BaseException:
            with self.lock:
                self.state, self.reason = 'FAULT', 'AUTHORITY_REVOKE_UNCONFIRMED'
            raise
        with self.lock:
            self._ticket(ticket)
            if self.state != 'INVALIDATING':
                raise AuthorityError('LOCALIZATION_REVOCATION_SUPERSEDED')
            self.state = 'WAITING_STOP'
            return copy.deepcopy(ticket)

    def _ticket(self, ticket):
        if ticket != self.pending or self.pending is None:
            raise AuthorityError('LOCALIZATION_CHANGE_IDENTITY_MISMATCH')

    def apply(self, ticket, *, stopped_verified, producer_quiescent, operation):
        with self.lock:
            self._ticket(ticket)
            if self.state != 'WAITING_STOP' or stopped_verified is not True or producer_quiescent is not True:
                raise AuthorityError('LOCALIZATION_STOP_REQUIRED')
            self.state = 'APPLYING'
        try:
            # Trusted callback executes one operation; no arbitrary command in protocol.
            receipt = json_copy(operation())
            if not isinstance(receipt, dict):
                raise ValueError('invalid localization load receipt')
        except BaseException:
            with self.lock:
                self.state, self.reason = 'FAULT', 'LOCALIZATION_APPLY_FAILED'
            raise
        with self.lock:
            self._ticket(ticket)
            if self.state != 'APPLYING':
                raise AuthorityError('LOCALIZATION_OPERATION_SUPERSEDED')
            if ticket['operation']=='initialize_mapping':self.mapping_startup=copy.deepcopy(receipt)
            self.state = 'VERIFYING'
            return receipt

    def verify(self, ticket, *, map_bundle_digest, publisher_session, tf_fresh,
               alignment_confirmed, load_ack_verified=False, mode='localization'):
        with self.lock:
            self._ticket(ticket)
            if ticket['operation']=='initialize_mapping':
                raise AuthorityError('MAPPING_INITIALIZATION_REQUIRES_LIVE_EVIDENCE')
            if (self.state != 'VERIFYING' or tf_fresh is not True or alignment_confirmed is not True
                or type(load_ack_verified) is not bool or mode not in ('localization', 'mapping')):
                raise AuthorityError('LOCALIZATION_VERIFICATION_REQUIRED')
            identifier(map_bundle_digest, 'map digest')
            if not isinstance(publisher_session, dict) or not publisher_session:
                raise ValueError('publisher session required')
            self.context = dict(schema_version=1, context_id=secrets.token_hex(16),
                                boot_id=self.boot_id, authority_generation=self.generation,
                                epoch_seq=self.seq, map_bundle_digest=map_bundle_digest,
                                map_frame='map', mode=mode, publisher_session=json_copy(publisher_session),
                                human_alignment_verified=True, load_ack_verified=load_ack_verified,
                                assurance='controlled_cooperating_entrypoints_only')
            self.pending = None
            self.state, self.reason = 'READY', None
            return copy.deepcopy(self.context)

    def verify_mapping(self,ticket,*,startup,observation,authority_generation,now,alignment_confirmed):
        """New schema for a live map, without inventing a saved bundle digest.

        This is a trusted coordinator port. It only establishes context;
        MotionAuthority reservation and activation remain separate operations.
        """
        from framework.mapping_bootstrap import mapping_observation,startup_receipt
        from framework.mapping_publishers import endpoint_ids
        with self.lock:
            self._ticket(ticket)
            if (ticket['operation']!='initialize_mapping' or self.state!='VERIFYING'
                    or alignment_confirmed is not True):
                raise AuthorityError('MAPPING_INITIALIZATION_CONFIRMATION_REQUIRED')
            startup=startup_receipt(startup,ticket,self.boot_id,0,now)
            observed=mapping_observation(observation,startup,ticket,self.boot_id,authority_generation,now)
            previous=self.context or {}
            old_publishers=previous.get('publisher_session') or {}
            if (previous.get('mapping_session_id')==startup['session_id']
                    or (old_publishers and endpoint_ids(old_publishers) & endpoint_ids(observed['publisher_session']))):
                raise AuthorityError('MAPPING_PREVIOUS_SESSION_REUSED')
            self.context=dict(schema_version=2,context_id=secrets.token_hex(16),
                boot_id=self.boot_id,authority_generation=self.generation,epoch_seq=self.seq,
                map_bundle_digest=None,map_frame='map',mode='mapping',
                map_identity_kind='live_mapping_session',mapping_session_id=startup['session_id'],
                publisher_session=observed['publisher_session'],map_revision=observed['map_revision'],
                departure_pose=observed['departure_pose'],departure_frame='map',
                human_alignment_verified=True,load_ack_verified=False,
                assurance='controlled_cooperating_entrypoints_only')
            self.pending=None;self.state,self.reason='READY',None
            return copy.deepcopy(self.context)

    def observe_map_revision(self, revision):
        """Normal mapping updates do not create localization epochs."""
        identifier(revision)
        with self.lock:
            if self.state != 'READY' or self.context['mode'] != 'mapping':
                raise AuthorityError('MAPPING_CONTEXT_REQUIRED')
            self.context['map_revision'] = revision

    def invalidate_mapping(self,ticket):
        """Invalidate only the owned mapping epoch, also after READY.

        Repeated cleanup is allowed; an old owner's cancellation must never
        invalidate a subsequent localization session. Invalidation is visible
        before the potentially blocking authority revocation callback.
        """
        with self.mapping_invalidation_lock:
            with self.lock:
                if (ticket!=self.mapping_ticket or ticket is None
                        or ticket['epoch_seq']!=self.seq):
                    raise AuthorityError('MAPPING_INVALIDATION_IDENTITY_MISMATCH')
                if self.mapping_retired is not None:
                    return self.state=='INVALID' and self.reason=='MAPPING_SESSION_RETIRED'
                previous=copy.deepcopy(self.context)
                self.pending=copy.deepcopy(ticket)
                self.state,self.reason='FAULT','MAPPING_PREPARATION_CANCELLED'
            try:self.revoke(previous)
            except BaseException:
                with self.lock:self.reason='AUTHORITY_REVOKE_UNCONFIRMED'
                raise
            with self.lock:
                self._ticket(ticket)
                return self.state=='FAULT'

    def retire_mapping(self,ticket,receipt):
        """Release an invalidated pending epoch only after owned cleanup.

        Called by the trusted Runtime retirement transaction. No service or
        user-supplied boolean is allowed to assert that cleanup took place.
        """
        from framework.mapping_bootstrap import cleanup_receipt
        receipt=cleanup_receipt(receipt,ticket,self.boot_id)
        with self.mapping_invalidation_lock,self.lock:
            if ticket!=self.mapping_ticket or ticket['epoch_seq']!=self.seq:
                raise AuthorityError('MAPPING_RETIREMENT_IDENTITY_MISMATCH')
            if self.mapping_startup is not None and receipt['session_id']!=self.mapping_startup['session_id']:
                raise AuthorityError('MAPPING_RETIREMENT_SESSION_MISMATCH')
            if self.mapping_startup is not None and receipt['cleanup']['created'] is not True:
                raise AuthorityError('MAPPING_RETIREMENT_CREATED_CHILD_REQUIRED')
            if self.mapping_retired is not None:
                if receipt!=self.mapping_retired:raise AuthorityError('MAPPING_RETIREMENT_RECEIPT_CHANGED')
                return self.current()
            self._ticket(ticket)
            if self.state!='FAULT' or self.reason!='MAPPING_PREPARATION_CANCELLED':
                raise AuthorityError('MAPPING_RETIREMENT_INVALIDATION_REQUIRED')
            self.mapping_retired=copy.deepcopy(receipt)
            self.pending=None;self.state,self.reason='INVALID','MAPPING_SESSION_RETIRED'
            return self.current()

    def fail(self, ticket, reason_code):
        """Preserve the unresolved change; never resurrect its previous epoch."""
        identifier(reason_code, 'localization failure')
        with self.lock:
            self._ticket(ticket)
            self.state, self.reason = 'FAULT', reason_code
            return self.current()

    def snapshot_digest(self):
        with self.lock:
            if self.state != 'READY':
                raise AuthorityError('LOCALIZATION_NOT_READY')
            return digest(self.context)
