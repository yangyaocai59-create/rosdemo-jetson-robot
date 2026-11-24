"""Candidate trusted verifier for the existing two-frame evidence writer.

Not wired to the task manager. Root and writer are trusted: directory access
must be private to the robot user, and concurrent external mutation is outside
this verifier's guarantees. A late cancellation may leave an orphan directory.
"""
import hashlib
import json
from pathlib import Path

from camera.search_evidence_writer import save_evidence
from skills.locked_evidence_adapter import VerifiedWrite

_MAX_IMAGE_BYTES = 32 * 1024 * 1024
_MAX_METADATA_BYTES = 256 * 1024


def _read_bounded(path, limit):
    if path.is_symlink() or not path.is_file():
        raise ValueError('artifact file missing or symlinked')
    with path.open('rb') as stream:
        data = stream.read(limit + 1)
    if not data or len(data) > limit:
        raise ValueError('artifact file size invalid')
    return data


class VerifiedEvidenceWriter:
    """Save and verify matching task, image stamp, metadata and image digests."""

    def __init__(self, root, *, save=save_evidence):
        self._root = Path(root).expanduser().resolve(strict=True)
        if not self._root.is_dir() or not callable(save):
            raise ValueError('existing trusted output directory required')
        self._save = save

    def __call__(self, confirmation, frame, cancel):
        if cancel.is_set():
            return None
        saved = self._save(self._root, confirmation, frame)
        if cancel.is_set():
            return None
        if not isinstance(saved, dict) or not isinstance(saved.get('saved'), str):
            raise ValueError('writer receipt invalid')
        directory = Path(saved['saved'])
        # Only immediate, non-symlink children under the trusted root are valid.
        if (directory.is_symlink() or directory.parent.resolve(strict=True) != self._root
                or not directory.is_dir() or not directory.name.startswith('evidence_')):
            raise ValueError('artifact path invalid')
        raw = _read_bounded(directory / 'metadata.json', _MAX_METADATA_BYTES)
        try:
            meta = json.loads(raw)
        except (ValueError, UnicodeDecodeError) as exc:
            raise ValueError('artifact metadata invalid') from exc
        if not isinstance(meta, dict):
            raise ValueError('artifact metadata invalid')
        if (meta.get('schema_version') != 1 or meta.get('task_id') != confirmation.task_id
                or meta.get('confirmation_rule') != 'two_distinct_frames'
                or meta.get('confirmation_frame_count') != 2
                or meta.get('first_stamp_ns') != confirmation.first_stamp_ns
                or meta.get('second_stamp_ns') != confirmation.second_stamp_ns
                or meta.get('source_stamp_ns') != frame.stamp_ns
                or saved.get('source_stamp_ns') != frame.stamp_ns
                or meta.get('frame_id') != frame.frame_id
                or meta.get('image_width') != frame.width or meta.get('image_height') != frame.height
                or not isinstance(meta.get('target'), dict)
                or meta['target'].get('label') != confirmation.target_class):
            raise ValueError('artifact metadata identity mismatch')
        files = meta.get('files')
        if not isinstance(files, dict):
            raise ValueError('artifact file manifest invalid')
        for name in ('color.jpg', 'detected.jpg'):
            if cancel.is_set():
                return None
            data = _read_bounded(directory / name, _MAX_IMAGE_BYTES)
            entry = files.get(name)
            if (not isinstance(entry, dict) or type(entry.get('bytes')) is not int
                    or entry['bytes'] != len(data)
                    or entry.get('sha256') != hashlib.sha256(data).hexdigest()):
                raise ValueError('artifact digest or length mismatch')
        if cancel.is_set():
            return None
        return VerifiedWrite(directory.name, frame.stamp_ns, True)
