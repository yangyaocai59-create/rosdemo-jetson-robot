"""Read-only Linux resource telemetry, no dependency on ROS or GPU packages."""
import os,shutil,time
from pathlib import Path
from framework.policy import POLICY
def collect(root=Path.home()):
 mem={}
 for line in Path('/proc/meminfo').read_text().splitlines():
  key,value=line.split(':',1);mem[key]=int(value.strip().split()[0])*1024
 disk=shutil.disk_usage(root);temps={};unavailable=[]
 for p in Path('/sys/class/thermal').glob('thermal_zone*'):
  try:temps[(p/'type').read_text().strip()]=round(int((p/'temp').read_text())/1000,1)
  except (OSError,ValueError,TypeError):unavailable.append(p.name)
 free=disk.free/1024**3;avail=mem.get('MemAvailable',0)/1024**2;warnings=[];policy=POLICY['resources']
 if free<policy['min_disk_free_gib']:warnings.append('磁盘空间不足，先备份并整理数据再提交新任务')
 if avail<policy['memory_warning_available_mib']:warnings.append('可用内存偏低，建议关闭不需要的预览和开发工具')
 if temps and max(temps.values())>policy['temperature_warning_c']:warnings.append('温度偏高，请检查散热')
 return {'checked_unix_s':time.time(),'memory_available_mib':round(avail),'memory_total_mib':round(mem.get('MemTotal',0)/1024**2),'disk_free_gib':round(free,2),'temperature_c':temps,'temperature_unavailable':unavailable,'load_average':list(os.getloadavg()),'warnings':warnings,'disk_ready':free>=policy['min_disk_free_gib'],'battery':{'status':'not_sampled','thresholds_verified':False},'motion_submitted':False}
