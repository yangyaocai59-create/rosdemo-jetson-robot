#!/usr/bin/env python3
"""只读维护报告：配置差异和数据占用；不会启动节点或清理文件。"""
import argparse,json,sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from framework.policy import ROOT
from framework.config_audit import compare_receipt,installed_resources
from framework.storage_audit import inventory

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--receipt',type=Path,help='可选*.launch.json；不读取日志正文')
    parser.add_argument('--output',type=Path,help='新报告路径，拒绝覆盖现有文件')
    args=parser.parse_args()
    paths=[('ROS日志',Path.home()/'.ros/log'),('编译日志',ROOT/'log'),
           ('验收证据',ROOT/'logs'),('地图与会话',Path.home()/'rosdemo_room_sessions'),
           ('任务与配置',Path.home()/'rosdemo_tasks')]
    result={'schema_version':1,'created_unix_s':time.time(),'installed_resources':installed_resources(ROOT),
            'storage':[dict(inventory(path),category=label) for label,path in paths],
            'motion_submitted':False,'files_deleted':0,'runtime_parameters_queried':False,
            'retention_policy':'全部保留。文件年龄不是可删除依据；运行日志须确认关闭并备份，地图/照片/任务/验收证据不自动清理。'}
    if args.receipt:
        try:result['launch_inputs']=compare_receipt(ROOT,json.loads(args.receipt.expanduser().read_text()))
        except (OSError,ValueError) as exc:result['launch_inputs']={'status':'unreadable','error_type':type(exc).__name__}
    text=json.dumps(result,ensure_ascii=False,indent=2)+'\n'
    if args.output:
        with args.output.expanduser().open('x') as stream:stream.write(text)
        print(args.output)
    else:print(text,end='')
if __name__=='__main__':main()
