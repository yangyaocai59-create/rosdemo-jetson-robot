"""Skill v1 contracts: identity and evidence, never motion authorization."""
from dataclasses import dataclass
import json
from framework.authority_protocol import identifier, json_copy, number

SKILLS = frozenset(('navigate_to', 'observe_target', 'save_visual_evidence',
                    'return_to_departure', 'stop_and_verify', 'report_result'))
MOTION_SKILLS = frozenset(('navigate_to', 'return_to_departure'))
OUTCOMES = frozenset(('SUCCEEDED', 'NOT_FOUND', 'PARTIAL', 'FAILED', 'CANCELLED', 'UNKNOWN'))
ARGUMENTS = {
    'navigate_to': {'x', 'y', 'yaw', 'frame'},
    'return_to_departure': {'departure_ref'},
    'observe_target': {'target'},
    'save_visual_evidence': {'confirmation_ref'},
    'stop_and_verify': set(),
    'report_result': {'result_ref'},
}


@dataclass(frozen=True)
class SkillRequest:
    task_id: str
    invocation_id: str
    skill: str
    arguments_json: str
    context_ref: str
    policy_digest: str
    timeout_s: float
    schema_version: int = 1

    def __post_init__(self):
        if type(self.schema_version) is not int or self.schema_version != 1:
            raise ValueError('unsupported skill request schema')

    @classmethod
    def create(cls, *, task_id, invocation_id, skill, arguments, context_ref, policy_digest, timeout_s):
        if skill not in SKILLS:
            raise ValueError('unknown skill')
        args = json_copy(arguments)
        if not isinstance(args, dict) or set(args) != ARGUMENTS[skill]:
            raise ValueError('unsupported skill arguments')
        if skill == 'navigate_to':
            for name in ('x', 'y', 'yaw'): number(args[name], name, minimum=-100000, maximum=100000)
            if args['frame'] != 'map': raise ValueError('only explicit map coordinates supported')
        elif skill == 'observe_target':
            from framework.policy import target_name
            target_name(args['target'])
        else:
            for value in args.values(): identifier(value, 'artifact reference')
        return cls(identifier(task_id), identifier(invocation_id), skill,
                   json.dumps(args, sort_keys=True, separators=(',', ':')),
                   identifier(context_ref), identifier(policy_digest),
                   number(timeout_s, 'skill timeout', minimum=.01, maximum=600))

    @property
    def arguments(self):
        return json.loads(self.arguments_json)


@dataclass(frozen=True)
class SkillResult:
    task_id: str
    invocation_id: str
    execution_state: str
    outcome: str
    reason_code: str | None = None
    evidence_refs: tuple = ()
    stopped_verified: bool | None = None
    cleanup_verified: bool | None = None
    schema_version: int = 1

    def __post_init__(self):
        if type(self.schema_version) is not int or self.schema_version != 1:
            raise ValueError('unsupported skill result schema')
        identifier(self.task_id); identifier(self.invocation_id)
        if self.execution_state not in ('RUNNING', 'CANCEL_REQUESTED', 'FINALIZING', 'TERMINAL') or self.outcome not in OUTCOMES:
            raise ValueError('invalid skill result')
        if self.reason_code is not None: identifier(self.reason_code)
        if type(self.evidence_refs) is not tuple or len(self.evidence_refs) > 16:
            raise ValueError('invalid evidence references')
        for reference in self.evidence_refs: identifier(reference)
        for fact in (self.stopped_verified, self.cleanup_verified):
            if fact is not None and type(fact) is not bool: raise ValueError('invalid evidence fact')
        if self.execution_state != 'TERMINAL' and self.outcome != 'UNKNOWN':
            raise ValueError('nonterminal outcome must remain unknown')
