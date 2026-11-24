"""Fault evidence contracts; no execution hooks or arbitrary shell cases."""
from dataclasses import asdict, dataclass
from framework.authority_protocol import identifier


@dataclass(frozen=True)
class CaseEvidence:
    case_id: str
    level: str
    invariant: str
    verified: bool
    cleanup_verified: bool
    motion_submitted: bool = False
    hardware_verified: bool = False

    def __post_init__(self):
        identifier(self.case_id)
        if self.level not in ('L0', 'L1', 'L2') or not isinstance(self.invariant, str) or not 1 <= len(self.invariant) <= 512:
            raise ValueError('invalid fault evidence')
        if any(type(v) is not bool for v in (self.verified, self.cleanup_verified, self.motion_submitted, self.hardware_verified)):
            raise ValueError('strict evidence facts required')
        if self.motion_submitted or self.hardware_verified:
            raise ValueError('offline case cannot attest physical evidence')

    def to_dict(self): return asdict(self)
