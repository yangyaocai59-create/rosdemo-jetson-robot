"""Compare all LaserScan fields, separating missing observations from mismatches."""

import hashlib
import json


def scan_digest(msg):
    payload = [msg.header.stamp.sec, msg.header.stamp.nanosec, msg.header.frame_id,
               msg.angle_min, msg.angle_max, msg.angle_increment,
               msg.time_increment, msg.scan_time, msg.range_min, msg.range_max,
               list(msg.ranges), list(msg.intensities)]
    # This compares message fields, not potentially implementation-specific CDR padding.
    return hashlib.sha256(json.dumps(payload, separators=(',', ':'),
                                    allow_nan=True).encode('utf-8')).hexdigest()


def compare_scans(raw, forwarded, min_pairs=30):
    common = sorted(raw.keys() & forwarded.keys())
    missing = sorted(forwarded.keys() - raw.keys())
    mismatched = [s for s in common if raw[s] != forwarded[s]]
    return dict(method='all_LaserScan_fields_by_source_stamp_not_CDR_bytes',
                paired=len(common), matched=len(common)-len(mismatched),
                forwarded=len(forwarded), raw=len(raw),
                missing_raw_stamps=missing, mismatched_stamps=mismatched,
                minimum_pairs=min_pairs,
                passed=len(common) >= min_pairs and not mismatched)
