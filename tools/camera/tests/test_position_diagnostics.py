from types import SimpleNamespace as N
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from object_position import position_error_reason, validate_evidence_inputs


def test_optional_coordinate_reasons_preserve_original_requirements():
    frame = N(frame_id='camera', width=640, height=480, stamp_ns=2_000_000_000)
    info = N(header=N(frame_id='camera'), width=640, height=480)
    target = {'depth_z_m': 1.0}
    assert validate_evidence_inputs(target, info, frame, 1_000_000_000) is None
    assert validate_evidence_inputs(target, info, frame, 999_999_999) == 'camera_info_timestamp_mismatch'
    assert validate_evidence_inputs({'depth_z_m': True}, info, frame, 2_000_000_000) == 'depth_unavailable'
    assert validate_evidence_inputs(target, None, frame, None) == 'camera_info_missing'
    info.header.frame_id = 'other'
    assert validate_evidence_inputs(target, info, frame, 2_000_000_000) == 'camera_info_frame_mismatch'
    info.header.frame_id = 'camera'
    info.width = 10
    assert validate_evidence_inputs(target, info, frame, 2_000_000_000) == 'camera_info_size_mismatch'
    assert position_error_reason(ValueError('invalid_tf')) == 'invalid_tf'
    assert position_error_reason(ValueError('arbitrary detail')) == 'ValueError'
    assert position_error_reason(RuntimeError('private detail')) == 'RuntimeError'
