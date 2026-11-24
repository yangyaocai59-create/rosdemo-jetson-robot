"""Pure stationary-view decision. The caller alone may request navigation."""
from search_policy import detection_frame_valid

def empty_view_sufficient(messages,now_ns,target,policy):
    """A well-sampled all-empty window may end this one view early.

    Any candidate, invalid frame, stale sample, sparse sampling, or duplicate
    timestamp keeps the existing second observation. No target is confirmed.
    """
    rows=list(messages)
    if not rows or any(not detection_frame_valid(m) for m in rows):return False
    stamps=[m['stamp_ns'] for m in rows]
    if len(stamps)!=len(set(stamps)) or stamps!=sorted(stamps):return False
    if len(stamps)<policy['empty_view_min_frames']:return False
    if not 0<=now_ns-stamps[-1]<=policy['empty_view_max_age_s']*1e9:return False
    if stamps[-1]-stamps[0]<policy['empty_view_min_span_s']*1e9:return False
    if any(b-a>policy['empty_view_max_gap_s']*1e9 for a,b in zip(stamps,stamps[1:])):return False
    if any(any(o.get('label')==target for o in m['objects']) for m in rows):return False
    return True

def decide(candidate, camera, confirmed, attempt, elapsed_s, max_seconds):
    result={'decision':'observe_again','confirmed':False,'pixel_error':None,
            'motion_submitted':False}
    if candidate is None or camera is None:
        return dict(result,reason='NO_FRESH_CANDIDATE_OR_CAMERA_INFO')
    if camera['frame_id']!=candidate['frame_id'] or abs(camera['stamp_ns']-candidate['stamp_ns'])>1_000_000_000:
        return dict(result,decision='finish_unconfirmed',reason='CAMERA_INFO_MISMATCH')
    box=candidate['box_xyxy']
    error=(box[0]+box[2])/2-camera['cx']
    result['pixel_error']=error
    if abs(error)<=.05*camera['width']:
        return dict(result,decision='capture' if confirmed else 'observe_again',
                    confirmed=bool(confirmed),reason='CENTERED_CONFIRMED' if confirmed else 'NEEDS_CONFIRMATION')
    if attempt==1 or elapsed_s>max_seconds-120:
        return dict(result,decision='finish_unconfirmed',reason='CENTERING_BUDGET_EXHAUSTED')
    return dict(result,decision='center',reason='OFF_CENTER')
