# XVF3800 中文语音开发记录

驱动已由snd-usb-audio提供，不刷固件、不装树莓派驱动。
下载并安装sherpa-onnx 2.0.1及NumPy 2.2.6于独立.venv-voice。
模型为中文Zipformer Small CTC INT8 2025-04-01，26342340字节。
10项离线测试通过，官方样例实际解码正确，耗时与资源记录见
logs/acceptance/voice_20261028/official_sample.json。
按用户要求没有调用麦克风进行录音测试，没有播放声音，没有发运动任务。
网页空闲重启后，GET voice/info显示ready=true、continuous_listening=false、
automatic_motion=false；GET status显示current=null。未调用POST录音或POST任务。
网页明确录音6秒、识别后确认；提案30秒过期。仅三个白名单动作，否定、
模糊、未知句不执行。播报模型尚未安装，等待独立USB扬声器。
现场ASR效果、USB音箱播放、语音触发实车流程均未验收。
