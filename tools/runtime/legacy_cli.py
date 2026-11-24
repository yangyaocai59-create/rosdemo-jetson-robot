#!/usr/bin/env python3
"""Translate supported legacy motion commands into task-manager requests."""
import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from runtime import task_client


def mapping_args(argv):
    p=argparse.ArgumentParser(description='旧建图命令转交统一任务管理器；不支持的选项不会被忽略。')
    p.add_argument('--mode',choices=('room','rectangle'))
    p.add_argument('--forward',type=float);p.add_argument('--left',type=float);p.add_argument('--right',type=float)
    p.add_argument('--real',action='store_true',required=True)
    p.add_argument('--return-to-start',action='store_true')
    a=p.parse_args(argv)
    corner=any(x is not None for x in (a.forward,a.left,a.right))
    if corner and (a.forward is None or a.right is None or a.mode=='room'):
        p.error('矩形范围需要同时指定 --forward 和 --right，不能与 --mode room 同用')
    if a.mode=='rectangle' and not corner:
        p.error('矩形范围需要明确 --forward 和 --right')
    result=['map','--mode','rectangle' if corner else 'room','--confirm']
    if corner:
        result+=['--forward',str(a.forward),'--left',str(a.left if a.left is not None else 0),
                 '--right',str(a.right)]
    return result


def main(argv=None):
    values=list(sys.argv[1:] if argv is None else argv)
    if not values:raise SystemExit('需要 map 或 search')
    mode=values.pop(0)
    if mode=='map':args=mapping_args(values)
    elif mode=='search':
        if values:raise SystemExit('旧寻物入口不接受额外参数')
        if any(os.environ.get(k) for k in ('ROSDEMO_SEARCH_OUTPUT','ROSDEMO_RECOVERY_RESULT','ROSDEMO_SEARCH_OPERATION')):
            raise SystemExit('外部寻物入口不接受执行器内部环境参数；请使用统一任务接口')
        args=['find','--target',os.environ.get('ROSDEMO_SEARCH_TARGET','bottle'),'--confirm']
    else:raise SystemExit('未知入口')
    print('已转交统一任务管理器；请先启动任务网页并确认现场。任务继续在后台运行，关闭本终端不会停车。',flush=True)
    return task_client.main(args)


if __name__=='__main__':raise SystemExit(main())
