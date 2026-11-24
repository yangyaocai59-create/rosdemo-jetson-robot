#!/usr/bin/env python3
"""Speaker commissioning commands. Never submits a robot task."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

from tts import CONFIG, ROOT, load_config

POLICY = ROOT/'config/robot_policy.json'
LOCK = Path('/tmp')/f'rosdemo-voice-{os.getuid()}.lock'

def write_config(path, value):
    temp = path.with_name(path.name + '.speech.tmp')
    try:
        temp.write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n')
        os.replace(temp, path)
    finally:
        if temp.exists():temp.unlink()

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('status')
    p = sub.add_parser('render');p.add_argument('--output', required=True, type=Path);p.add_argument('--text', default='正在建图，请稍候。')
    p = sub.add_parser('test');p.add_argument('--device', required=True);p.add_argument('--text', default='语音播报测试，车辆保持静止。')
    p = sub.add_parser('enable');p.add_argument('--device', required=True)
    sub.add_parser('disable')
    args = parser.parse_args()
    c = load_config()
    if args.command == 'status':
        policy = json.loads(POLICY.read_text())
        print(json.dumps({'enabled_on_next_service_start':policy['feedback']['speech_output_enabled'], 'configured_device':c['device'], 'model_present':(c['model_path']/'zh_CN-xiao_ya-medium.onnx').is_file(), 'robot_motion':False}, ensure_ascii=False))
        subprocess.run(['aplay', '-l'], check=False)
        return
    if args.command in ('enable', 'disable'):
        policy = json.loads(POLICY.read_text())
        if args.command == 'enable':
            if not args.device.strip() or len(args.device)>128:raise ValueError('请输入有效的 ALSA 输出设备')
            config = json.loads(CONFIG.read_text());config['device'] = args.device;write_config(CONFIG, config)
            policy['feedback']['speech_output_enabled'] = True
        else:
            policy['feedback']['speech_output_enabled'] = False
        write_config(POLICY, policy)
        print('配置已保存；需正常重启任务网页服务后生效，不启动车辆。')
        return
    command = [str(ROOT/'.venv-voice/bin/python'), str(ROOT/'tools/voice/tts.py'), '--text', args.text]
    env = dict(os.environ, OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1', PYTHONNOUSERSITE='1')
    env.pop('PYTHONPATH', None);env.pop('PYTHONHOME', None)
    if args.command == 'render':
        subprocess.run(command+['--wav',str(args.output)], check=True, timeout=25, env=env)
        return
    if not args.device.strip() or len(args.device)>128:raise ValueError('请输入有效的 ALSA 输出设备')
    with LOCK.open('a') as lock:
        try:fcntl.flock(lock, fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise SystemExit('正在录音或播报，请稍后再试')
        with tempfile.TemporaryDirectory(prefix='rosdemo-tts-test-') as temp:
            wav = str(Path(temp)/'test.wav')
            subprocess.run(command+['--wav',wav], check=True, timeout=25, env=env)
            try:subprocess.run(['aplay','-q','-D',args.device,wav],check=True,timeout=65)
            finally:time.sleep(c['echo_cooldown_s'])

if __name__ == '__main__':
    main()
