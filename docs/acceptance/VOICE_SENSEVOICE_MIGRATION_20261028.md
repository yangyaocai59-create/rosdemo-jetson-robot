# 中文识别模型替换与清理

日期：2026-10-28。用户报告旧Zipformer多次将单条找瓶子指令识别成不相关文本，要求换方案并清理环境。

## 变更

切换SenseVoice Small INT8（2024-07-17），中文zh，ITN开启，CPU 2线程。复用sherpa-onnx 2.0.1及唯一.venv-voice，未加PyTorch/FunASR/CUDA依赖。
XVF3800仍使用原USB Audio设备，16kHz双通道；选右通道1，依据厂商默认ASR自动选束输出说明。未读取设备内部路由，未刷固件，因此不能声称当前内部映射已实测验证。
独立脚本清除PYTHONPATH/PYTHONHOME，不继承ROS Python包；requirements.lock.txt纠正为实际3项依赖。

采用完整句式匹配支持“帮我找一下瓶子”“请帮我找那个瓶子然后拍张照片”“给这个房间建个地图”等。短句“找瓶子”包含寻找、拍照与返航。删除旧模型的“开始见图”“早瓶子并拍照”错字别名，不把乱码或多任务混合句猜成运动指令。否定/引用句拒绝；依旧requires_confirmation=true。
录音只在显式请求时发生，6秒音频仅在RAM处理；新增输入电平和削波比例诊断，无音频上传或保存。本轮仅文件推理，未录麦克风、未启动车辆。

## 验证结果

一次31项语音/任务接口离线测试全部通过。Python/Bash及网页JS语法检查通过。
官方zh.wav：5.592秒音频，decode_s=0.4586，total_s=3.1020，peak_rss_kib=385340（376.3MiB）。
输出“开饭时间早上9点至下午5点。”。官方文档的不同配置例子同时展示“开饭”和“开放”，因此这里只证明模型能加载和推理，不声称样例识别完全正确，更不声称现场准确率已通过。
官方测试记录、来源文件哈希、测试输出位于logs/acceptance/voice_sensevoice_20261028。
8083网页在确认current=null后更新；voice/info返回新模型、channel=1、ready=true。

## 清理

新模型推理通过后删除旧Zipformer模型目录、旧21MB下载归档、新模型下载归档，合计211294938字节约201.5MiB。删除旧语音脚本缓存。没有新增第二个虚拟环境，原运行库复用，未动系统ROS或其他模型。
当前models/voice仅保留SenseVoice运行目录和manifest.json；保留小型官方样例及许可证便于复现。旧来源指纹仅保存在验收日志，不保留旧模型权重。详细清理清单见cleanup.json。

## 接下来

用户在Jetson执行原voice.sh listen，说一句“帮我找一下瓶子”。必须以新模型实际文字判断识别提升，不据官方样例宣称实车通过。命令只提案、不运动。

来源：
https://github.com/respeaker/reSpeaker_XVF3800_USB_4MIC_ARRAY/blob/master/host_control/README.md
https://k2-fsa.github.io/sherpa/onnx/sense-voice/pretrained.html
