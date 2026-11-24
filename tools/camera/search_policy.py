"""Pure checks for fresh, repeated single-bottle observations."""
import math,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from framework.policy import POLICY,target_name
SEARCH=POLICY["search"]

BOTTLE_CONFIRMATION_CONFIDENCE = SEARCH["confirmation_confidence"]

def finite_number(value):
    if isinstance(value,bool) or not isinstance(value,(int,float)):return False
    try:return math.isfinite(value)
    except OverflowError:return False

def detection_frame_valid(message):
    """Validate the input envelope; an empty detection list is a healthy frame.

    This is not target confirmation. Missing depth is allowed, and a weak
    valid detection may still cause the existing candidate-stop behavior.
    """
    if not isinstance(message,dict) or message.get('status')!='ok':return False
    stamp=message.get('stamp_ns')
    if type(stamp) is not int or stamp<=0:return False
    for key,default in (('image_width',640),('image_height',480)):
        value=message.get(key,default)
        if type(value) is not int or not 8<=value<=4096:return False
    objects=message.get('objects')
    if not isinstance(objects,list):return False
    for obj in objects:
        if not isinstance(obj,dict) or not isinstance(obj.get('label'),str):return False
        if 'confidence' in obj and (not finite_number(obj['confidence']) or not 0<=obj['confidence']<=1):return False
        box=obj.get('box_xyxy')
        if box is not None and (not isinstance(box,(list,tuple)) or len(box)!=4 or not all(finite_number(v) for v in box)):return False
        depth=obj.get('depth_z_m')
        if depth is not None and not finite_number(depth):return False
    return True

def photo_validation_error(meta,target="bottle"):
    target_name(target)
    if not isinstance(meta,dict):return 'invalid photo metadata'
    if meta.get('position_status')!='estimated':return 'map position unavailable'
    if meta.get('target_near_image_edge'):return 'target near image edge'
    if valid_object(meta.get('detections',{}),meta.get('source_stamp_ns',0),target) is None:
        return f'saved frame does not meet {target} confirmation policy (confidence >={BOTTLE_CONFIRMATION_CONFIDENCE:.2f}, one qualifying bottle, depth 0.4–2.5m, fresh timestamp and valid box)'
    return None

def valid_object(message,now_ns,target="bottle",min_confidence=BOTTLE_CONFIRMATION_CONFIDENCE):
    target_name(target)
    if not detection_frame_valid(message) or type(now_ns) is not int:return None
    stamp=message.get('stamp_ns',0)
    if not isinstance(stamp,int) or not 0<stamp<=now_ns or now_ns-stamp>1_000_000_000:return None
    objects=[o for o in message.get('objects',[]) if o.get('label')==target and o.get('confidence',0)>=min_confidence]
    if len(objects)!=1:return None
    o=objects[0];z=o.get('depth_z_m');box=o.get('box_xyxy',[])
    if not isinstance(z,(float,int)) or not math.isfinite(z) or not SEARCH['depth_min_m']<=z<=SEARCH['depth_max_m']:return None
    if not isinstance(box,(list,tuple)) or len(box)!=4 or not all(finite_number(x) for x in box):return None
    width,height=message.get('image_width',640),message.get('image_height',480)
    if not isinstance(width,int) or not isinstance(height,int) or width<8 or height<8:return None
    if not 2<box[0]<box[2]<width-2 or not 2<box[1]<box[3]<height-2:return None
    return o

def repeated_object(messages,now_ns,target="bottle",min_confidence=BOTTLE_CONFIRMATION_CONFIDENCE):
    target_name(target)
    frames=[]
    for order,m in enumerate(messages):
        if not isinstance(m,dict):return False
        stamp=m.get('stamp_ns',0)
        if type(stamp) is not int or stamp<=0:return False
        if not 0<=now_ns-stamp<=2_000_000_000:continue
        frames.append((stamp,order,m))
    # An absent or invalid most recent frame breaks the consecutive run.
    # Sort by source time so a delayed older message cannot revive a target.
    frames.sort(key=lambda row:(row[0],row[1]),reverse=True)
    items=[];seen=set()
    for stamp,_,m in frames:
        if stamp in seen:continue
        seen.add(stamp)
        o=valid_object(m,stamp,target,min_confidence)
        if o is None:break
        items.append((stamp,o))
        if len(items)==SEARCH["confirmation_frames"]:break
    if len(items)<SEARCH["confirmation_frames"]:return False
    if now_ns-items[0][0]>1_000_000_000:return False
    z=[o['depth_z_m'] for _,o in items]
    if max(z)-min(z)>.15:return False
    reference=items[0][1]['box_xyxy']
    for _,o in items[1:]:
        b=o['box_xyxy'];intersection=max(0,min(b[2],reference[2])-max(b[0],reference[0]))*max(0,min(b[3],reference[3])-max(b[1],reference[1]))
        area=(b[2]-b[0])*(b[3]-b[1])+(reference[2]-reference[0])*(reference[3]-reference[1])-intersection
        if area<=0 or intersection/area<.5:return False
    return True

def centering_angle(point):
    """Optical ray rotated into base axes, excluding camera translation."""
    if len(point)!=3 or not all(math.isfinite(v) for v in point) or point[0]<=0:
        raise ValueError('Invalid forward camera ray')
    angle=math.atan2(point[1],point[0])
    return max(-math.radians(15),min(math.radians(15),angle))


def object_candidate(message, now_ns, target="bottle"):
    target_name(target)
    """Fresh image candidate only: confidence and depth are NOT confirmation."""
    if not detection_frame_valid(message) or type(now_ns) is not int:return None
    stamp = message.get('stamp_ns', 0)
    if not isinstance(stamp, int) or not 0 < stamp <= now_ns or now_ns-stamp > 1_000_000_000: return None
    for obj in message.get('objects', []):
        box = obj.get('box_xyxy', [])
        if (obj.get('label') == target and isinstance(box,(list,tuple)) and len(box) == 4
                and all(isinstance(v, (int, float)) and math.isfinite(v) for v in box)
                and 0 <= box[0] < box[2] <= message.get('image_width',640) and 0 <= box[1] < box[3] <= message.get('image_height',480)):
            return obj
    return None

def latest_frame(messages, now_ns):
    """Newest source frame, including frames where the target is absent."""
    eligible=[(m['stamp_ns'],order,m) for order,m in enumerate(messages)
              if isinstance(m,dict) and type(m.get('stamp_ns')) is int and 0<m['stamp_ns']<=now_ns]
    return max(eligible,key=lambda row:(row[0],row[1]))[2] if eligible else None

def append_live_detection(messages, message, now_ns, not_before_ns):
    """Invalidate recent candidates when the detector reports its stream stale."""
    if not detection_frame_valid(message):
        messages.clear()
        return False
    stamp = message.get('stamp_ns')
    if not isinstance(stamp, int) or stamp < not_before_ns or not 0 <= now_ns-stamp < 1_000_000_000:
        return False
    messages.append(message)
    return True

# Compatibility for existing bottle tooling and tests.
def valid_bottle(message,now_ns,min_confidence=BOTTLE_CONFIRMATION_CONFIDENCE):
    return valid_object(message,now_ns,'bottle',min_confidence)
def repeated_bottle(messages,now_ns,min_confidence=BOTTLE_CONFIRMATION_CONFIDENCE):
    return repeated_object(messages,now_ns,'bottle',min_confidence)
def bottle_candidate(message,now_ns):
    return object_candidate(message,now_ns,'bottle')
