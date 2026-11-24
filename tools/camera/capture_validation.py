"""Pure saved-photo acceptance skill; no ROS, camera, subprocess or movement."""
from search_policy import photo_validation_error
from framework.errors import capture_error

def require_photo(meta,target,now_ns):
    try:
        error=photo_validation_error(meta,target)
    except (AttributeError,TypeError,ValueError,KeyError):
        error='malformed photo metadata'
    if error:
        raise capture_error('PHOTO_POLICY_REJECTED','Photo validation failed: '+error)
    stamp=meta.get('source_stamp_ns')
    if isinstance(stamp,bool) or not isinstance(stamp,int) or not 0<stamp<=now_ns:
        raise capture_error('PHOTO_TIMESTAMP_INVALID','Photo source timestamp invalid or in the future')
    if now_ns-stamp>5_000_000_000:
        raise capture_error('PHOTO_STALE','Photo stale')
    return {'schema_version':1,'target':target,'confirmed':True,
            'map_position_confirmed':True,'source_stamp_ns':meta['source_stamp_ns'],
            'motion_submitted':False}
