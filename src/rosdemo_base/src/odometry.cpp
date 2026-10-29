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

#include "rosdemo_base/odometry.hpp"

#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace rosdemo_base
{
namespace
{

constexpr double kPi = 3.14159265358979323846;
constexpr double kStraightEpsilon = 1.0e-12;

void validateConfig(const OdometryConfig & config)
{
  if (!std::isfinite(config.counts_per_wheel_revolution) ||
    config.counts_per_wheel_revolution <= 0.0)
  {
    throw std::invalid_argument("counts_per_wheel_revolution must be finite and positive");
  }
  if (!std::isfinite(config.wheel_diameter_m) || config.wheel_diameter_m <= 0.0) {
    throw std::invalid_argument("wheel_diameter_m must be finite and positive");
  }
  if (!std::isfinite(config.track_width_m) || config.track_width_m <= 0.0) {
    throw std::invalid_argument("track_width_m must be finite and positive");
  }
  if (config.odom_frame_id.empty() || config.base_footprint_frame_id.empty() ||
    config.odom_frame_id == config.base_footprint_frame_id)
  {
    throw std::invalid_argument(
            "odom and base_footprint frame names must be nonempty and distinct");
  }
  const auto valid_covariance = [](const std::array<double, 3> & diagonal) {
      return std::all_of(
        diagonal.begin(), diagonal.end(),
        [](double value) {return std::isfinite(value) && value > 0.0;});
    };
  if (!valid_covariance(config.pose_covariance_diagonal) ||
    !valid_covariance(config.twist_covariance_diagonal))
  {
    throw std::invalid_argument("odometry covariance diagonals must be finite and positive");
  }
}

void setPlanarOrientation(double yaw_rad, geometry_msgs::msg::Quaternion & orientation)
{
  orientation.x = 0.0;
  orientation.y = 0.0;
  orientation.z = std::sin(0.5 * yaw_rad);
  orientation.w = std::cos(0.5 * yaw_rad);
}

}  // namespace

WheelOdometry::WheelOdometry(const OdometryConfig & config)
{
  validateConfig(config);
  metres_per_count_ =
    kPi * config.wheel_diameter_m / config.counts_per_wheel_revolution;
  track_width_m_ = config.track_width_m;
}

void WheelOdometry::update(const protocol_v1::WheelState & wheel)
{
  const double left_counts_per_second = 0.5 *
    (static_cast<double>(wheel.filtered_counts_per_second[0]) +
    static_cast<double>(wheel.filtered_counts_per_second[1]));
  const double right_counts_per_second = 0.5 *
    (static_cast<double>(wheel.filtered_counts_per_second[2]) +
    static_cast<double>(wheel.filtered_counts_per_second[3]));
  const double left_m_s = left_counts_per_second * metres_per_count_;
  const double right_m_s = right_counts_per_second * metres_per_count_;
  state_.linear_x_m_s = 0.5 * (left_m_s + right_m_s);
  state_.angular_z_rad_s = (right_m_s - left_m_s) / track_width_m_;

  if (!previous_counts_) {
    previous_counts_ = wheel.accumulated_count;
    return;
  }

  std::array<long double, 4> delta_counts{};
  for (std::size_t index = 0U; index < delta_counts.size(); ++index) {
    delta_counts[index] =
      static_cast<long double>(wheel.accumulated_count[index]) -
      static_cast<long double>((*previous_counts_)[index]);
  }
  const double left_delta_m = static_cast<double>(
    0.5L * (delta_counts[0] + delta_counts[1])) * metres_per_count_;
  const double right_delta_m = static_cast<double>(
    0.5L * (delta_counts[2] + delta_counts[3])) * metres_per_count_;
  const double distance_delta_m = 0.5 * (left_delta_m + right_delta_m);
  const double yaw_delta_rad = (right_delta_m - left_delta_m) / track_width_m_;
  const double old_yaw_rad = state_.yaw_rad;
  const double new_yaw_rad = old_yaw_rad + yaw_delta_rad;

  if (std::abs(yaw_delta_rad) < kStraightEpsilon) {
    state_.x_m += distance_delta_m * std::cos(old_yaw_rad);
    state_.y_m += distance_delta_m * std::sin(old_yaw_rad);
  } else {
    const double turn_radius_m = distance_delta_m / yaw_delta_rad;
    state_.x_m += turn_radius_m * (std::sin(new_yaw_rad) - std::sin(old_yaw_rad));
    state_.y_m -= turn_radius_m * (std::cos(new_yaw_rad) - std::cos(old_yaw_rad));
  }
  state_.yaw_rad = std::remainder(new_yaw_rad, 2.0 * kPi);
  state_.left_distance_m += left_delta_m;
  state_.right_distance_m += right_delta_m;
  previous_counts_ = wheel.accumulated_count;
}

void WheelOdometry::beginNewSession() noexcept
{
  previous_counts_.reset();
  state_.linear_x_m_s = 0.0;
  state_.angular_z_rad_s = 0.0;
}

void WheelOdometry::reset() noexcept
{
  previous_counts_.reset();
  state_ = {};
}

bool WheelOdometry::initialized() const noexcept
{
  return previous_counts_.has_value();
}

const OdometryState & WheelOdometry::state() const noexcept
{
  return state_;
}

nav_msgs::msg::Odometry makeOdometryMessage(
  const OdometryState & state,
  const builtin_interfaces::msg::Time & stamp,
  const OdometryConfig & config)
{
  validateConfig(config);
  nav_msgs::msg::Odometry message;
  message.header.stamp = stamp;
  message.header.frame_id = config.odom_frame_id;
  message.child_frame_id = config.base_footprint_frame_id;
  message.pose.pose.position.x = state.x_m;
  message.pose.pose.position.y = state.y_m;
  setPlanarOrientation(state.yaw_rad, message.pose.pose.orientation);
  message.twist.twist.linear.x = state.linear_x_m_s;
  message.twist.twist.angular.z = state.angular_z_rad_s;
  message.pose.covariance[0] = config.pose_covariance_diagonal[0];
  message.pose.covariance[7] = config.pose_covariance_diagonal[1];
  message.pose.covariance[14] = 1.0e6;
  message.pose.covariance[21] = 1.0e6;
  message.pose.covariance[28] = 1.0e6;
  message.pose.covariance[35] = config.pose_covariance_diagonal[2];
  message.twist.covariance[0] = config.twist_covariance_diagonal[0];
  message.twist.covariance[7] = config.twist_covariance_diagonal[1];
  message.twist.covariance[14] = 1.0e6;
  message.twist.covariance[21] = 1.0e6;
  message.twist.covariance[28] = 1.0e6;
  message.twist.covariance[35] = config.twist_covariance_diagonal[2];
  return message;
}

geometry_msgs::msg::TransformStamped makeOdometryTransform(
  const OdometryState & state,
  const builtin_interfaces::msg::Time & stamp,
  const OdometryConfig & config)
{
  validateConfig(config);
  geometry_msgs::msg::TransformStamped transform;
  transform.header.stamp = stamp;
  transform.header.frame_id = config.odom_frame_id;
  transform.child_frame_id = config.base_footprint_frame_id;
  transform.transform.translation.x = state.x_m;
  transform.transform.translation.y = state.y_m;
  transform.transform.translation.z = 0.0;
  setPlanarOrientation(state.yaw_rad, transform.transform.rotation);
  return transform;
}

}  // namespace rosdemo_base
