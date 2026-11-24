#!/usr/bin/env python3
"""Local read-only report; excludes tokens, raw images/audio and old target positions."""
import argparse,json,sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from framework.system_status import collect
from framework.evidence import fingerprint
from framework.world import read_object,snapshot
p=argparse.ArgumentParser();p.add_argument('--output',type=Path);a=p.parse_args()
state=read_object(Path.home()/'rosdemo_tasks/manager.json');current=state.get('current') or {};r=current.get('result') or {}
report={'system':collect(),'configuration':fingerprint(),'task':{'id':current.get('id'),'state':current.get('state'),'outcome':current.get('outcome'),'stopped_verified':r.get('stopped_verified'),'returned':r.get('returned'),'failure':r.get('failure')},'world':snapshot(Path.home()/'rosdemo_tasks'),'motion_submitted':False}
if a.output:
 with a.output.expanduser().open('x') as f:json.dump(report,f,ensure_ascii=False,indent=2)
 print(a.output)
else:print(json.dumps(report,ensure_ascii=False,indent=2))
