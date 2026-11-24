#!/usr/bin/env python3
"""CLI adapter for the existing authenticated task manager; no ROS publisher."""
import argparse
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

def main(argv=None):
 p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='command',required=True)
 m=sub.add_parser('map');m.add_argument('--mode',choices=('room','rectangle'),default='room');m.add_argument('--forward',type=float,default=6);m.add_argument('--left',type=float,default=1);m.add_argument('--right',type=float,default=9)
 s=sub.add_parser('find');s.add_argument('--target',choices=('bottle','apple','cup','book'),default='bottle')
 for parser in (m,s):parser.add_argument('--confirm',action='store_true');parser.add_argument('--request-id')
 c=sub.add_parser('cancel');c.add_argument('--task-id',required=True)
 q=sub.add_parser('request-status');q.add_argument('--request-id',required=True)
 a=p.parse_args(argv)
 if a.command in ('map','find') and not a.confirm:p.error('提交真实任务需要显式 --confirm 并先核对现场及就绪')
 request_id=a.request_id or uuid.uuid4().hex if a.command in ('map','find') else None
 if a.command=='map':
  body={'task':'map_room','request_id':request_id,'allow_motion':True,'new_map_confirmed':True,'mapping':{'mode':a.mode,'forward':a.forward,'left':a.left,'right':a.right}}
 elif a.command=='find':body={'task':'find_object','target':a.target,'allow_motion':True,'request_id':request_id}
 elif a.command=='cancel':body={'task_id':a.task_id}
 else:body=None
 try:
  token=(Path.home()/'rosdemo_tasks/access_token').read_text().strip()
  if request_id:print('请求编号：'+request_id+'；如超时先核对请求状态，不要换编号重复提交。',flush=True)
  path=('requests/status?'+urllib.parse.urlencode({'id':a.request_id}) if a.command=='request-status'
        else 'cancel' if a.command=='cancel' else 'tasks')
  req=urllib.request.Request('http://127.0.0.1:8083/api/v1/'+path,data=json.dumps(body,allow_nan=False).encode() if body is not None else None,headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'})
  with urllib.request.urlopen(req,timeout=60) as f:print(json.dumps(json.load(f),ensure_ascii=False,indent=2))
 except urllib.error.HTTPError as exc:print(exc.read().decode(errors='replace'),file=sys.stderr);return 1
 except (OSError,ValueError) as exc:print('请求未确认：'+str(exc)+'。先查询原请求编号，避免重复提交。',file=sys.stderr);return 1
 return 0

if __name__=='__main__':raise SystemExit(main())
