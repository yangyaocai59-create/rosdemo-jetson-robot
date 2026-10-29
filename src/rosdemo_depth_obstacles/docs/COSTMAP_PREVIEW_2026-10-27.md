# 静止局部代价地图预览（进行中）

只运行传感器、模型、点云处理、两张独立静止代价地图，不运行底盘或控制器。
域95；两张地图话题分别 `/depth_preview/camera/costmap`、
`/depth_preview/fused/costmap`，固定base_footprint坐标。

相机采用VoxelLayer，16层×5cm；标记来自6–50cm高度障碍点；清除端点来自
实际有效深度，包括观测到的地面点，排除地下异常点、无效点和超量程点。
端点采样2cm，只清除三维射线相交体素，不周期性重置或伪造自由空间。
融合图另有独立雷达层，按最大代价值合并。

软件检查：新增清除过滤逻辑后执行一轮10项离线测试，全部通过；本机编译通过。
初次启动发现Humble标准独立costmap程序强制命名空间，两节点重名；
已改用NodeOptions构造的小入口，命名空间及参数正常。
一次配置应答超时导致启动管理器停在inactive；核对真实状态后单独激活成功，
新增有限等待且按真实状态确认的激活入口，避免因丢应答盲目重复配置。

纸板未摆回时基线 `costmap_baseline_active.json`：

- 相机图16帧、融合图17帧，原ROI致命格每帧均0。
- 末帧相机图其他位置有124个致命格，融合图281个。
- ROI可能仍有附近障碍的膨胀色带，不等同于ROI有实体障碍。
- /cmd_vel发布者0。点云诊断未接车辆停止门控。

待用户PC更新视图，纸板放回同一位置后记录标记，再移走验证清除。
尚未宣告代价地图清除通过，未修改现有建图、导航参数。

用户回复摆放/显示操作“完成”后，采集 `costmap_target.json`：
相机图18帧，首帧可能是订阅时收到的历史基线0格，随后17帧ROI稳定13个致命格；
融合图18帧均为17个致命格。速度发布者0。
此结果证明两张图均有标记，不能把两个格数的差异直接当作精确外参误差。
已请求从侧面移走，保持节点和地图不重启、不人工清空，等待验证自然清除。

## 移走后的失败与排查

用户确认“已移走，我已退开”。`costmap_removed.json`：相机图18帧，
ROI致命格12–13，末帧12；融合图18帧均12格。故本轮**标记通过、清除失败**。
未将本次结果列为融合避障通过，也没有重启/清空地图。

`residual_investigation.json`：实时障碍云ROI已为0，清除点8665个，
643条射线穿过目标X平面。但“穿过同一X平面”不代表覆盖所有旧体素。
`ray_coverage_review.json` 和 `ray_coverage.png` 对历史目标快照做几何比较，
该帧射线只与32个历史目标体素中的10个相交；不是直接读取运行中体素状态。
因此没有证据证明全部残留体素已被自由空间观测覆盖。

实际原始点云排查发现：射线端点使用与标记相同的2.5m距离门限，会丢失较远
背景回波。穿过中央目标区域的原始有效回波5876个，仅5个端点在2.5m以内；
4m以内1209个，其余更远。不能将缺失回波补成无限远自由空间。

已分离标记2.5m与候选清除端点4m，保留射线实际可清除长度2.5m；
只重启点云处理器，两张现有代价地图进程未重启，未调用清空服务。
修正涉及的2项离线用例通过；先前测试命令一度覆盖PYTHONPATH导致导入失败，
修正环境后通过。`costmap_removed_extended_rays.json`显示两图ROI仍12格，
因此单独放宽到4m不能解决所有残留。更远端点、反光地面和视野覆盖仍需设计，
不能用任意加大有效距离或降低障碍阈值宣布通过。

处理器同时限制OPENBLAS/OMP线程数为1，避免小矩阵处理占用过多线程；
这不构成全负载性能验收。现有默认 `enabled`、`publish_clearing` 仍关闭，
真实导航和自动建图入口不含本候选。

阶段结论：保留独立视觉与实时障碍点功能；代价地图融合清除尚未完成。
下一步应先完善基于实际可见性的数据覆盖/清除设计，再做针对性复测，
在此之前不安排融合避障行驶。

## 继续排查：有限背景观测

已读取相机彩色参考图 `removed_scene.png`，可见光亮地面和远处背景；
不能仅凭图像断言每个异常深度的来源。
对同一份保存的原始点云做参数覆盖分析（不是重复整轮离线测试）：
历史32个目标体素，4m实际端点只能几何覆盖13个，6m可覆盖20个；
盲区/远背景使余下体素没有被确认自由。把端点无限延长不合理。
此分析不是对运行中VoxelLayer内部状态的直接读取。

官方D455产品规格标注工作范围0.6–6m：
https://www.intel.com/content/www/us/en/products/sku/205847/intel-realsense-depth-camera-d455/specifications.html
以6m作为另一个隔离候选端点上限，只重启处理器，不重启或清空代价地图。
`costmap_removed_6m_rays.json`：两图18帧，ROI仍每帧12个致命格，
速度发布者0。继续判定清除失败；没有增加到10–12m来强行通过。
该产品工作范围也不等于本安装的近距、反光物体或所有照明条件已验收。

下一项针对性诊断：请求用户将哑光板摆到旧位置后方约40cm（距雷达约1.2m），
使旧位置后方出现明确有效回波；保留旧地图状态，比较原ROI是否自然变为自由。
背景板自身应仍被标记，不能将整块区域清空。此项用于区分缺少有效背景与
体素实现问题，即使通过，也不是当前光亮场景所有自然移除情形已解决。

## 明确背景板诊断

用户确认背景板摆好后，`costmap_with_background.json`显示原ROI从12格
降至3格（相机图首帧历史12，后续为3；融合图均3），没有重启地图或调用清空。
`background_confirmation.json`：原ROI实时障碍云为0；新背景区域有57个
实际障碍点，X中位数1.46335m；新区域相机图19格、融合图22格。
这表明清除与标记链路能够同时工作，未将背景板所在区域一并刷成自由。

`background_remaining_cells.json`：剩余3个格中心约为
`(0.975,-0.125)`、`(1.025,-0.125)`、`(0.975,-0.075)` m，位于旧目标右边缘。
射线经过这些列时高度覆盖分别约0.239–0.304m、0.117–0.188m、
0.116–0.199m，不能由二维投影声称所有旧高度均被确认自由。
已请求用户仅将背景板向车体右侧平移15–20cm，保持深度距离和下沿落地，
对剩余区域补充观测。尚未收到该操作后的结果，清除总体仍未宣告通过。

用户确认背景板右移后，采集 `costmap_background_shifted.json`：
相机图17帧，历史首帧3格、末帧1格；融合图16帧均1格，速度发布者0。
补充背景观测后的残留轨迹为12→3→1，尚未达到原ROI致命格为0的要求。
没有重启地图、清空服务或放宽标记阈值。保留完整清除失败结论，不以只剩
一个格子为由改判通过；同样不能仅凭二维格位置就确定最后哪个高度没有观测。
本轮停止请求用户反复移动纸板。后续先软件复核，不继续实车或合并到导航。
隔离静止预览仍在运行，已有雷达自动建图入口不引用该候选。

证据目录：`~/rosdemo_jetson_ws/logs/acceptance/d455_alignment_20261027/`。
原理参考Humble官方实现：
https://github.com/ros-navigation/navigation2/blob/humble/nav2_costmap_2d/plugins/voxel_layer.cpp
https://github.com/ros-navigation/navigation2/blob/humble/nav2_costmap_2d/src/observation_buffer.cpp


## Dense measured-ray follow-up

Removed 2 cm endpoint downsampling from the clearing stream: different endpoints
inside the same endpoint voxel can cross different foreground cells. Marking
keeps its existing 4 cm filter. A valid far-background-only frame now publishes
clearing even when the near marking range contains no valid points; all-invalid
frames still publish neither marking nor clearing. No fabricated max-range rays,
TTL deletion, threshold weakening, map reset or motion was used.

One offline suite: 14 tests passed (`clearing_dense_offline.log`). Only the
processor was restarted; costmap processes 5711/5713 retained their old maps.
Live marking stream: 60 messages, 5.003 Hz, zero target ROI points, diagnostics
OK and dropped=0 (`filter_dense_live.json`). Both maps still retained one lethal
cell throughout 24 received map samples (`costmap_dense_rays.json`). Thus these
code fixes improve observation handling but DO NOT resolve complete clearing.

A subsequent read-only snapshot (`dense_remaining_review.json`) located the cell
at base_footprint (0.975, -0.125) m. Of 90,926 clearing endpoints, five measured
rays intersected this cell's horizontal footprint; their height extent inside
it was approximately 0.240–0.335 m. This does not cover the whole configured
0.06–0.50 m obstacle-height interval. It is a geometric coverage diagnostic,
not inspection of the VoxelLayer's private retained voxel bits, so the exact
retained height is not established. A static view cannot yet prove that every
previously marked voxel is free.

Complete-removal acceptance remains FAILED. Camera integration remains static
and isolated. Next design work must distinguish unobserved old voxels from
newly observed free space, with a conservative stale/unknown policy and health
gating before motion integration; do not declare an expired/missing obstacle
free solely to remove its RViz marker. No additional board repositioning was
requested. Real navigation configuration and safety gates are unchanged.


## Projective depth review (read-only)

Added `scripts/projective_clearance.py` and
`tools/camera/audit_projective_clearance.py`. The latter subscribes only to the
native rectified depth image, its CameraInfo, TF and the existing camera map;
it has no publishers, service clients or motion commands. It projects possible
historical 5 cm voxels into the depth image and requires every pixel in an
expanded silhouette rectangle to have finite measured depth in 0.30–6 m,
beyond the voxel's farthest corner by 5 cm. Invalid pixels, partial field of view
and occlusion do not prove free. Consecutive fresh-frame evidence is reported;
this is NOT an installed costmap-clearing mechanism. The depth-input decoder
handles padded rows, byte order and 16UC1 millimetres / 32FC1 metres.

One offline suite passed 21 tests. The 15 s live observation accepted 67 frames,
rejected one unmatched CameraInfo frame, and used zero velocity publishers.
None of the nine possible height bands at the remaining cell obtained a single
complete free-space proof. The final depth snapshot shows predominantly zero
samples or samples beyond the selected 6 m clearing limit (for example,
15–20 cm height: 179 zero + 778 beyond-range out of 957 pixels). Thus the issue
is not resolved by preserving rays or changing discretization alone. These are
candidate height bands, not inspection of Nav2's private retained voxel bits.
No new claim about the D455's absolute maximum range is made by the 6 m cutoff.

Evidence: `projective_offline.log`, `projective_live.json/.npz`,
`projective_missing_depth.json`, `projective_stage_result.json` in the existing
acceptance directory. The shadow classification is historical obstacle needing
observation, not free space. Existing map processes and their residual cell
were preserved; no board adjustment, movement or costmap reset was requested.

Complete-clearing acceptance remains FAILED. Next implementation must expose
actual retained voxel state and distinguish observed-free, currently occupied,
and unobserved historical records. Expiry alone must not grant traversability.
A controlled change of viewpoint would be a separate, user-coordinated test;
there is no basis to silently clear this static blind region now.


## 2026-10-27 after lighting change and reboot

The user reported the camera, vehicle and background board stayed in place,
then turned off some lights and rebooted. A new 12 s read-only raw-depth
comparison (`logs/acceptance/d455_lighting_20261027/comparison.json`) sampled
179 frames with no rejects. In the previous residual's 10–15 cm candidate
height projection, valid 0.3–6 m pixels increased from 2/957 in the saved
single pre-change frame to a median of 308/957; 25–30 cm decreased from
32/1056 to a median of 0/1056. Several other bands remained dominated by zero
or >6 m depth. This suggests partial change, not proof of causation: the old
baseline is a single frame, exposure/conditions may differ, and the 6 m limit
is this experiment's cutoff. It does not establish that ground reflection was
the cause.

Reboot destroyed the previous in-memory preview maps and their residual, so
its disappearance is not a clearing pass. New isolated camera/fused maps were
started; the historical target ROI had zero lethal cells for all 11 observed
baseline messages. No motion topics were published. A fresh target placement
and removal trial is pending, with the background board left in place.


After the lighting change a new board was placed, then the user confirmed it
was removed. In the former target ROI the filtered depth obstacle points were
0 in all 48 samples at 4.997 Hz. However, the camera-only costmap still had
11 lethal cells and the fused costmap 10 in the final sample of the 10 s
observation. The test therefore did not pass automatic removal. Before removal
the last samples showed 12 and 14 respectively, so the target had been marked.
The no-target baseline had 0 in both. Data: `target.json`, `target_filter.json`,
`removed.json`, `removed_filter.json`, and `projective_after_removal.json` in
`logs/acceptance/d455_lighting_20261027/`. No velocity publisher was present.
Changing lighting does not establish that reflective flooring was the cause,
and camera-derived obstacle clearing remains unaccepted for real navigation.


## Native voxel-state replay

This is a separate static replay, not a readout or reset of the pre-existing
live camera/fused maps. Native Nav2 VoxelLayer was started in the isolated
`/depth_preview/voxel_audit` namespace with `publish_voxel_map: true`.
The saved paper-target points were published for two seconds, then replaced
by empty marking observations; the layer used current measured clearing rays.
No chassis or navigation controller was started.

The single replay recorded 108 classified frames. The initial maximum was
32 marked voxels. Ten marked voxels remained at completion, all classified as
`historical_unverified`: no current marking support and no complete calibrated
free-space proof. One unsynchronized input set was rejected. No velocity
publishers were present. Existing live preview maps were not reset or edited.

`tools/camera/voxel_state_replay.py` now distinguishes current occupancy,
pending/confirmed free-space evidence, and historical unverified occupancy,
using actual native voxel bits. A time gap or invalid/synchronized-input failure
resets consecutive proof. Classification is read-only; it is not an implemented
replacement costmap or an authorization to delete unknown obstacles.

This result confirms that missing height coverage persists even when actual
retained voxel heights are used, rather than testing an entire hypothetical
column. It does NOT demonstrate a Nav2 software defect. The persistent voxel
layer and this scene's depth coverage are insufficient for complete automatic
removal. No complete-clearing acceptance is claimed. A future dynamic layer
must explicitly handle unobserved historical occupancy and expose a health/
uncertainty gate before use for motion; converting it directly to free by age
would not be justified by this experiment.

Files: params.yaml, node.log, result.log and states.json in this directory.
The dedicated replay instance is stopped after recording; the original static
sensor and camera/fused previews remain available.
