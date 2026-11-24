"""Exercise the browser submission bookkeeping without network or robot motion."""
import shutil
import subprocess
from pathlib import Path

import pytest


def test_ambiguous_failures_preserve_request_identity(tmp_path):
    gjs = shutil.which('gjs')
    if not gjs:
        pytest.skip('gjs unavailable')
    source = (Path(__file__).resolve().parents[1]/'task.js').read_text()
    function = next(line for line in source.splitlines() if line.startswith('async function submitTask('))
    script = '''
let unresolvedRequest='';
let storage={};
let sessionStorage={setItem:(k,v)=>storage[k]=v,removeItem:k=>delete storage[k]};
function showSubmission(){}
let status=409;
let attempts=0;
async function api(){attempts++;if(status==='malformed')return {duplicate:false};if(status==='ok')return {id:'task-123',duplicate:false};let e=new Error('request failed');e.status=status;throw e;}
''' + function + '''
(async()=>{
 for(const code of [400,401,403,404,409,422,429,500,undefined,'malformed']){
  status=code;
  try{await submitTask({request_id:'request-first'});}catch(e){}
  if(unresolvedRequest!=='request-first'||storage.robotPendingRequest!=='request-first')throw Error(String(code)+' lost original request');
 }
 const before=attempts;
 try{await submitTask({request_id:'request-second'});}catch(e){}
 if(attempts!==before||unresolvedRequest!=='request-first')throw Error('new request bypassed unresolved ID');
 status='ok';await submitTask({request_id:'request-first'});
 if(unresolvedRequest!==''||storage.robotPendingRequest!==undefined)throw Error('valid receipt did not clear unresolved request');
 print('submission behavior OK');
})().catch(e=>{printerr(e.message);imports.system.exit(1);});
'''
    path=tmp_path/'check.js'
    path.write_text(script)
    result=subprocess.run([gjs,str(path)],capture_output=True,text=True,timeout=5)
    assert result.returncode==0, result.stderr
    assert 'submission behavior OK' in result.stdout


def test_pending_request_warning_discloses_tab_local_scope():
    html = (Path(__file__).resolve().parents[1] / 'index.html').read_text()
    assert 'id="submissionStorageNote"' in html
    assert '仅存于当前浏览器标签页' in html
    assert '请保持该标签页打开' in html
    assert '设备不会同步' in html
    assert '不能依靠此页面跨客户端防止重复提交' in html
    assert '确认现场停车并核对服务端任务记录' in html
