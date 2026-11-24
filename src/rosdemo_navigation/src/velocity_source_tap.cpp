// Read-only DDS provenance tap. Never publishes geometry_msgs/Twist.
// The Humble Python executor drops MessageInfo; use public rclcpp metadata.
#include <algorithm>
#include <array>
#include <cstdint>
#include <memory>
#include <regex>
#include <stdexcept>
#include <string>
#include <rclcpp/rclcpp.hpp>
#include <geometry_msgs/msg/twist.hpp>
#include <rosdemo_task_interfaces/msg/velocity_source_sample.hpp>

class VelocitySourceTap : public rclcpp::Node {
 public:
  using Twist = geometry_msgs::msg::Twist;
  using Sample = rosdemo_task_interfaces::msg::VelocitySourceSample;
  VelocitySourceTap() : Node("foundation_velocity_source_tap",
                             rclcpp::NodeOptions().use_intra_process_comms(false)) {
    session_ = declare_parameter<std::string>("source_session", "");
    instance_ = declare_parameter<std::string>("tap_instance_id", "");
    const std::regex identity("[A-Za-z0-9_.:-]{1,128}");
    if (!std::regex_match(session_, identity) || !std::regex_match(instance_, identity))
      throw std::invalid_argument("explicit source/tap session identities required");
    const auto raw = declare_parameter<std::string>("raw_topic", "/navigation/cmd_vel_raw");
    const auto guarded = declare_parameter<std::string>("guarded_topic", "/navigation/cmd_vel_scan_guarded");
    const auto output = declare_parameter<std::string>("sample_topic", "/navigation/source_samples");
    auto topics = get_node_topics_interface();
    const auto resolved_raw = topics->resolve_topic_name(raw);
    const auto resolved_guarded = topics->resolve_topic_name(guarded);
    const auto resolved_output = topics->resolve_topic_name(output);
    if (resolved_raw == resolved_guarded || resolved_output == resolved_raw ||
        resolved_output == resolved_guarded || resolved_raw == "/cmd_vel" ||
        resolved_guarded == "/cmd_vel" || resolved_output == "/cmd_vel")
      throw std::invalid_argument("distinct pre-final observation topics required");
    auto qos = rclcpp::SensorDataQoS().keep_last(1);
    output_ = create_publisher<Sample>(output, qos);
    raw_ = create_subscription<Twist>(raw, qos,
      [this](Twist::ConstSharedPtr msg, const rclcpp::MessageInfo & info) { emit(*msg, info, 0); });
    guarded_ = create_subscription<Twist>(guarded, qos,
      [this](Twist::ConstSharedPtr msg, const rclcpp::MessageInfo & info) { emit(*msg, info, 1); });
  }
 private:
  void emit(const Twist & msg, const rclcpp::MessageInfo & info, std::size_t kind) {
    const auto & metadata = info.get_rmw_message_info();
    Sample sample;
    sample.schema_version = 1;
    sample.tap_instance_id = instance_;
    sample.source_session = session_;
    sample.source_kind = kind == 0 ? "raw" : "guarded";
    static_assert(RMW_GID_STORAGE_SIZE == 24, "unexpected DDS GID representation");
    std::copy_n(metadata.publisher_gid.data, 24, sample.publisher_gid.begin());
    sample.source_timestamp_ns = metadata.source_timestamp;
    sample.source_sequence = sequence_[kind]++;
    sample.velocity = msg;
    output_->publish(sample);
  }
  std::string session_, instance_;
  std::array<std::uint64_t, 2> sequence_{{0, 0}};
  rclcpp::Publisher<Sample>::SharedPtr output_;
  rclcpp::Subscription<Twist>::SharedPtr raw_, guarded_;
};

int main(int argc, char ** argv) {
  rclcpp::init(argc, argv);
  int result = 0;
  try { rclcpp::spin(std::make_shared<VelocitySourceTap>()); }
  catch (const std::exception &) {
    RCLCPP_ERROR(rclcpp::get_logger("foundation_velocity_source_tap"), "source tap initialization failed");
    result = 2;
  }
  rclcpp::shutdown();
  return result;
}
