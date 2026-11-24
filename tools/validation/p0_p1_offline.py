#!/usr/bin/env python3
"""One P0/P1 offline batch: fakes, local temporary HTTP and mocked UI only."""
import ast
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parents[2]
FILES=('tools/framework/schema_v1.py','tools/framework/lifecycle.py','tools/framework/executor_status.py',
       'tools/framework/result_contract.py','tools/framework/task_summary.py','tools/tasks/task_manager.py',
       'tools/tasks/server.py','tools/tasks/task.js','tools/camera/search_result.py',
       'tools/framework/tests/test_schema_v1.py','tools/tasks/tests/test_p1_contract.py',
       'tools/validation/tests/task_ui_state.js')

def main():
    output=ROOT/'logs'/'acceptance'/('p0_p1_contracts_'+time.strftime('%Y%m%d_%H%M%S'))
    output.mkdir(parents=True,exist_ok=False)
    results=[]
    def command(name,args):
        path=output/(name+'.log')
        try:
            with path.open('wb') as f:
                proc=subprocess.run(args,cwd=ROOT,stdout=f,stderr=subprocess.STDOUT,timeout=180,
                                    env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1'))
            code=proc.returncode
        except (OSError,subprocess.TimeoutExpired) as exc:
            code=None
            with path.open('a') as f:f.write('\n'+repr(exc))
        results.append({'name':name,'passed':code==0,'exit_code':code,'log':str(path)})
    errors=[]
    for name in FILES:
        if name.endswith('.py'):
            try:ast.parse((ROOT/name).read_text(),filename=name)
            except (SyntaxError,UnicodeError,OSError) as exc:errors.append(str(exc))
    (output/'syntax.log').write_text('\n'.join(errors) or 'Python AST syntax passed\n')
    results.append({'name':'python_ast','passed':not errors,'log':str(output/'syntax.log')})
    command('unit_and_temporary_http',[sys.executable,'-m','pytest','-q','--import-mode=importlib',
            'tools/framework/tests','tools/runtime/tests','tools/tasks/tests','tools/camera/tests',
            'tools/voice/tests/test_voice.py','tools/voice/tests/test_speech_output.py'])
    command('mock_ui',[sys.executable,'tools/validation/ui_state.py','--run'])
    hashes={name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in FILES}
    report={'schema_version':1,'created_unix_s':time.time(),'scope':'offline mocks and temporary localhost HTTP; no robot nodes or motion',
            'checks':results,'source_sha256':hashes,'all_passed':all(x['passed'] for x in results),
            'real_browser_tested':False,'hardware_tested':False,'motion_tested':False}
    (output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'report':str(output/'report.json'),'all_passed':report['all_passed']},ensure_ascii=False),flush=True)
    return 0 if report['all_passed'] else 1

if __name__=='__main__':raise SystemExit(main())
