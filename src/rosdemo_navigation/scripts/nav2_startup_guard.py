#!/usr/bin/python3
"""Start Nav2 once, after persistent lifecycle clients have been discovered.

No goals, velocity commands, retries, fault clearing, or calibration. A missing
reply is ambiguous (the transition may have happened), so fail rather than
sending the same transition again.
"""

import sys
import signal
import time

import rclpy
from lifecycle_msgs.msg import State
from lifecycle_msgs.srv import GetState
from nav2_msgs.srv import ManageLifecycleNodes
from rclpy.node import Node
from std_srvs.srv import Trigger


NODES = ['collision_monitor', 'velocity_smoother', 'controller_server',
         'planner_server', 'bt_navigator']


class StartupGuard(Node):
    def __init__(self):
        super().__init__('nav2_startup_guard')
        self.declare_parameter('discovery_settle_s', 3.0)
        self.declare_parameter('startup_timeout_s', 35.0)
        self.settle = float(self.get_parameter('discovery_settle_s').value)
        self.timeout = float(self.get_parameter('startup_timeout_s').value)
        if not 1.0 <= self.settle <= 10.0 or not 10.0 <= self.timeout <= 60.0:
            raise ValueError('Invalid discovery settle / startup timeout')
        self.states = {name: self.create_client(GetState, f'/{name}/get_state')
                       for name in NODES}
        self.manage = self.create_client(
            ManageLifecycleNodes, '/lifecycle_manager_navigation/manage_nodes')
        self.active = self.create_client(
            Trigger, '/lifecycle_manager_navigation/is_active')

    def spin_until(self, predicate, deadline):
        while rclpy.ok() and time.monotonic() < deadline:
            if predicate():
                return
            rclpy.spin_once(self, timeout_sec=0.05)
        raise RuntimeError('Nav2 startup deadline exceeded')

    def call(self, client, request, deadline):
        future = client.call_async(request)
        self.spin_until(future.done, deadline)
        result = future.result()
        if result is None:
            raise RuntimeError(f'No response from {client.srv_name}')
        return result

    def check_states(self, expected, deadline):
        # Query all nodes concurrently, using clients created before settling.
        futures = {name: client.call_async(GetState.Request())
                   for name, client in self.states.items()}
        self.spin_until(lambda: all(f.done() for f in futures.values()), deadline)
        states = {name: f.result().current_state.id for name, f in futures.items()}
        if any(value != expected for value in states.values()):
            raise RuntimeError(f'Unexpected Nav2 lifecycle states: {states}')

    def run(self):
        deadline = time.monotonic() + self.timeout
        clients = [self.manage, self.active, *self.states.values()]

        def available():
            services = {name for name, _ in self.get_service_names_and_types()}
            return (all(c.service_is_ready() for c in clients)
                    and all(f'/{name}/change_state' in services for name in NODES))

        self.get_logger().info('Waiting for Nav2 lifecycle services; motion is not requested')
        self.spin_until(available, deadline)
        # Humble's lifecycle manager has now created its own persistent clients.
        # Service discovery can precede discovery of the response readers in
        # Fast DDS. Let both directions settle before the first transition.
        settled_at = time.monotonic() + self.settle
        self.spin_until(lambda: time.monotonic() >= settled_at, deadline)
        self.check_states(State.PRIMARY_STATE_UNCONFIGURED, deadline)
        self.get_logger().info('Lifecycle discovery settled; sending ONE Nav2 STARTUP')
        request = ManageLifecycleNodes.Request()
        request.command = ManageLifecycleNodes.Request.STARTUP
        response = self.call(self.manage, request, deadline)
        if not response.success:
            raise RuntimeError('Nav2 lifecycle manager rejected startup')
        self.check_states(State.PRIMARY_STATE_ACTIVE, deadline)
        if not self.call(self.active, Trigger.Request(), deadline).success:
            raise RuntimeError('Nav2 lifecycle manager did not confirm active')
        self.ready_service = self.create_service(
            Trigger, '/navigation/startup_ready', self.report_ready)
        self.get_logger().info('NAV2_STARTUP_READY: 5/5 lifecycle nodes active; no goal sent')

    @staticmethod
    def report_ready(request, response):
        response.success = True
        response.message = 'Initial Nav2 startup verified; runtime safety gates remain independent'
        return response


def main():
    rclpy.init()
    node = StartupGuard()
    code = 0
    try:
        node.run()
        # Keep the readiness endpoint present for the independent supervisor.
        # This is an initial-startup latch, not a substitute for runtime gates.
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    except Exception as error:
        if rclpy.ok():
            node.get_logger().error(f'NAV2_STARTUP_FAILED: {error}; no automatic retry')
            code = 1
    finally:
        # Terminal and launch can both deliver SIGINT. Finish cleanup even
        # when a second interrupt arrives after the ROS context shuts down.
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        node.destroy_node()
        rclpy.try_shutdown()
    return code


if __name__ == '__main__':
    sys.exit(main())
