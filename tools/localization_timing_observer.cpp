// Independent read-only timing capture with deep best-effort receive queues.
#include <chrono>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <map>
#include <memory>
#include <string>
#include <thread>

#include "rclcpp/rclcpp.hpp"
#include "nav_msgs/msg/odometry.hpp"
#include "sensor_msgs/msg/imu.hpp"

struct Timing
{
  uint64_t count{0}, nonincreasing{0};
  int64_t first_stamp{0}, last_stamp{0}, first_rx{0}, last_rx{0};
  int64_t max_stamp_gap{0}, max_rx_gap{0};
};

int main(int argc, char ** argv)
{
  if (argc != 3) {
    std::cerr << "usage: localization_timing_observer duration_seconds output_prefix\n";
    return 2;
  }
  const double duration = std::stod(argv[1]);
  if (duration <= 0) {return 2;}
  const std::string prefix = argv[2];
  rclcpp::init(argc, argv);
  auto node = std::make_shared<rclcpp::Node>("localization_timing_observer");
  std::ofstream stream(prefix + ".csv");
  if (!stream) {return 2;}
  stream << "topic,header_stamp_ns,dds_source_ns,dds_received_ns,steady_received_ns\n";
  std::map<std::string, Timing> stats;
  const auto start = std::chrono::steady_clock::now() + std::chrono::seconds(3);
  auto track = [&](const std::string & topic, const builtin_interfaces::msg::Time & stamp,
      const rclcpp::MessageInfo & info) {
      const auto now = std::chrono::steady_clock::now();
      if (now < start) {return;}
      const int64_t header = int64_t(stamp.sec) * 1000000000LL + stamp.nanosec;
      const int64_t received = std::chrono::duration_cast<std::chrono::nanoseconds>(now.time_since_epoch()).count();
      auto & s = stats[topic];
      if (s.count) {
        s.max_stamp_gap = std::max(s.max_stamp_gap, header - s.last_stamp);
        s.max_rx_gap = std::max(s.max_rx_gap, received - s.last_rx);
        s.nonincreasing += header <= s.last_stamp;
      } else {
        s.first_stamp = header;
        s.first_rx = received;
      }
      s.last_stamp = header;
      s.last_rx = received;
      ++s.count;
      const auto & meta = info.get_rmw_message_info();
      stream << topic << ',' << header << ',' << meta.source_timestamp << ','
             << meta.received_timestamp << ',' << received << '\n';
    };
  auto imu = node->create_subscription<sensor_msgs::msg::Imu>(
    "/imu/data_raw", rclcpp::SensorDataQoS().keep_last(500),
    [&](sensor_msgs::msg::Imu::ConstSharedPtr msg, const rclcpp::MessageInfo & info) {
      track("/imu/data_raw", msg->header.stamp, info);
    });
  auto odom = node->create_subscription<nav_msgs::msg::Odometry>(
    "/odom", rclcpp::SensorDataQoS().keep_last(500),
    [&](nav_msgs::msg::Odometry::ConstSharedPtr msg, const rclcpp::MessageInfo & info) {
      track("/odom", msg->header.stamp, info);
    });
  auto wheel = node->create_subscription<nav_msgs::msg::Odometry>(
    "/wheel/odometry", rclcpp::SensorDataQoS().keep_last(500),
    [&](nav_msgs::msg::Odometry::ConstSharedPtr msg, const rclcpp::MessageInfo & info) {
      track("/wheel/odometry", msg->header.stamp, info);
    });
  while (rclcpp::ok() && std::chrono::duration<double>(std::chrono::steady_clock::now() - start).count() < duration) {
    rclcpp::spin_some(node);
    std::this_thread::sleep_for(std::chrono::milliseconds(1));
  }
  std::ofstream summary(prefix + ".json");
  summary << std::setprecision(12) << "{\"duration_requested_s\":" << duration
          << ",\"receive_depth\":500,\"topics\":{";
  bool first = true;
  for (const auto & entry : stats) {
    const auto & s = entry.second;
    if (!first) {summary << ',';}
    first = false;
    summary << '\"' << entry.first << "\":{\"count\":" << s.count
            << ",\"header_hz\":" << (s.last_stamp > s.first_stamp ? (s.count - 1) * 1e9 / (s.last_stamp - s.first_stamp) : 0)
            << ",\"received_hz\":" << (s.last_rx > s.first_rx ? (s.count - 1) * 1e9 / (s.last_rx - s.first_rx) : 0)
            << ",\"max_header_gap_s\":" << s.max_stamp_gap * 1e-9
            << ",\"max_received_gap_s\":" << s.max_rx_gap * 1e-9
            << ",\"nonincreasing_stamps\":" << s.nonincreasing << '}';
  }
  summary << "}}\n";
  stream.close();
  summary.close();
  rclcpp::shutdown();
  return 0;
}
