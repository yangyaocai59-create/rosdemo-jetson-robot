"""Bounded evidence for task receipts; never consulted by motion control."""
import math
from search_policy import object_candidate, valid_object
from framework.policy import POLICY, effective_search_policy
from two_frame_confirmation import TwoFrameConfirmer


def summarize_window(messages, now_ns, target):
    policy = effective_search_policy()
    confirmer = TwoFrameConfirmer(target, min_confidence=policy.confirmation_confidence,
                                  confirmation_window_s=policy.confirmation_window_s,
                                  max_frame_age_s=policy.max_frame_age_s)
    # Count distinct timestamps, so duplicate DDS deliveries cannot inflate evidence.
    frames = {}
    for message in messages:
        stamp = message.get('stamp_ns')
        if isinstance(stamp, int) and 0 < stamp <= now_ns and now_ns-stamp <= 2_000_000_000:
            frames[stamp] = message
    candidates = valid = no_depth = 0
    for stamp, message in frames.items():
        candidate = object_candidate(message, stamp, target)
        if candidate is not None:
            candidates += 1
            z = candidate.get('depth_z_m')
            if (not isinstance(z, (float, int)) or isinstance(z, bool) or not math.isfinite(z)
                    or not POLICY['search']['depth_min_m'] <= z <= POLICY['search']['depth_max_m']):
                no_depth += 1
        if policy.mode == 'two_frame_class':
            eligible = now_ns - stamp <= policy.max_frame_age_s * 1_000_000_000 and confirmer.qualifying_detection(message) is not None
        else:
            eligible = now_ns - stamp <= policy.max_frame_age_s * 1_000_000_000 and valid_object(message, stamp, target) is not None
        if eligible:
            valid += 1
    return {'fresh_window_frames': len(frames), 'candidate_frames': candidates,
            'candidate_no_usable_depth_frames': no_depth, 'confirmation_eligible_frames': valid,
            'required_confirmation_frames': policy.required_frames,
            'recognition_mode': policy.mode}
