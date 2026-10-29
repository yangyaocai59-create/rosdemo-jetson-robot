"""Pure checks for fresh, repeated single-bottle observations."""
import math

BOTTLE_CONFIRMATION_CONFIDENCE = 0.35

def photo_validation_error(meta):
    if meta.get('position_status')!='estimated':return 'map position unavailable'
    if meta.get('target_near_image_edge'):return 'target near image edge'
    if valid_bottle(meta.get('detections',{}),meta.get('source_stamp_ns',0)) is None:
        return f'saved frame does not meet bottle confirmation policy (confidence >={BOTTLE_CONFIRMATION_CONFIDENCE:.2f}, one qualifying bottle, depth 0.4–2.5m, fresh timestamp and valid box)'
    return None

def valid_bottle(message,now_ns,min_confidence=BOTTLE_CONFIRMATION_CONFIDENCE):
    if message.get('status')!='ok':return None
    stamp=message.get('stamp_ns',0)
    if not isinstance(stamp,int) or not 0<stamp<=now_ns or now_ns-stamp>1_000_000_000:return None
    objects=[o for o in message.get('objects',[]) if o.get('label')=='bottle' and o.get('confidence',0)>=min_confidence]
    if len(objects)!=1:return None
    o=objects[0];z=o.get('depth_z_m');box=o.get('box_xyxy',[])
    if not isinstance(z,(float,int)) or not math.isfinite(z) or not .4<=z<=2.5:return None
    if len(box)!=4 or not all(isinstance(x,(float,int)) and math.isfinite(x) for x in box):return None
    if not 2<box[0]<box[2]<638 or not 2<box[1]<box[3]<478:return None
    return o

def repeated_bottle(messages,now_ns,min_confidence=BOTTLE_CONFIRMATION_CONFIDENCE):
    items=[]
    for m in messages:
        stamp=m.get('stamp_ns',0)
        if not isinstance(stamp,int) or not 0<=now_ns-stamp<=2_000_000_000:continue
        # Stationary observation history may span two seconds; the newest
        # confirmation must still be fresh. Individual frames were already
        # checked for <=1 s delivery age by the ROS subscriber.
        o=valid_bottle(m,stamp,min_confidence)
        if o is not None and m['stamp_ns'] not in [s for s,_ in items]:items.append((m['stamp_ns'],o))
    items=sorted(items)[-3:]
    if len(items)<3:return False
    if now_ns-items[-1][0]>1_000_000_000:return False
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


def bottle_candidate(message, now_ns):
    """Fresh image candidate only: confidence and depth are NOT confirmation."""
    if message.get('status') != 'ok': return None
    stamp = message.get('stamp_ns', 0)
    if not isinstance(stamp, int) or not 0 < stamp <= now_ns or now_ns-stamp > 1_000_000_000: return None
    for obj in message.get('objects', []):
        box = obj.get('box_xyxy', [])
        if (obj.get('label') == 'bottle' and len(box) == 4
                and all(isinstance(v, (int, float)) and math.isfinite(v) for v in box)
                and 0 <= box[0] < box[2] <= 640 and 0 <= box[1] < box[3] <= 480):
            return obj
    return None
