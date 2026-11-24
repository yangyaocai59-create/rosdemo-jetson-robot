"""Bounded receipt statistics; diagnostic only, no sensor control or retries."""
def valid_stamp(value):
 return isinstance(value,int) and not isinstance(value,bool) and value>0

class StreamTiming:
 def __init__(self):self.rows={}
 def observe(self,key,monotonic_s,received_ros_ns,source_ns=None):
  r=self.rows.setdefault(key,{'count':0,'first':monotonic_s,'last':monotonic_s,'max_gap_s':0.,'duplicates':0,'regressions':0,'invalid_stamps':0,'source':None,'latency_s':None,'max_latency_s':None})
  if r['count']:r['max_gap_s']=max(r['max_gap_s'],monotonic_s-r['last'])
  r['count']+=1;r['last']=monotonic_s
  if not valid_stamp(source_ns):
   r['invalid_stamps']+=1;r['latency_s']=None;r['source']=None;return
  previous=r['source']
  if previous is not None:
   r['duplicates']+=int(source_ns==previous);r['regressions']+=int(source_ns<previous)
  r['source']=source_ns;r['latency_s']=(received_ros_ns-source_ns)/1e9
  r['max_latency_s']=r['latency_s'] if r['max_latency_s'] is None else max(r['max_latency_s'],r['latency_s'])
 def summary(self,monotonic_s,ros_ns):
  output={}
  for key,r in self.rows.items():
   span=r['last']-r['first'];rate=(r['count']-1)/span if r['count']>1 and span>0 else None
   output[key]={'receive_age_s':round(monotonic_s-r['last'],3),'samples':r['count'],'sample_span_s':round(span,3),'received_hz':round(rate,2) if rate is not None else None,'max_receive_gap_s':round(r['max_gap_s'],3),'last_source_stamp_ns':r['source'],'source_age_s':round((ros_ns-r['source'])/1e9,3) if r['source'] is not None else None,'last_header_to_receive_s':r['latency_s'],'max_header_to_receive_s':r['max_latency_s'],'duplicate_source_stamps':r['duplicates'],'regressed_source_stamps':r['regressions'],'missing_or_invalid_source_stamps':r['invalid_stamps'],'frequency_is_short_window_estimate':True,'latency_is_network_only':False}
  return output
