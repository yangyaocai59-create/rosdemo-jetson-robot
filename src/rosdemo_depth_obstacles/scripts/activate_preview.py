#!/usr/bin/env python3
"""Bounded static-costmap activation; verify state after a lost reply."""
import rclpy
from rclpy.node import Node
from lifecycle_msgs.srv import GetState, ChangeState


def main():
    rclpy.init()
    node = Node('activate_depth_costmap_preview')
    try:
        for kind in ('camera', 'fused'):
            prefix = '/depth_preview/'+kind+'/costmap/'
            get = node.create_client(GetState, prefix+'get_state')
            change = node.create_client(ChangeState, prefix+'change_state')
            if not get.wait_for_service(timeout_sec=10.) or not change.wait_for_service(timeout_sec=5.):
                raise RuntimeError(prefix+'lifecycle services unavailable')

            def state():
                f = get.call_async(GetState.Request())
                rclpy.spin_until_future_complete(node, f, timeout_sec=5.)
                if not f.done() or f.result() is None:
                    raise RuntimeError(prefix+'state query timeout')
                return f.result().current_state.id

            for initial, transition, expected in ((1, 1, 2), (2, 3, 3)):
                current = state()
                if current == initial:
                    request = ChangeState.Request()
                    request.transition.id = transition
                    future = change.call_async(request)
                    rclpy.spin_until_future_complete(node, future, timeout_sec=5.)
                    # Do not repeat a mutation just because its reply was lost.
                    if state() != expected:
                        raise RuntimeError(prefix+'failed transition '+str(transition))
                elif current not in (expected, 3):
                    raise RuntimeError(prefix+'unexpected state '+str(current))
            if state() != 3:
                raise RuntimeError(prefix+'not active')
            node.get_logger().info(prefix+'active; no motion interfaces')
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
