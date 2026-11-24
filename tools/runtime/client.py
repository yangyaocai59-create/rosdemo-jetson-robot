#!/usr/bin/env python3
"""Local client for the authenticated task/runtime service; no shell payloads."""
import argparse,json,sys,urllib.request,urllib.error
from pathlib import Path
p=argparse.ArgumentParser();s=p.add_subparsers(dest='command',required=True)
s.add_parser('status');m=s.add_parser('mode');m.add_argument('mode',choices=['standby','maintenance','mapping','localization','search'])
c=s.add_parser('check');c.add_argument('task',choices=['find_bottle','map_room','return_home'],default='find_bottle',nargs='?')
a=p.parse_args();root=Path.home()/'rosdemo_tasks'
try:
 token=(root/'access_token').read_text().strip()
 body={'mode':a.mode} if a.command=='mode' else {'task':a.task} if a.command=='check' else None
 path='runtime/mode' if a.command=='mode' else 'preflight' if a.command=='check' else 'runtime'
 req=urllib.request.Request('http://127.0.0.1:8083/api/v1/'+path,data=json.dumps(body).encode() if body else None,headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'})
 with urllib.request.urlopen(req,timeout=180) as f:print(json.dumps(json.load(f),ensure_ascii=False,indent=2))
except urllib.error.HTTPError as e:print(e.read().decode(),file=sys.stderr);sys.exit(1)
except (OSError,ValueError) as e:print('服务不可用，请先运行 bash ~/rosdemo_jetson_ws/tools/runtime.sh serve。'+str(e),file=sys.stderr);sys.exit(1)
