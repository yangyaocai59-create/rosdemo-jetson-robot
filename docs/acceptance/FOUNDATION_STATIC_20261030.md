# 基础框架静止验证记录

用户本轮明确允许离线与静止验证，不允许小车移动。本轮未提交运动任务、导航目标或遥控速度；未清故障、标定、烧录固件或提交Git。

## 软件验证

报告目录：`logs/acceptance/foundation_20261030_120950/`（目录时间沿用主机命名）。

- 统一离线检查：framework 44、runtime 11、tasks 39，共94项通过；Python、Bash、JavaScript语法通过。
- 修改过的寻物执行器另行AST语法检查通过。
- 纯模拟DOM/网络6项状态检查通过，覆盖缓存过期、断线确认、重连、服务实例变化和旧请求响应。首次GJS环境缺少浏览器URLSearchParams替身，补测试环境后通过；没有为通过断言修改应用代码。
- 新增可复用入口 `python3 tools/validation/ui_state.py --run` 已执行通过。该验证不是PC浏览器视觉验收。

## 真实网页服务

重启前检查：待机、无受管理或外部机器人进程、上次任务已结束且停车已确认。
正常SIGINT退出旧服务，加载候选服务后仍为待机。真实GET接口status/runtime/world/configuration/sources/skills/policy/announcements/diagnostic-report/maps均返回正常；未认证请求401；页面及JS/CSS可读。配置来源无缺失文件，服务启动文件指纹一致。
未把接口返回成功等同于PC显示验收，PC浏览器交互仍未由本轮现场确认。

## 静止设备检查

只启动既有暂停模式定位栈，未调用exploration启用或导航动作。
第一次探针触发于分阶段启动期间：已有轮反馈、雷达、TF，但安全监督器尚未启动，因此ready=false，保留失败记录。
启动日志随后明确Exploration paused；复查ready=true、issues为空：

- 雷达短窗口约9.98 Hz；轮反馈约20.11 Hz。
- 四轮静止条件通过；底盘日志cps=[0,0,0,0]、fault=NONE、requested=0。
- TF年龄约0.0075秒；加载地图身份与所选地图一致。
- 电压约11.385 V，仅作电压记录，不代表SOC/剩余续航验收。
- 未启动相机或麦克风，不宣称视觉/语音全链路通过。
- 未重新测量定位精度，不把TF存在当作地图对齐的实物证明。

检查后请求正常切回standby，最终状态另存final_runtime.json。网页继续待机供查看。

## 验证范围

核心文件摘要在report.json中；之后只新增测试入口与文档，不改已验证控制逻辑。本轮不能证明实车任务闭环、移动中避障、自动返航或长时稳定性。后续必要时单独安排，但不会因本次静止通过而自动行驶。
