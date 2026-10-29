"""ROS C1 entry: validate and forward scans; supervise the unmodified vendor node."""

import os
import signal
from pathlib import Path
import sys
import time

from ament_index_python.packages import get_package_prefix
from diagnostic_msgs.msg import DiagnosticArray, DiagnosticStatus, KeyValue
import rclpy
from rcl_interfaces.msg import ParameterDescriptor
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import LaserScan
from std_msgs.msg import Header

from .process import DriverProcess
from .recovery import Limits, Recovery, valid_scan


class C1Supervisor(Node):
    def __init__(self):
        super().__init__('c1_supervisor')
        descriptor = ParameterDescriptor(read_only=True)

        def param(name, default):
            return self.declare_parameter(name, default, descriptor).value

        if self.get_parameter('use_sim_time').value:
            raise ValueError('real C1 entry requires use_sim_time=false')
        self.port = param('serial_port', '')
        self.frame_id = param('frame_id', 'laser')
        scan_topic = param('scan_topic', '/scan')
        diagnostics_topic = param('diagnostics_topic', '/diagnostics')
        self.recovery = Recovery(Limits(
            startup_timeout=param('startup_timeout', 8.0),
            scan_timeout=param('scan_timeout', 1.0),
            retry_delay=param('retry_delay', 2.0),
            max_source_age=param('max_source_age', 0.5),
        ))
        if (not self.port.startswith('/dev/serial/by-id/')
                or Path(self.port).parent != Path('/dev/serial/by-id')):
            raise ValueError('serial_port must name one explicit /dev/serial/by-id/ device')
        if not self.frame_id or '/' in self.frame_id:
            raise ValueError('frame_id must be a nonempty unprefixed frame name')
        for topic in (scan_topic, diagnostics_topic):
            if not topic.startswith('/') or topic.startswith('/sim/'):
                raise ValueError('real sensor topics must be absolute and outside /sim/')
        # All runtime configuration is immutable; no reconfiguration races.
        self.add_on_set_parameters_callback(self._reject_sim_time)
        driver = Path(get_package_prefix('sllidar_ros2')) / 'lib/sllidar_ros2/sllidar_node'
        if not os.access(driver, os.X_OK):
            raise ValueError('installed official sllidar_node executable missing')
        ns = self.get_namespace().rstrip('/')
        self.raw_topic = ns + '/_c1_raw_scan'
        if scan_topic == self.raw_topic or diagnostics_topic == self.raw_topic:
            raise ValueError('output topics must not alias the private driver topic')
        if scan_topic == diagnostics_topic:
            raise ValueError('scan and diagnostics topics must differ')
        self.driver_namespace = ns + '/c1_driver'
        self.command = [sys.executable, '-m', 'rosdemo_lidar.child_exec',
                        str(os.getpid()), str(driver), '--ros-args',
                        '-r', '__node:=c1', '-r', '__ns:=' + self.driver_namespace,
                        '-r', 'scan:=' + self.raw_topic,
                        '-p', 'serial_port:=' + self.port,
                        '-p', 'serial_baudrate:=460800', '-p', 'channel_type:=serial',
                        '-p', 'frame_id:=' + self.frame_id, '-p', 'inverted:=false',
                        '-p', 'angle_compensate:=true', '-p', 'scan_mode:=Standard',
                        '-p', 'scan_frequency:=10.0', '-p', 'use_sim_time:=false']
        self.driver = DriverProcess()
        self.scan_pub = self.create_publisher(LaserScan, scan_topic, qos_profile_sensor_data)
        self.diagnostic_pub = self.create_publisher(DiagnosticArray, diagnostics_topic, 10)
        self.subscription = self.create_subscription(
            LaserScan, self.raw_topic, self.on_scan, qos_profile_sensor_data)
        self.timer = self.create_timer(0.1, self.tick)
        self.diagnostic_timer = self.create_timer(0.5, self.diagnose)
        self.last_state = None
        self.get_logger().info('Opt-in C1 supervisor; no chassis, TF, SLAM or navigation')

    def _reject_sim_time(self, parameters):
        from rcl_interfaces.msg import SetParametersResult
        reject = any(p.name == 'use_sim_time' and p.value is not False for p in parameters)
        return SetParametersResult(successful=not reject,
                                   reason='real lidar requires system time' if reject else '')

    def present(self):
        return os.access(self.port, os.R_OK | os.W_OK)

    def tick(self):
        now = time.monotonic()
        if self.recovery.state == 'STOPPING':
            if self.driver.stop_tick(now):
                self.recovery.did_stop(now)
        else:
            action = self.recovery.tick(now, self.present(), self.driver.alive)
            if action == 'start':
                floor = self.get_clock().now().nanoseconds
                try:
                    self.driver.start(self.command)
                except OSError as exc:
                    self.get_logger().error('Driver start failed: ' + str(exc))
                    self.recovery.reason = 'driver spawn failed'
                    self.recovery.did_stop(now)
                else:
                    self.recovery.did_start(now, floor)
            elif action == 'stop':
                self.driver.begin_stop(now)
        if self.last_state != self.recovery.state:
            self.last_state = self.recovery.state
            self.get_logger().info(
                f'{self.recovery.state}: {self.recovery.reason}; '
                f'generation={self.recovery.generation}, pid={self.driver.pid}')
            self.diagnose()

    def on_scan(self, msg):
        # Humble delivers only the message, not MessageInfo. Require one named endpoint.
        # This is a trusted local ROS graph check, not cryptographic publisher authentication.
        endpoints = self.get_publishers_info_by_topic(self.raw_topic)
        owned = (len(endpoints) == 1 and endpoints[0].node_name == 'c1'
                 and endpoints[0].node_namespace == self.driver_namespace)
        valid = self.driver.alive and self.present() and owned and valid_scan(msg, self.frame_id)
        stamp = msg.header.stamp.sec * 1_000_000_000 + msg.header.stamp.nanosec
        if self.recovery.receive(stamp, self.get_clock().now().nanoseconds,
                                 time.monotonic(), valid=valid):
            # Preserve the actual source stamp and payload; never replay cached scans.
            self.scan_pub.publish(msg)

    def diagnose(self):
        now = time.monotonic()
        ros_now = self.get_clock().now()
        healthy = (self.driver.alive and self.present()
                   and self.recovery.healthy(now, ros_now.nanoseconds))
        values = {
            'state': self.recovery.state, 'healthy': healthy,
            'serial_port': self.port, 'resolved_port': os.path.realpath(self.port),
            'driver_pid': self.driver.pid, 'generation': self.recovery.generation,
            'accepted_scans': self.recovery.accepted, 'rejected_scans': self.recovery.rejected,
            'last_source_stamp_ns': self.recovery.last_stamp_ns,
            'last_receive_age_s': (None if self.recovery.last_receive is None
                                   else round(now - self.recovery.last_receive, 3)),
            'last_driver_exit_code': self.driver.last_exit,
            'forced_stops': self.driver.forced_stops,
        }
        status = DiagnosticStatus(
            level=DiagnosticStatus.OK if healthy else DiagnosticStatus.ERROR,
            name=self.get_fully_qualified_name() + '/c1', hardware_id=self.port,
            message=('fresh scan' if healthy else
                     ('scan stale or driver/device unavailable' if self.recovery.state == 'RUNNING'
                      else self.recovery.reason)),
            values=[KeyValue(key=k, value=str(v)) for k, v in values.items()])
        self.diagnostic_pub.publish(DiagnosticArray(
            header=Header(stamp=ros_now.to_msg()),
            status=[status]))

    def close(self):
        self.timer.cancel()
        self.diagnostic_timer.cancel()
        self.recovery.state = 'CLOSED'
        self.recovery.reason = 'supervisor shutting down'
        self.driver.begin_stop(time.monotonic())
        while not self.driver.stop_tick(time.monotonic()):
            time.sleep(0.05)


def main(args=None):
    rclpy.init(args=args)
    node = None
    try:
        node = C1Supervisor()
        rclpy.spin(node)
    except (KeyboardInterrupt, rclpy.executors.ExternalShutdownException):
        pass
    finally:
        # Keep the vendor child owned until it is stopped and reaped; another
        # terminal/launch SIGINT must not interrupt this cleanup path.
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        if node is not None:
            try:
                node.close()
            finally:
                node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
