"""Compare recorded disk inputs and installed resources; never infer ROS values."""
import hashlib
from pathlib import Path
from framework.config_inventory import GROUPS

def digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(65536),b''):h.update(block)
    return h.hexdigest()

def compare_receipt(root,receipt):
    root=Path(root).resolve(); rows=[]
    hashes=receipt.get('file_sha256') if isinstance(receipt,dict) else None
    if not isinstance(hashes,dict):return {'status':'invalid_receipt','files':[]}
    for name,expected in hashes.items():
        row={'path':name}
        if not isinstance(name,str) or not isinstance(expected,str):
            row['status']='invalid_entry';rows.append(row);continue
        path=(root/name).resolve()
        if not path.is_relative_to(root):
            row['status']='outside_workspace';rows.append(row);continue
        try:
            actual=digest(path)
            row.update(status='unchanged' if actual==expected else 'changed',recorded_sha256=expected,current_sha256=actual)
        except OSError as exc:row.update(status='unreadable',error_type=type(exc).__name__)
        rows.append(row)
    incomplete=bool(receipt.get('read_errors')) or not rows
    return {'status':'incomplete' if incomplete else 'changed_or_unavailable' if any(r['status']!='unchanged' for r in rows) else 'disk_inputs_unchanged',
            'files':rows,'recorded_read_errors':receipt.get('read_errors',{}),
            'effective_runtime_parameters_verified':False}

def installed_resources(root):
    root=Path(root);rows=[]
    for _,names,_ in GROUPS:
        for name in names:
            parts=Path(name).parts
            if len(parts)<4 or parts[0]!='src':continue
            package=parts[1];relative=Path(*parts[2:])
            isolated=root/'install'/package/'share'/package/relative
            merged=root/'install/share'/package/relative
            target=isolated if isolated.exists() else merged
            row={'source':name,'installed':str(target.relative_to(root))}
            try:
                source_hash=digest(root/name);installed_hash=digest(target)
                row.update(status='same' if source_hash==installed_hash else 'different',
                           source_sha256=source_hash,installed_sha256=installed_hash,
                           same_file=(root/name).samefile(target))
            except OSError as exc:row.update(status='unavailable',error_type=type(exc).__name__)
            rows.append(row)
    return {'files':rows,'effective_runtime_parameters_verified':False,
            'note':'仅比较固定清单中的src/install文件，不证明当前进程使用该工作空间或这些参数。'}
