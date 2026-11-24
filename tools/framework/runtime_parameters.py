"""Small allowlist for read-only parameter evidence, not a readiness gate."""
import time

NODES={
 '/rosdemo_base_driver':['geometry.wheel_diameter_m','geometry.track_width_m','wheels.counts_per_revolution','publish_tf','command.require_calibrated_imu','imu.stream_mode','command.timeout_ms'],
 '/rosdemo_ekf':['frequency','two_d_mode','publish_tf','odom0','imu0','odom0_config','imu0_config','base_link_frame','world_frame'],
 '/controller_server':['controller_frequency','FollowPath.desired_linear_vel','FollowPath.rotate_to_heading_angular_vel','FollowPath.transform_tolerance'],
}

def collect(reader,clock=time.time):
    rows=[]
    for node,names in NODES.items():
        start=clock()
        try:
            values=reader(node,list(names))
            if len(values)!=len(names):raise ValueError('Parameter response length mismatch')
            rows.append({'node':node,'status':'sampled','started_unix_s':start,'received_unix_s':clock(),
                         'parameters':{name:{'status':'not_set' if value is None else 'read','value':value}
                                       for name,value in zip(names,values)}})
        except (TimeoutError,RuntimeError,ValueError) as exc:
            rows.append({'node':node,'status':'unavailable','error_type':type(exc).__name__,'started_unix_s':start,'received_unix_s':clock()})
    complete=all(r['status']=='sampled' and all(p['status']=='read' for p in r['parameters'].values()) for r in rows)
    return {'schema_version':1,'nodes':rows,'allowlist_complete':complete,'motion_submitted':False,
            'parameters_changed':False,'localization_ready_verified':False,
            'note':'节点可分时变更；采样不是原子快照、定位验收或完整参数dump，不触发任何恢复。'}

def compare_yaml(report,document):
    """Compare explicit YAML only; launch overrides may legitimately differ."""
    if not isinstance(document,dict):raise ValueError('Expected ROS YAML object')
    def flatten(value,prefix=''):
        out={}
        for key,item in value.items():
            name=prefix+str(key)
            if isinstance(item,dict):out.update(flatten(item,name+'.'))
            else:out[name]=item
        return out
    rows=[]
    for node in report['nodes']:
        entry=document.get(node['node'],document.get(node['node'].lstrip('/'),{}))
        params=entry.get('ros__parameters',{}) if isinstance(entry,dict) else {}
        expected=flatten(params) if isinstance(params,dict) else {}
        for name,observed in node.get('parameters',{}).items():
            status='not_in_reference' if name not in expected else 'not_set' if observed['status']!='read' else 'same' if type(observed['value']) is type(expected[name]) and observed['value']==expected[name] else 'different'
            rows.append({'node':node['node'],'parameter':name,'status':status,
                         'observed':observed['value'],'reference':expected.get(name)})
    return {'parameters':rows,'automatic_changes':False,'note':'差异可能来自合法launch覆盖；不按默认YAML自动修正节点。'}
