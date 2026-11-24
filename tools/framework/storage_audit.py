"""Bounded metadata inventory. No deletion, compression or log content reads."""
import os,stat,time
from pathlib import Path

def inventory(root,max_entries=20000,now=None):
    root=Path(root);now=time.time() if now is None else now
    result={'path':str(root),'status':'ok','regular_files':0,'logical_bytes':0,
            'older_than_30_days_bytes':0,'symlinks_skipped':0,'errors':0,
            'truncated':False,'deletion_permitted':False}
    if root.is_symlink():result['status']='symlink_root_skipped';return result
    if not root.exists():result['status']='missing';return result
    pending=[root];visited=0
    while pending:
        try:
            with os.scandir(pending.pop()) as entries:
                for entry in entries:
                    visited+=1
                    if visited>max_entries:result['truncated']=True;return result
                    try:
                        info=entry.stat(follow_symlinks=False)
                        if stat.S_ISLNK(info.st_mode):result['symlinks_skipped']+=1
                        elif stat.S_ISDIR(info.st_mode):pending.append(Path(entry.path))
                        elif stat.S_ISREG(info.st_mode):
                            result['regular_files']+=1;result['logical_bytes']+=info.st_size
                            if now-info.st_mtime>30*86400:result['older_than_30_days_bytes']+=info.st_size
                    except OSError:result['errors']+=1
        except OSError:result['errors']+=1
    return result
