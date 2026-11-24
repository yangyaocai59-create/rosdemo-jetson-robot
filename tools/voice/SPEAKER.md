# 本地任务语音播报

扬声器未到，目前自动播报关闭。已有本地 TTS、任务事件消费和录音互斥；任何语音播报都不会发送运动指令。网页显示的服务状态或成功调用播放设备，不代表人耳已听到声音。

任务提交、每分钟进度和经任务管理器确认的结果会播报。途中阶段细节保留在网页；部分地图、未确认停车、未返航等结果使用对应的任务原始结果，不改写为成功。播报按事件编号去重、过期和任务终态过滤；任务网页不打开时也由服务独立消费。服务重启不会重播历史消息。进程、配置或音频故障不会自动重试任务、清除故障或触发运动。

录音和播报使用同一进程间锁；播放结束后默认等待一秒再允许录音。此机制减少本机自听，不能保证扬声器回声被消除；语音识别仍须人工确认，硬件到位后要实测回声、音量与延迟。

播报软件区分合成、播放、超时和取消状态；播放失败或被抢占后仍等待冷却并保持录音锁。高优先级任务事件可中断本服务所属的旧播报，再按队列处理新消息；这只是播报调度，不是停车指令或急停替代。关闭网页服务时先请求任务取消，再等待语音子进程和冷却结束。网页所示“播放中”或进程成功退出均不代表扬声器已被听到。

## 模型和依赖

复用 `.venv-voice` 中的 sherpa-onnx 和 numpy；播放使用系统 `aplay`。中文模型 `vits-piper-zh_CN-xiao_ya-medium-int8` 存于 `models/tts/`，不提交 Git。来源及校验值见 `MODEL_SOURCE.md`。模型卡将训练数据列为**非商业用途**；商用前须核验授权或更换可商用的模型。

不接扬声器也可用以下命令仅生成 WAV，不播声音：

```bash
bash ~/rosdemo_jetson_ws/tools/voice_output.sh render --output /tmp/robot_voice.wav
```

## 扬声器到位后：Jetson 终端

1. 插入扬声器，查看列表：

```bash
bash ~/rosdemo_jetson_ws/tools/voice_output.sh status
```

`aplay -l` 展示的设备未必都连接扬声器。记下扬声器的 ALSA 卡名和设备号，使用例如 `plughw:CARD=实际卡名,DEV=0`，具体以现场输出为准；不要直接照抄占位符。

2. 先进行单句播放，确认音量和设备：

```bash
bash ~/rosdemo_jetson_ws/tools/voice_output.sh test --device 'plughw:CARD=实际卡名,DEV=0'
```

3. 单句确认后，启用任务播报：

```bash
bash ~/rosdemo_jetson_ws/tools/voice_output.sh enable --device 'plughw:CARD=实际卡名,DEV=0'
```

正常结束并重启任务网页服务后加载配置。启用后先静止进行一次任务事件与语音互斥检查，再根据需要单独安排实车任务。关闭自动播报用：

```bash
bash ~/rosdemo_jetson_ws/tools/voice_output.sh disable
```

同样需正常重启任务网页服务。开启或关闭配置不会启动任务、相机或底盘。`/api/v1/voice/info` 和网页显示播报服务和最近错误；实际能否听到、是否啸叫、播放期间的资源及麦克风回声均待实物验证。
