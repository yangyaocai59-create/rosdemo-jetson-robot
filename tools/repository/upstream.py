#!/usr/bin/env python3
"""Restore or verify pinned upstream sources; never overwrite an existing checkout."""
import argparse,hashlib,json,os,subprocess,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
def git(path,*args,env=None):
 return subprocess.check_output(['git','-C',str(path),*args],env=env).decode().strip()
def verify(path,item):
 if git(path,'rev-parse','HEAD')!=item['commit']:raise RuntimeError(f'{path}: upstream commit differs')
 with tempfile.TemporaryDirectory() as temp:
  env=dict(os.environ,GIT_INDEX_FILE=str(Path(temp)/'index'))
  git(path,'read-tree','HEAD',env=env);git(path,'add','-A',env=env)
  actual=git(path,'write-tree',env=env)
 if actual!=item['patched_tree']:raise RuntimeError(f'{path}: source differs from saved patch; preserve changes and update patch before committing')
def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=['restore','verify']);a=p.parse_args()
 for item in json.loads((ROOT/'dependencies/lock.json').read_text())['repositories']:
  patch=ROOT/item['patch'];path=ROOT/item['path']
  if hashlib.sha256(patch.read_bytes()).hexdigest()!=item['patch_sha256']:raise RuntimeError('Patch checksum mismatch: '+str(patch))
  if not path.exists():
   if a.action=='verify':raise RuntimeError('Missing checkout: '+str(path))
   subprocess.run(['git','clone','--no-checkout',item['url'],str(path)],check=True)
   git(path,'checkout','--detach',item['commit'])
   subprocess.run(['git','-C',str(path),'apply','--check',str(patch)],check=True)
   subprocess.run(['git','-C',str(path),'apply',str(patch)],check=True)
  verify(path,item);print(item['name']+': pinned source + patch verified')
if __name__=='__main__':main()
