// Copyright 2026 Yang
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

#ifndef ROSDEMO_BASE__ROS_MESSAGES_HPP_
#define ROSDEMO_BASE__ROS_MESSAGES_HPP_

#include <array>
#include <cstdint>
#include <optional>
#include <string>

#include <builtin_interfaces/msg/time.hpp>
#include <diagnostic_msgs/msg/diagnostic_array.hpp>
#include <sensor_msgs/msg/battery_state.hpp>
#include <sensor_msgs/msg/imu.hpp>
#include <sensor_msgs/msg/joint_state.hpp>

#include "rosdemo_base/protocol_v1.hpp"
#include "rosdemo_base/read_only_session.hpp"

namespace rosdemo_base
{

struct RosMessageConfig
{
  std::array<std::string, 4> wheel_joint_names{
    "left_front_wheel_joint", "left_rear_wheel_joint",
    "right_front_wheel_joint", "right_rear_wheel_joint"};
  double counts_per_wheel_revolution{1560.0};
  std::string imu_frame_id{"imu_link"};
  std::array<double, 3> imu_angular_velocity_covariance_diagonal{
    4.0e-6, 4.0e-6, 4.0e-6};
  std::array<double, 3> imu_linear_acceleration_covariance_diagonal{
    1.0e-2, 1.0e-2, 1.0e-2};
  std::string battery_frame_id{"base_link"};
  std::string battery_location{"motor_bus_after_dc_dc"};
};

class McuTimeMapper
{
public:
  std::int64_t toRosNanoseconds(
    std::uint32_t mcu_time_ms,
    std::int64_t reception_time_ns) noexcept;
  void reset() noexcept;

private:
  bool initialized_{};
  std::uint32_t anchor_mcu_time_ms_{};
  std::int64_t anchor_ros_time_ns_{};
};

class WheelJointStateMapper
{
public:
  sensor_msgs::msg::JointState makeMessage(
    const protocol_v1::WheelState & wheel,
    const builtin_interfaces::msg::Time & stamp,
    const RosMessageConfig & config);
  void reset() noexcept;
  bool initialized() const noexcept;

private:
  std::optional<std::array<std::int64_t, 4>> origin_;
};

sensor_msgs::msg::Imu makeImuMessage(
  const protocol_v1::ImuState & imu,
  const builtin_interfaces::msg::Time & stamp,
  const RosMessageConfig & config);

sensor_msgs::msg::Imu makeImuMessage(
  const protocol_v1::ImuRawV2 & imu,
  const builtin_interfaces::msg::Time & stamp,
  const RosMessageConfig & config);

sensor_msgs::msg::BatteryState makeBatteryMessage(
  const protocol_v1::BatteryState & battery,
  const builtin_interfaces::msg::Time & stamp,
  const RosMessageConfig & config);

const char * runtimeStateName(std::uint8_t value) noexcept;
const char * runtimeFaultName(std::uint8_t value) noexcept;
const char * controllerFaultName(std::uint8_t value) noexcept;
const char * stopReasonName(std::uint8_t value) noexcept;

struct DiagnosticSnapshot
{
  bool connected{};
  bool synchronized{};
  std::string connection_message;
  std::string hardware_id;
  std::array<double, 4> receive_hz{};
  ReadOnlyCounters counters;
  protocol_v1::ParserStatistics parser_statistics;
  std::optional<protocol_v1::Status> status;
  std::optional<protocol_v1::WheelState> wheel_state;
  std::optional<protocol_v1::BatteryState> battery_state;
  std::optional<protocol_v1::ImuState> imu_state;
  std::optional<protocol_v1::ImuRawV2> imu_raw_v2;
};

diagnostic_msgs::msg::DiagnosticArray makeDiagnosticArray(
  const DiagnosticSnapshot & snapshot,
  const builtin_interfaces::msg::Time & stamp);

}  // namespace rosdemo_base

#endif  // ROSDEMO_BASE__ROS_MESSAGES_HPP_
