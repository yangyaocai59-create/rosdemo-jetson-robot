# XVF3800 中文语音入口

> 当前本地优化版操作入口：`docs/architecture/FRAMEWORK_CURRENT.md`；未提交Git，新增能力仍待实车验收。语音当前为固定6秒，历史自动句末结束说明不适用。

## 当前方案

- USB Audio内核驱动，设备 `hw:CARD=Array,DEV=0`，16kHz S16_LE双通道。
- 选择channel=1（右声道）。依据厂商USB固件默认映射，右声道为ASR自动选束输出；未读取/更改设备内部路由或刷固件，若固件配置与默认不同需另核对。
- SenseVoice Small INT8，sherpa-onnx OfflineRecognizer，指定普通话zh，CPU最多2线程。
- 复用`.venv-voice`，仅numpy和sherpa-onnx/core。没有安装PyTorch/CUDA/FunASR，也不新增第二个虚拟环境。
- 启动脚本移除PYTHONPATH/PYTHONHOME，避免继承ROS环境。依赖锁定文件仅含独立环境需要的3项，不混入系统ROS包。
- 旧Zipformer模型和归档在新模型文件推理通过后删除；不保留两套运行模型。历史验收记录保留用于追溯。

## 使用

**Jetson终端（可SSH）**：
```bash
bash ~/rosdemo_jetson_ws/tools/voice.sh listen
```
当前固定录音6秒。一次说一个任务。例如“帮我找一下瓶子”或“给这个房间建个地图”。句末提前结束是禁用的实验选项。
命令只输出文本和任务提案，不启动任何机器人任务。无需背完整口令，“找瓶子”已包含拍照及返航。
识别后必须确认，乱码、否定句、引用句、互相冲突的多个任务不执行。不再用旧模型错字别名猜测。
输入音频仅在内存中处理，不保存、不上传。输出input_signal的电平和削波比例供诊断，不冒充识别置信度。

**PC浏览器**：Jetson运行 `bash ~/rosdemo_jetson_ws/tools/task_web.sh url` 获取完整网页地址，在PC打开。
点击录音，对小车麦克风说话，查看复述后确认。网页不会录PC麦克风。
提案30秒过期；确认建图/搜索还需原有设备、定位和现场门控。紧急情况不等待语音，使用现场急停。

## 接口与限制

`GET /api/v1/voice/info`读取当前模型及通道；`POST /api/v1/voice/listen {}`仅返回提案，motion_submitted=false。
语音支持map_room/find_bottle/cancel/status/unknown，requires_confirmation=true。不直接调用任务管理器。
没有持续唤醒或自由聊天模型，不执行任意shell命令，不独立实现导航。
播报消费任务events，默认关闭；本地中文TTS及扬声器接入流程见 `tools/voice/SPEAKER.md`。扬声器尚未实测，不假定独立USB扬声器的回声参考可用。
默认每次加载模型，识别完释放内存；文件推理通过不能等同真实远场/电机噪声环境验收。

已有PCM16 WAV离线识别（8–48kHz、最长30秒）：
```bash
bash ~/rosdemo_jetson_ws/tools/voice.sh file /实际路径/语音.wav
```
双通道文件读取同一配置通道，单通道读取唯一通道。

## 来源

- https://github.com/respeaker/reSpeaker_XVF3800_USB_4MIC_ARRAY/blob/master/host_control/README.md
- https://k2-fsa.github.io/sherpa/onnx/sense-voice/pretrained.html
- 模型来源、本地文件SHA256见models/voice/manifest.json。哈希用于本地完整性追溯，不等同签名验证。
- requirements.lock.txt为可复现依赖；必要时在隔离环境安装，不修改系统Python。

## 2026-10-29 句末检测

增加Silero VAD辅助模型（643854字节），仍复用sherpa-onnx，不增加Python依赖或另一套ASR。
使用右声道、512样本窗口、0.8秒句末静音；保留前部音频避免切掉首字。
无语音不调用ASR；达到6秒仍未检测到完整句末时仅显示转写、不给可执行提案。
USB断流/异常EOF不会当作说话结束；录音器超时或退出时回收所属子进程。
file命令仍直接处理已有音频，不改变离线转写行为。
此策略尚待真人确认短句是否会提前结束；中途停顿超过0.8秒可能被视为句末。

## 现场反馈修正（2026-10-29）
用户反馈句末检测漏检，已将early_endpoint设为false，恢复此前实录通过的固定6秒录音。SenseVoice和右声道不变；不经VAD过滤，仍需确认才执行。上述句末检测现为禁用实验选项，尚未通过实录验收。
