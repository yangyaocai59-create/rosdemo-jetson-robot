"""Human-facing motor-bus diagnostic; never estimates battery state of charge."""
import math
import time

def assess(sample,now=None):
 now=time.time() if now is None else now
 base={'status':'unavailable','message':'尚无新鲜电机母线诊断，无法判断电池余量','automatic_motion':False,'soc_known':False}
 if not isinstance(sample,dict):return base
 stamp=sample.get('received_unix_s');values=sample.get('values')
 if isinstance(stamp,bool) or not isinstance(stamp,(int,float)) or not math.isfinite(stamp) or not isinstance(values,dict):return base
 age=now-stamp
 if age<0 or age>2:return dict(base,status='stale',message='电机母线诊断已过期，不能判断当前电压或电池余量')
 try:
  flags=int(values['flags']);state=int(values['state']);mv=int(values['motor_bus_mv'])
  low=int(values.get('low_threshold_mv',0));critical=int(values.get('critical_threshold_mv',0))
 except (KeyError,ValueError,TypeError,OverflowError):return base
 if not 0<=flags<=255 or not 0<=state<=5 or not 0<=mv<=100000 or low<0 or critical<0:return base
 result=dict(base,receive_age_s=round(age,3),voltage_v=mv/1000 if flags&1 else None,
             threshold_enabled=bool(flags&2),low_threshold_v=low/1000 if low else None,
             critical_threshold_v=critical/1000 if critical else None)
 if not flags&1 or flags&16 or state==5:
  return dict(result,status='measurement_fault',message='电机母线测量异常；请检查供电和诊断，不能推算电池余量')
 if state==4 or flags&8:
  return dict(result,status='reported_critical',message='底盘报告电机母线严重低压；请现场检查供电和阈值，不能据此推算电池余量')
 if state==3 or flags&4:
  return dict(result,status='reported_low',message='底盘报告电机母线低压；请现场检查供电和阈值，不能据此推算电池余量')
 if state==1 or not flags&2:
  return dict(result,status='monitor_only',message='仅监测降压后的电机母线；低压阈值未启用或未确认，不能推算电池余量')
 return dict(result,status='reported_normal',message='底盘未报告母线低压；这不代表电池电量充足')
