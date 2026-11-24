"""Trusted callback adapter for existing SearchSkills, not a new ROS control path."""
from skills.contracts import SkillResult


class ExistingSearchAdapters:
    def __init__(self, existing, *, get_confirmation, get_departure, save_evidence):
        self.existing = existing
        self.get_confirmation = get_confirmation
        self.get_departure = get_departure
        self.save_evidence = save_evidence

    def dispatch(self, request, cancel):
        cancel.check()
        args = request.arguments
        stopped = None
        outcome = 'SUCCEEDED'
        reason = None
        if request.skill == 'navigate_to':
            value = self.existing.navigate_to(tuple(args[k] for k in ('x', 'y', 'yaw')))
            if value is False:
                outcome, reason = 'PARTIAL', 'NAVIGATION_INTERRUPTED'
        elif request.skill == 'observe_target':
            value = self.existing.observe_target()
            if value is None: outcome = 'NOT_FOUND'
            elif (getattr(value, 'task_id', None) != request.task_id
                  or getattr(value, 'target_class', None) != args['target']):
                raise ValueError('confirmation task or target mismatch')
        elif request.skill == 'save_visual_evidence':
            confirmation = self.get_confirmation(args['confirmation_ref'])
            if getattr(confirmation, 'task_id', None) != request.task_id:
                raise ValueError('confirmation belongs to another task')
            value = self.existing.save_visual_evidence(confirmation)
            if getattr(value, 'photo', None) is None:
                outcome, reason = 'FAILED', 'CAPTURE_FAILED'
        elif request.skill == 'return_to_departure':
            value = self.existing.return_to_departure(self.get_departure(args['departure_ref']))
        elif request.skill == 'stop_and_verify':
            value = self.existing.stop_and_verify()
            # Existing callback may raise on failure but return None on success;
            # the trusted evidence collector must explicitly verify the fact.
            stopped = value.get('stopped_verified') if isinstance(value, dict) else None
        else:
            raise ValueError('adapter does not implement this skill')
        cancel.check()
        reference = self.save_evidence(request, value)
        # Outer executor still owns navigation/process resources. Adapter completion
        # is not a cleanup attestation; leave unresolved until its collector checks.
        return SkillResult(request.task_id, request.invocation_id, 'TERMINAL', outcome, reason_code=reason,
                           evidence_refs=(reference,), stopped_verified=stopped, cleanup_verified=None)
