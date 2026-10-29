// Read-only TF source check for Humble installations without Python MessageInfo.
#include <chrono>
#include <iomanip>
#include <iostream>
#include <map>
#include <memory>
#include <sstream>
#include <string>

#include "rclcpp/rclcpp.hpp"
#include "tf2_msgs/msg/tf_message.hpp"

template<typename T>
std::string gid_text(const T & gid)
{
  std::ostringstream text;
  for (size_t i = 0; i < RMW_GID_STORAGE_SIZE; ++i) {
    text << std::hex << std::setw(2) << std::setfill('0') << unsigned(gid[i]);
  }
  return text.str();
}

int main(int argc, char ** argv)
{
  rclcpp::init(argc, argv);
  auto node = std::make_shared<rclcpp::Node>("tf_source_observer");
  std::map<std::string, std::map<std::string, size_t>> counts;
  auto subscription = node->create_subscription<tf2_msgs::msg::TFMessage>(
    "/tf", rclcpp::QoS(100),
    [&counts](tf2_msgs::msg::TFMessage::ConstSharedPtr msg,
    const rclcpp::MessageInfo & info) {
      const auto gid = gid_text(info.get_rmw_message_info().publisher_gid.data);
      for (const auto & transform : msg->transforms) {
        ++counts[gid][transform.header.frame_id + " -> " + transform.child_frame_id];
      }
    });
  const auto end = std::chrono::steady_clock::now() + std::chrono::seconds(10);
  while (rclcpp::ok() && std::chrono::steady_clock::now() < end) {
    rclcpp::spin_some(node);
    std::this_thread::sleep_for(std::chrono::milliseconds(5));
  }
  for (const auto & endpoint : node->get_publishers_info_by_topic("/tf")) {
    const auto gid = gid_text(endpoint.endpoint_gid());
    std::cout << endpoint.node_name() << " gid=" << gid << '\n';
    if (counts[gid].empty()) {
      std::cout << "  observed transforms: 0\n";
    }
    for (const auto & edge : counts[gid]) {
      std::cout << "  " << edge.first << ": " << edge.second << '\n';
    }
  }
  rclcpp::shutdown();
  return 0;
}
