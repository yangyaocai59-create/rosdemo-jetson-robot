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

#ifndef ROSDEMO_BASE__ODOMETRY_HPP_
#define ROSDEMO_BASE__ODOMETRY_HPP_

#include <array>
#include <cstdint>
#include <optional>
#include <string>

#include <builtin_interfaces/msg/time.hpp>
#include <geometry_msgs/msg/transform_stamped.hpp>
#include <nav_msgs/msg/odometry.hpp>

#include "rosdemo_base/protocol_v1.hpp"

namespace rosdemo_base
{

struct OdometryConfig
{
  double counts_per_wheel_revolution{1560.0};
  double wheel_diameter_m{0.065};
  double track_width_m{0.210};
  std::string odom_frame_id{"odom"};
  std::string base_footprint_frame_id{"base_footprint"};
  std::array<double, 3> pose_covariance_diagonal{2.5e-3, 2.5e-3, 7.6e-3};
  std::array<double, 3> twist_covariance_diagonal{1.0e-4, 4.0e-4, 2.5e-3};
};

struct OdometryState
{
  double x_m{};
  double y_m{};
  double yaw_rad{};
  double linear_x_m_s{};
  double angular_z_rad_s{};
  double left_distance_m{};
  double right_distance_m{};
};

class WheelOdometry
{
public:
  explicit WheelOdometry(const OdometryConfig & config);

  void update(const protocol_v1::WheelState & wheel);
  void beginNewSession() noexcept;
  void reset() noexcept;

  bool initialized() const noexcept;
  const OdometryState & state() const noexcept;

private:
  double metres_per_count_{};
  double track_width_m_{};
  OdometryState state_;
  std::optional<std::array<std::int64_t, 4>> previous_counts_;
};

nav_msgs::msg::Odometry makeOdometryMessage(
  const OdometryState & state,
  const builtin_interfaces::msg::Time & stamp,
  const OdometryConfig & config);

geometry_msgs::msg::TransformStamped makeOdometryTransform(
  const OdometryState & state,
  const builtin_interfaces::msg::Time & stamp,
  const OdometryConfig & config);

}  // namespace rosdemo_base

#endif  // ROSDEMO_BASE__ODOMETRY_HPP_
