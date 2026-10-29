"""Finite mapping process owner; no velocity commands, old-map reuse or retries."""
import argparse,json,os,signal,subprocess,time
from pathlib import Path

def outcome(r):
 if not r.get('stopped_verified'):return {'code':'stop_unverified','message':'建图任务结束，但停车尚未确认，请现场检查'}
 if r.get('error'):return {'code':'failed','message':'建图收尾发生错误，请查看任务日志；不能判为成功'}
 if r.get('cancelled'):return {'code':'interrupted','message':'建图已取消并停车；地图保存状态请查看结果'}
 if not r.get('saved'):return {'code':'save_failed','message':'已停车，但地图未成功保存'}
 if not r.get('returned'):return {'code':'return_failed','message':'地图已保存，但返航未完成，车辆已停车'}
 if r.get('mapping_complete'):return {'code':'success','message':'建图完成，地图已保存，已返回起点并停车'}
 return {'code':'partial','message':'可安全探索部分已保存并返航停车，仍有未完成区域或达到时间上限'}

def mapping_status(s):
 phase=s.get('state','WAITING_INPUTS')
 if phase.startswith('RETURN') or s.get('return_state')=='IN_PROGRESS':return 'returning','正在返回本轮建图起点'
 if phase=='SAVING':return 'saving','正在保存地图'
 if phase=='STOPPING':return 'stopping','正在确认停车'
 if phase in ('WAITING_INPUTS','STARTING','ARMING','PAUSED'):return 'preparing','正在检查建图输入和安全条件'
 if phase in ('FAULT','PARTIAL','DONE'):return 'finalizing','正在核对地图、返航和停车结果'
 return 'mapping','正在建图'

def owns_state(states,session):
 return bool(states and states[-1].get('session_directory')==str(session))

def atomic(path,value):
 temp=path.with_suffix('.tmp');temp.write_text(json.dumps(value,ensure_ascii=False,indent=2));temp.replace(path)

def main():
 p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--mode',choices=['room','rectangle'],default='room');p.add_argument('--forward',type=float,default=6);p.add_argument('--left',type=float,default=1);p.add_argument('--right',type=float,default=9);a=p.parse_args()
 a.output.mkdir(parents=True,exist_ok=False);name='web_'+a.output.name
 script=Path(__file__).resolve().parents[1]/'room_mapping.sh'
 session=Path.home()/'rosdemo_room_sessions'/name
 cmd=['bash',str(script),'run','--name',name,'--real','--return-to-start']
 cmd+=['--mode','room'] if a.mode=='room' else ['--forward',str(a.forward),'--left',str(a.left),'--right',str(a.right)]
 cancelled=False
 def cancel(*_):
  nonlocal cancelled
  cancelled=True
 signal.signal(signal.SIGINT,cancel);signal.signal(signal.SIGTERM,cancel)
 child=None;error=None;raw={};cancel_at=None;stop_future=None
 import rclpy
 from std_msgs.msg import String
 from std_srvs.srv import Trigger
 from rclpy.qos import QoSProfile,DurabilityPolicy
 rclpy.init(args=[]);n=rclpy.create_node('mapping_task_adapter');states=[];state_received=[0.]
 def receive(message):
  try:value=json.loads(message.data)
  except (ValueError,TypeError):return
  if not isinstance(value,dict):return
  states[:]=[value];state_received[0]=time.monotonic()
 sub=n.create_subscription(String,'/auto_mapping/state',receive,QoSProfile(depth=1,durability=DurabilityPolicy.TRANSIENT_LOCAL))
 finish=n.create_client(Trigger,'/auto_mapping/finish')
 try:
  if cancelled:raise RuntimeError('任务在启动前已取消')
  child=subprocess.Popen(cmd,start_new_session=True);deadline=time.monotonic()+960
  while True:
   rclpy.spin_once(n,timeout_sec=.2)
   if owns_state(states,session) and time.monotonic()-state_received[0]<2.5:
    state,message=mapping_status(states[-1]);atomic(a.output/'status.json',{'state':state,'message':message,'updated_unix_s':time.time(),'source':states[-1]})
   if (session/'result.json').exists():raw=json.loads((session/'result.json').read_text());break
   if child.poll() is not None:raise RuntimeError(f'建图进程退出：{child.returncode}，详见任务日志')
   if time.monotonic()>deadline:cancelled=True;error='建图总时限超过16分钟，正在停止'
   if cancelled:
    if cancel_at is None:cancel_at=time.monotonic()
    if stop_future is None and owns_state(states,session) and finish.service_is_ready():stop_future=finish.call_async(Trigger.Request())
    if time.monotonic()-cancel_at>40:raise RuntimeError('取消后未取得最终结果，停车需现场确认')
 except Exception as exc:error=str(exc)
 finally:
  if child and child.poll() is None:
   os.killpg(child.pid,signal.SIGINT)
   try:child.wait(timeout=12)
   except subprocess.TimeoutExpired:
    os.killpg(child.pid,signal.SIGTERM)
    try:child.wait(timeout=5)
    except subprocess.TimeoutExpired:
     error='子进程仍未退出，停车需现场确认';raw['stopped_verified']=False
  # Never infer stop from process exit; use mapper's fresh feedback evidence.
  result={'task':'map_room','error':error,'cancelled':cancelled,'saved':raw.get('saved',False),'mapping_complete':raw.get('mapping_complete',False),'returned':raw.get('return_state')=='SUCCEEDED','stopped_verified':raw.get('stopped_verified',False),'session_directory':str(session),'map_prefix':(raw.get('last_save') or {}).get('map_prefix'),'mapping_result':raw,'photo':None}
  result['outcome']=outcome(result);atomic(a.output/'result.json',result)
  n.destroy_node();rclpy.try_shutdown()
if __name__=='__main__':main()
