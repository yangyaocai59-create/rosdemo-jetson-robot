"""Finite mapping process owner; no velocity commands, old-map reuse or retries."""
import argparse,json,os,signal,subprocess,time,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from framework.executor_status import progress
from framework.result_contract import bind_task_id
from framework.result_contract import cleanup_incomplete
from framework.live_telemetry import capture as capture_live_telemetry
from tasks.mapping_process import finish_mapping_child
from framework.mapping_result import mapping_error,mapping_cleanup_errors,mapping_status,mapping_terminal

def outcome(r):
 if r.get('stopped_verified') is not True:return {'code':'stop_unverified','message':'建图任务结束，但停车尚未确认，请现场检查'}
 if cleanup_incomplete(r):return {'code':'handoff_unconfirmed','message':'停车反馈已确认，但控制权交接未确认；请核对任务和现场状态'}
 if r.get('error'):return {'code':'failed','message':'建图或返航发生错误，车辆已停车；请查看原始原因'}
 if r.get('cancelled') is True:return {'code':'interrupted','message':'建图已取消并停车；地图保存状态请查看结果'}
 if r.get('saved') is not True:return {'code':'save_failed','message':'已停车，但地图未成功保存'}
 if r.get('returned') is not True:return {'code':'return_failed','message':'地图已保存，但返航未完成，车辆已停车'}
 if r.get('mapping_complete') is True:return {'code':'success','message':'建图完成，地图已保存，已返回起点并停车'}
 return {'code':'partial','message':'可安全探索部分已保存并返航停车，仍有未完成区域或达到时间上限'}

def owns_state(states,session):
 return bool(states and states[-1].get('session_directory')==str(session))

def atomic(path,value):
 temp=path.with_suffix('.tmp');temp.write_text(json.dumps(value,ensure_ascii=False,indent=2));temp.replace(path)

def main():
 if 'ROSDEMO_EXECUTOR_HEALTH_FD' in os.environ:
  raise RuntimeError('Managed mapping requires a prepared task-only executor; legacy full bringup is forbidden')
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
 from sensor_msgs.msg import JointState,LaserScan
 from std_srvs.srv import Trigger
 from rclpy.qos import QoSProfile,DurabilityPolicy,qos_profile_sensor_data
 rclpy.init(args=[]);n=rclpy.create_node('mapping_task_adapter');states=[];state_received=[0.]
 telemetry_rows={}
 def note(topic):telemetry_rows[topic]=[{'elapsed_s':time.monotonic()}]
 def receive(message):
  try:value=json.loads(message.data)
  except (ValueError,TypeError):return
  if not isinstance(value,dict):return
  states[:]=[value];state_received[0]=time.monotonic()
 sub=n.create_subscription(String,'/auto_mapping/state',receive,QoSProfile(depth=1,durability=DurabilityPolicy.TRANSIENT_LOCAL))
 telemetry_subs=[n.create_subscription(String,'/exploration/state',lambda _:note('/exploration/state'),QoSProfile(depth=1,durability=DurabilityPolicy.TRANSIENT_LOCAL)),
                 n.create_subscription(LaserScan,'/scan',lambda _:note('/scan'),qos_profile_sensor_data),
                 n.create_subscription(JointState,'/joint_states',lambda _:note('/joint_states'),qos_profile_sensor_data)]
 finish=n.create_client(Trigger,'/auto_mapping/finish')
 try:
  if cancelled:raise RuntimeError('任务在启动前已取消')
  child=subprocess.Popen(cmd,start_new_session=True);deadline=time.monotonic()+960
  while True:
   rclpy.spin_once(n,timeout_sec=.2)
   if owns_state(states,session) and time.monotonic()-state_received[0]<2.5:
    state,message=mapping_status(states[-1]);payload=progress(state,message,'mapping_adapter',os.environ.get('ROSDEMO_TASK_ID'));payload['source']=states[-1]
    payload['live_telemetry']=capture_live_telemetry(os.environ.get('ROSDEMO_TASK_ID'),telemetry_rows,time.monotonic(),payload['updated_unix_s']);atomic(a.output/'status.json',payload)
   if (session/'result.json').exists():raw=json.loads((session/'result.json').read_text());break
   if child.poll() is not None:raise RuntimeError(f'建图进程退出：{child.returncode}，详见任务日志')
   if time.monotonic()>deadline:cancelled=True;error='建图总时限超过16分钟，正在停止'
   if cancelled:
    if cancel_at is None:cancel_at=time.monotonic()
    if stop_future is None and owns_state(states,session) and finish.service_is_ready():stop_future=finish.call_async(Trigger.Request())
    if time.monotonic()-cancel_at>40:raise RuntimeError('取消后未取得最终结果，停车需现场确认')
 except Exception as exc:error=str(exc)
 finally:
  process_cleanup=finish_mapping_child(child)
  # Never infer stop from process exit; use mapper's fresh feedback evidence.
  process_errors=[] if process_cleanup.get('cleanup_verified') is True else [
   {'step':'mapping_process_group','error':process_cleanup.get('reason_code') or 'MAPPING_PROCESS_CLEANUP_UNCONFIRMED'}]
  result=mapping_terminal(raw,task_id=os.environ.get('ROSDEMO_TASK_ID'),session_directory=session,
                          error=error,cancelled=cancelled,cleanup_errors=process_errors)
  result['process_cleanup']=process_cleanup
  result=bind_task_id(result,os.environ.get('ROSDEMO_TASK_ID'))
  result['outcome']=outcome(result);atomic(a.output/'result.json',result)
  n.destroy_node();rclpy.try_shutdown()
if __name__=='__main__':main()
