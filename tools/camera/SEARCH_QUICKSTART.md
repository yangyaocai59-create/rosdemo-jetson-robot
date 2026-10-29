# 瓶子搜索固定操作说明

此文件为当前操作入口；OBJECT_WORKFLOW.md 的历史试验命令不优先于本文件。
相机用于识别、测距及拍照，避障仍使用雷达。任务只找瓶子，不自动接近瓶子。
起点位于原门口地图原点约0.6米区域内，返航至本轮实际出发位置和朝向。
每轮只读取环境地图，重新生成路线；不读取历史瓶子位置或搜索进度。
当前范围仍为前方6米、左1米、右9米，速度上限0.15m/s和0.40rad/s。
最大600秒；提前确认目标就拍照返航。没有找到不等于完整覆盖或目标不存在。

## Jetson 端（jetson@yahboom，可SSH）

终端一，相机和识别；已运行正常就保留，不重复开启：
```bash
bash ~/rosdemo_jetson_ws/tools/object_search.sh vision
```
终端二，定位与导航，以暂停状态启动；已有同套正常运行就保留，不重复开启：
```bash
bash ~/rosdemo_jetson_ws/tools/object_search.sh stack
```
先用PC RViz确认实际位置、地图与激光对齐。搬动过车体时，保存的停车位置
不能当成实际位置，需要在RViz用2D Pose Estimate恢复并确认定位。
显示正常、遥控退出、通道与线缆安全、有人看护可停车后，终端三开始真实搜索：
```bash
bash ~/rosdemo_jetson_ws/tools/object_search.sh search
```
每次自动创建独立结果目录，不需手改时间戳。相机或导航未就绪会拒绝或停车，
不要重复启动来绕过检查。旧任务先结束；不要同时运行旧搜索命令。

暂停：在搜索终端按Ctrl+C，或另开Jetson终端执行：
```bash
bash ~/rosdemo_jetson_ws/tools/object_search.sh stop
```
stop调用现有安全监督器，不杀死所有ROS节点，不清故障，不自动返航。
确认服务回复success:true及现场停车；请求失败时使用现场急停。
退出全部组件：先确认任务结束且四轮停止，再分别在导航、视觉终端按Ctrl+C。

查看最新任务结果（只读，不会启动机器人）：
```bash
bash ~/rosdemo_jetson_ws/tools/object_search.sh result
```
每轮目录内有result.json、SUMMARY.txt、events.jsonl。照片目录由结果显示，
包含color.png、detected.png、深度图及metadata.json。运行未结束或被强制杀死
没有result.json时会明确提示“尚无最终结果”，不会显示旧任务成功代替本轮。

## PC 端（yang@yang-Dell-G15-5511，桌面本地终端）

```bash
source /opt/ros/humble/setup.bash
unset FASTDDS_DEFAULT_PROFILES_FILE FASTRTPS_DEFAULT_PROFILES_FILE
export ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=0 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
rviz2 -d ~/rosdemo_rviz/relocalization_remote.rviz
```
PC浏览器看识别：http://192.168.43.3:8082 。RViz看地图/激光/定位，摄像头不用加入RViz。

## 异常与恢复

- 未找到但返航成功：保留本轮记录，可更换目标摆放或新开任务，不复用候选坐标。
- 相机失联：保护停车，不盲目返航；确认网页及新鲜消息后再安排下一任务。
- 无可靠深度：可触发候选停车观察，但不确认带地图坐标的目标，不伪造测距。
- 拍照失败：停车保存原始错误，不宣称目标任务完成。
- 返航失败/受阻：停车，保留现场和日志，不能宣称已回门口。
- 门控故障、定位异常：不自动清除或绕过门控。

现有站点观察仍有覆盖、视野和误识别限制；未做未知环境中的完整语义搜索保证。

## 2026-10-29 用户指定阈值
检测输出、拍照选择、搜索连续确认和最终照片验收统一为置信度0.35。候选停车观察仍不是目标确认；连续3帧、唯一合格瓶子、有效深度0.4–2.5米、坐标/时间及停车检查保持。较低阈值增加误识别概率。更改只影响下一轮，不追记旧任务成功。
