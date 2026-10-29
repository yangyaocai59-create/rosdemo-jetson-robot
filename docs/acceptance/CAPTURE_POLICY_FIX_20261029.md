# 搜索拍照策略一致性修正

失败任务：/home/jetson/rosdemo_photos/find_bottle_20261029_140332_b24283ae。
照片：/home/jetson/rosdemo_photos/bottle_20261029T060605Z_1793253964884566406。

原照片置信度0.5830078125，深度1.292m、position_status=estimated、target_near_image_edge=false；实际照片已保存。
问题：独立拍照选择阈值0.35，而搜索最终valid_bottle要求0.60。观察确认和拍照取的是不同帧，单帧置信度波动导致已保存照片被最终拒绝。
本轮仍按原结果记录失败/未返航/停止已确认，不补写成功。

新增capture_object.py --require-search-bottle，搜索调用启用此选项，帧选择直接复用valid_bottle，与最终检验使用相同置信度、距离、边缘、唯一合格瓶子及新鲜度要求。
不合格帧跳过，沿用原12秒拍照期限等待下一帧。独立手动拍照默认行为保持。
未降低阈值，未绕过地图TF、深度或停车保护。最终报错细分地图位置、边缘、检测策略，避免泛称坐标失败。

离线使用本轮数值重现低置信度拒绝、下一合格帧接受，以及TF/边缘/过期拒绝。相关策略测试及Python编译检查通过，见logs/acceptance/capture_policy_20261029/tests.txt。
未发送运动、清故障、重启底盘或重拍照片。后续启动的新搜索进程自动使用修正源码。
