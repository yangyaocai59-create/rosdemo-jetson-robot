"""Read-only index of configuration sources, not effective ROS parameters."""
from framework.evidence import file_records
from framework.policy import ROOT

GROUPS = (
    ('车体与传感器TF', ['src/rosdemo_description/urdf/rosdemo.urdf.xacro'], '模型参数不代表实物已校准；本接口不修改安装尺寸'),
    ('任务与资源策略', ['config/robot_policy.json'], '任务服务启动时加载；执行器启动时另行读取'),
    ('底盘', ['src/rosdemo_base/config/base_driver.yaml',
              'src/rosdemo_base/config/base_driver_release.yaml'], '由实际launch选择；不能仅凭文件推定运行值'),
    ('里程计融合', ['src/rosdemo_localization/config/ekf_shadow.yaml',
                  'src/rosdemo_localization/config/ekf_authoritative.yaml'], '影子/正式模式分别选用，不同时发布正式里程计'),
    ('导航与探索', ['src/rosdemo_navigation/config/nav2.yaml',
                  'src/rosdemo_exploration/config/nav2_exploration.yaml',
                  'src/rosdemo_exploration/config/explore.yaml',
                  'src/rosdemo_exploration/config/mapper_exploration.yaml',
                  'tools/camera/nav2_object_search.yaml'], '任务入口可能生成或覆盖配置；以会话快照为准'),
    ('视觉', ['tools/camera/d455.yaml'], '视觉入口按需启动；未接入点云避障'),
    ('语音', ['tools/voice/config.json','tools/voice/tts_config.json','tools/voice/MODEL_SOURCE.md'], '磁盘配置及模型来源；不表示麦克风、扬声器可用或模型实际已加载'),
)


def inventory(root=ROOT):
    rows = []
    for title, names, note in GROUPS:
        hashes, errors = file_records(root, names)
        rows.append({'name': title, 'sources': [
            {'path': name, 'sha256': hashes.get(name), 'read_error': errors.get(name)}
            for name in names], 'loading_note': note})
    return {'schema_version': 1, 'groups': rows, 'editable': False,
            'effective_runtime_parameters_verified': False,
            'note': '配置来源索引仅反映磁盘文件；不移动或改写原配置，不证明运行进程加载了这些值。'}
