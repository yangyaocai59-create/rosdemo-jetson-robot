#!/usr/bin/env python3
"""Read only GetParameters from three allowlisted nodes; never start a robot stack."""
import argparse,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from framework.runtime_parameters import collect,compare_yaml

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True,help='新报告路径；拒绝覆盖')
    parser.add_argument('--reference',type=Path,help='可选ROS YAML，只作差异说明')
    args=parser.parse_args()
    # Refuse an existing report before contacting ROS.
    output=args.output.expanduser()
    if output.exists():parser.error('输出文件已存在，请使用新路径')
    reference=None
    if args.reference:
        import yaml
        reference=yaml.safe_load(args.reference.expanduser().read_text())
        if not isinstance(reference,dict):parser.error('参考配置必须是ROS YAML对象')
    import rclpy
    from rclpy.parameter import parameter_value_to_python
    from rcl_interfaces.srv import GetParameters
    rclpy.init(args=[])
    node=rclpy.create_node('rosdemo_readonly_parameter_audit',enable_rosout=False,start_parameter_services=False)
    def read(name,names):
        client=node.create_client(GetParameters,name+'/get_parameters')
        try:
            if not client.wait_for_service(timeout_sec=1.0):raise TimeoutError('Service unavailable')
            future=client.call_async(GetParameters.Request(names=names))
            rclpy.spin_until_future_complete(node,future,timeout_sec=2.0)
            if not future.done():future.cancel();raise TimeoutError('Response timeout')
            response=future.result()
            if response is None:raise RuntimeError('No parameter response')
            return [parameter_value_to_python(v) for v in response.values]
        finally:node.destroy_client(client)
    try:report=collect(read)
    finally:node.destroy_node();rclpy.try_shutdown()
    if reference is not None:report['reference_comparison']=compare_yaml(report,reference)
    with output.open('x') as stream:json.dump(report,stream,ensure_ascii=False,indent=2,allow_nan=False)
    print(str(output));print('允许清单完整：'+str(report['allowlist_complete'])+'；未修改参数或发送运动')
if __name__=='__main__':main()
