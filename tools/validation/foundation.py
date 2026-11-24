#!/usr/bin/env python3
"""Run scoped offline checks with fake services and temporary localhost HTTP."""
import argparse,ast,hashlib,json,os,shutil,subprocess,sys,tempfile,time
import xml.etree.ElementTree as ET
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
SOURCE_GROUPS=('tools/framework','tools/runtime','tools/tasks')
SOURCE_FIXED=('tools/tasks/task.js','tools/tasks/task.css','tools/tasks/index.html',
              'config/robot_policy.json','tools/validation/foundation.py',
              'tools/runtime.sh','tools/object_search.sh')

def source_inventory(root):
 """Take a same-scope inventory; unreadable or missing inputs fail closed."""
 root=Path(root)
 paths={root/name for name in SOURCE_FIXED}
 errors={}
 for group in SOURCE_GROUPS:
  directory=root/group
  if not directory.is_dir():
   errors[group]='source directory missing or unreadable'
   continue
  def scan_error(exc):
   path=Path(exc.filename) if exc.filename else directory
   try:name=str(path.relative_to(root))
   except ValueError:name=group
   errors[name]=type(exc).__name__
  try:
   for folder,_,names in os.walk(directory,onerror=scan_error):
    paths.update(Path(folder)/name for name in names if name.endswith('.py'))
  except OSError as exc:errors[group]=type(exc).__name__
 hashes={}
 for path in sorted(paths):
  name=str(path.relative_to(root))
  try:hashes[name]=hashlib.sha256(path.read_bytes()).hexdigest()
  except OSError as exc:errors[name]=type(exc).__name__
 return hashes,errors

def compare_inventories(before,after,before_errors=None,after_errors=None):
 """Compare whole path sets and hashes, without treating scan errors as clean."""
 added=sorted(after.keys()-before.keys())
 removed=sorted(before.keys()-after.keys())
 modified=sorted(name for name in before.keys() & after.keys() if before[name]!=after[name])
 errors={'before':dict(before_errors or {}),'after':dict(after_errors or {})}
 changed=sorted(set(added+removed+modified))
 failed=bool(changed or errors['before'] or errors['after'])
 return {'name':'source_unchanged','status':'failed' if failed else 'passed',
         'changed_paths':changed,'added_paths':added,'removed_paths':removed,
         'modified_paths':modified,'inventory_errors':errors,
         'reason':'校验期间源码或清单变化，或清单读取失败；结果不是冻结版本' if failed else '校验期间源码路径及内容未变化'}

def main():
 p=argparse.ArgumentParser(description=__doc__)
 p.add_argument('--run',action='store_true',help='Explicitly run offline checks after user authorization')
 p.add_argument('--output',type=Path,help='New output directory; refuses existing paths')
 a=p.parse_args()
 if not a.run:
  print('未执行任何检查。获准测试后：python3 tools/validation/foundation.py --run')
  return 0
 output=(a.output or ROOT/'logs/acceptance'/('foundation_'+time.strftime('%Y%m%d_%H%M%S'))).resolve()
 output.mkdir(parents=True,exist_ok=False)
 started=time.time();results=[]
 groups=SOURCE_GROUPS
 fingerprints,baseline_errors=source_inventory(ROOT)
 files=[ROOT/name for name in fingerprints]
 final_fingerprints=None
 def save(complete=False):
  report={'started_unix_s':started,'updated_unix_s':time.time(),'checks':results,'source_sha256':fingerprints,'source_sha256_after':final_fingerprints,'complete':complete,'all_passed':complete and bool(results) and all(r['status']=='passed' for r in results),'robot_motion_tested':False,'browser_behavior_tested':False,'hardware_tested':False,'scope':'framework/runtime/tasks AST and pytest unit/fake-process/temporary localhost HTTP tests; camera, voice and skills suites not covered','isolation':'Tests use fakes and temporary resources; OS network/device sandbox is not enforced. Review new tests before adding them.'}
  tmp=output/'report.tmp';tmp.write_text(json.dumps(report,ensure_ascii=False,indent=2));tmp.replace(output/'report.json')
 def command(name,argv,pytest_group=False):
  log=output/(name+'.log')
  junit=output/(name+'.xml') if pytest_group else None
  if junit is not None:argv=argv+['--junitxml='+str(junit)]
  try:
   with log.open('wb') as f:r=subprocess.run(argv,cwd=ROOT,stdout=f,stderr=subprocess.STDOUT,timeout=180,env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1'))
   status='passed' if r.returncode==0 else 'failed';code=r.returncode
  except (OSError,subprocess.TimeoutExpired) as e:
   status='failed';code=None
   with log.open('a') as f:f.write('\n'+str(e))
  row={'name':name,'status':status,'exit_code':code,'log':str(log)}
  if junit is not None:
   # Pytest's successful exit also permits skips; record them explicitly and
   # refuse to call the suite fully passed when any checks were skipped.
   try:
    suites=ET.parse(junit).getroot().iter('testsuite')
    counts={key:0 for key in ('tests','failures','errors','skipped')}
    for suite in suites:
     for key in counts:counts[key]+=int(suite.attrib.get(key,'0'))
    row.update(counts);row['junit_xml']=str(junit)
    if not counts['tests'] or counts['failures'] or counts['errors']:
     row['status']='failed'
    elif counts['skipped'] and row['status']=='passed':
     row['status']='incomplete';row['reason']='部分测试跳过；详见日志'
   except (OSError,ET.ParseError,ValueError):
    row['status']='failed';row['reason']='pytest 结果缺失或格式无效'
  results.append(row);save()
 syntax_errors=[]
 for f in files:
  if f.suffix=='.py':
   try:ast.parse(f.read_text(),filename=str(f))
   except (SyntaxError,UnicodeError,OSError) as e:syntax_errors.append(str(e))
 (output/'python_syntax.log').write_text('\n'.join(syntax_errors) or 'Python AST syntax passed\n')
 results.append({'name':'python_syntax','status':'failed' if syntax_errors else 'passed','log':str(output/'python_syntax.log')});save()
 command('shell_syntax',['bash','-n','tools/runtime.sh','tools/object_search.sh'])
 gjs=shutil.which('gjs')
 if gjs:
  try:
   with tempfile.TemporaryDirectory(prefix='foundation-js-') as tmp:
    check=Path(tmp)/'syntax.js';check.write_text('new Function('+json.dumps((ROOT/'tools/tasks/task.js').read_text())+'); print("syntax passed");')
    command('javascript_syntax',[gjs,str(check)])
  except OSError as e:
   results.append({'name':'javascript_syntax','status':'failed','reason':str(e)});save()
 else:
  results.append({'name':'javascript_syntax','status':'unavailable','reason':'gjs unavailable; not installed automatically'});save()
 if syntax_errors:
  results.append({'name':'unit_suites','status':'not_run','reason':'Python syntax errors; fix before importing suites'});save()
 else:
  for group in groups:
   command(group.split('/')[-1]+'_tests',[sys.executable,'-m','pytest','-q','-ra','--import-mode=importlib',group+'/tests'],pytest_group=True)
 final_fingerprints,final_errors=source_inventory(ROOT)
 results.append(compare_inventories(fingerprints,final_fingerprints,baseline_errors,final_errors))
 save(complete=True);print('报告：',output/'report.json')
 return 0 if all(r['status']=='passed' for r in results) else 1
if __name__=='__main__':raise SystemExit(main())
