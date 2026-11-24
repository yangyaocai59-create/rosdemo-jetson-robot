"""Record reproducibility fingerprints without tokens, frames or target history."""
import hashlib,json,os,subprocess,time
from pathlib import Path
from framework.policy import ROOT,snapshot

def file_records(root,names):
 """Hash only named files, streaming large files and recording incomplete reads."""
 files={};errors={}
 root=Path(root).resolve()
 for name in sorted(set(names)):
  try:
   relative=Path(name)
   if relative.is_absolute() or '..' in relative.parts or not relative.parts:
    errors[name]='InvalidPath';continue
   candidate=(root/relative).resolve()
   if not candidate.is_relative_to(root):
    errors[name]='PathOutsideRoot';continue
   h=hashlib.sha256()
   with candidate.open('rb') as stream:
    before=os.fstat(stream.fileno())
    for block in iter(lambda:stream.read(65536),b''):h.update(block)
    after=os.fstat(stream.fileno())
   if (before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns,before.st_ctime_ns)!=(after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns,after.st_ctime_ns):
    errors[name]='ChangedDuringRead';continue
   files[name]=h.hexdigest()
  except (OSError,RuntimeError,ValueError) as exc:errors[name]=type(exc).__name__
 return files,errors

def environment_fingerprint(task_root):
 if task_root is None:return {'status':'not_requested','loaded_in_runtime_verified':False}
 root=Path(task_root)/'search_environments'
 try:
  folder=Path((root/'active.txt').read_text().strip()).resolve()
  if folder.parent!=root.resolve():return {'status':'invalid_bundle_path','loaded_in_runtime_verified':False}
 except (OSError,UnicodeError,ValueError,RuntimeError) as exc:return {'status':'unavailable','error_type':type(exc).__name__,'loaded_in_runtime_verified':False}
 files,errors=file_records(folder,['environment.json','manifest.json','home.json','localization.yaml'])
 return {'status':'complete' if not errors else 'incomplete','directory':str(folder),'file_sha256':files,'read_errors':errors,'loaded_in_runtime_verified':False,'scope':'selected_configuration_only; actual loaded map is checked separately'}

def fingerprint(task_root=None):
 names=['tools/object_search.sh','tools/camera/run_object_search.py','tools/camera/search_policy.py','tools/camera/nav2_object_search.yaml','tools/voice/config.json','tools/voice/tts_config.json','tools/voice/MODEL_SOURCE.md','config/robot_policy.json','src/rosdemo_auto_mapping/setup.py','src/rosdemo_auto_mapping/package.xml','src/rosdemo_skill_bridge/setup.py','src/rosdemo_skill_bridge/package.xml','src/rosdemo_task_interfaces/package.xml','src/rosdemo_task_interfaces/CMakeLists.txt']
 names += [str(p.relative_to(ROOT)) for p in (ROOT/'src/rosdemo_description/urdf').rglob('*.xacro')]
 for directory in ('tools/framework','tools/tasks','tools/runtime','tools/camera','tools/skills','tools/voice','src/rosdemo_auto_mapping/rosdemo_auto_mapping','src/rosdemo_skill_bridge/rosdemo_skill_bridge'):
  names += [str(p.relative_to(ROOT)) for p in (ROOT/directory).glob('*.py')]
 for directory,patterns in (('src/rosdemo_auto_mapping/config',('*.yaml',)),('src/rosdemo_auto_mapping/launch',('*.py',)),('src/rosdemo_task_interfaces/action',('*.action',))):
  for pattern in patterns:names += [str(p.relative_to(ROOT)) for p in (ROOT/directory).glob(pattern)]
 for pattern in ('*.sh','*.xml'):
  names += [str(p.relative_to(ROOT)) for p in (ROOT/'tools/camera').glob(pattern)]
 names += ['tools/tasks/task.js','tools/tasks/index.html','tools/tasks/task.css','tools/runtime.sh','tools/room_mapping.sh']
 files,errors=file_records(ROOT,names)
 model_files,model_errors=file_records(ROOT,[str(p.relative_to(ROOT)) for p in (ROOT/'dependencies').glob('*model.json')])
 try:
  repo_root=Path(subprocess.check_output(['git','-C',str(ROOT),'rev-parse','--show-toplevel'],text=True,stderr=subprocess.DEVNULL,timeout=2).strip()).resolve()
  if repo_root!=Path(ROOT).resolve():raise ValueError('Git root does not match workspace')
  commit=subprocess.check_output(['git','-C',str(ROOT),'rev-parse','HEAD'],text=True,stderr=subprocess.DEVNULL,timeout=2).strip()
  if len(commit) not in (40,64) or any(c not in '0123456789abcdef' for c in commit):raise ValueError('Invalid commit identifier')
  dirty=bool(subprocess.check_output(['git','-C',str(ROOT),'status','--porcelain'],timeout=2))
 except (OSError,subprocess.SubprocessError,ValueError,RuntimeError):commit=None;dirty=None
 adapter=os.environ.get('ROSDEMO_SEARCH_SKILLS_ADAPTER','delegate')
 if adapter not in ('delegate','legacy'):adapter='invalid_value_redacted'
 return {'schema_version':2,'created_unix_s':time.time(),'git_commit':commit,'working_tree_dirty':dirty,'git_scope':'workspace repository HEAD and non-ignored worktree at collection; not proof of deployed version','policy':snapshot(),'policy_scope':'collector process policy loaded at import; child process effective policy not verified','file_sha256':files,'file_read_errors':errors,'search_skill_adapter':adapter,'adapter_scope':'collector environment only; child process selection not verified','source_scope':'workspace_files_at_submission; not proof of code loaded by running processes','selected_environment':environment_fingerprint(task_root),'firmware_version':'not_queried; use runtime STATUS evidence','model_manifests':model_files,'model_read_errors':model_errors}
