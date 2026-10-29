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

#include <gtest/gtest.h>

#include <cmath>
#include <stdexcept>

#include "rosdemo_base/odometry.hpp"

namespace
{

constexpr double kPi = 3.14159265358979323846;

rosdemo_base::protocol_v1::WheelState wheelSample(
  std::array<std::int64_t, 4> counts,
  std::array<std::int32_t, 4> counts_per_second = {})
{
  rosdemo_base::protocol_v1::WheelState wheel;
  wheel.accumulated_count = counts;
  wheel.filtered_counts_per_second = counts_per_second;
  return wheel;
}

TEST(WheelOdometry, RejectsInvalidGeometry)
{
  rosdemo_base::OdometryConfig config;
  config.track_width_m = 0.0;
  EXPECT_THROW(rosdemo_base::WheelOdometry odometry(config), std::invalid_argument);
  config.track_width_m = 0.210;
  config.odom_frame_id = "base_footprint";
  EXPECT_THROW(rosdemo_base::WheelOdometry odometry(config), std::invalid_argument);
}

TEST(WheelOdometry, FirstSampleDefinesOriginAndStraightMotionMatchesReference)
{
  rosdemo_base::OdometryConfig config;
  rosdemo_base::WheelOdometry odometry(config);
  odometry.update(wheelSample({100, -200, 300, -400}));
  EXPECT_TRUE(odometry.initialized());
  EXPECT_DOUBLE_EQ(odometry.state().x_m, 0.0);
  EXPECT_DOUBLE_EQ(odometry.state().y_m, 0.0);
  EXPECT_DOUBLE_EQ(odometry.state().yaw_rad, 0.0);

  odometry.update(wheelSample({1660, 1360, 1860, 1160}));
  EXPECT_NEAR(odometry.state().x_m, kPi * 0.065, 1.0e-12);
  EXPECT_NEAR(odometry.state().y_m, 0.0, 1.0e-12);
  EXPECT_NEAR(odometry.state().yaw_rad, 0.0, 1.0e-12);
}

TEST(WheelOdometry, LeftAndRightPivotsFollowRosYawConvention)
{
  rosdemo_base::OdometryConfig config;
  rosdemo_base::WheelOdometry left(config);
  left.update(wheelSample({0, 0, 0, 0}));
  left.update(wheelSample({-780, -780, 780, 780}));
  EXPECT_NEAR(left.state().x_m, 0.0, 1.0e-12);
  EXPECT_NEAR(left.state().y_m, 0.0, 1.0e-12);
  EXPECT_GT(left.state().yaw_rad, 0.0);

  rosdemo_base::WheelOdometry right(config);
  right.update(wheelSample({0, 0, 0, 0}));
  right.update(wheelSample({780, 780, -780, -780}));
  EXPECT_LT(right.state().yaw_rad, 0.0);
  EXPECT_NEAR(right.state().yaw_rad, -left.state().yaw_rad, 1.0e-12);
}

TEST(WheelOdometry, UsesExactArcIntegrationAndFilteredSpeed)
{
  rosdemo_base::OdometryConfig config;
  rosdemo_base::WheelOdometry odometry(config);
  odometry.update(wheelSample({0, 0, 0, 0}));
  odometry.update(wheelSample({780, 780, 1560, 1560}, {100, 100, 200, 200}));

  const double metres_per_count = kPi * 0.065 / 1560.0;
  const double left = 780.0 * metres_per_count;
  const double right = 1560.0 * metres_per_count;
  const double distance = 0.5 * (left + right);
  const double yaw = (right - left) / 0.210;
  const double radius = distance / yaw;
  EXPECT_NEAR(odometry.state().x_m, radius * std::sin(yaw), 1.0e-12);
  EXPECT_NEAR(odometry.state().y_m, radius * (1.0 - std::cos(yaw)), 1.0e-12);
  EXPECT_NEAR(odometry.state().yaw_rad, yaw, 1.0e-12);
  EXPECT_NEAR(odometry.state().linear_x_m_s, 150.0 * metres_per_count, 1.0e-12);
  EXPECT_NEAR(
    odometry.state().angular_z_rad_s,
    100.0 * metres_per_count / 0.210, 1.0e-12);
}

TEST(WheelOdometry, NewSessionPreservesPoseWithoutApplyingDisconnectedCountJump)
{
  rosdemo_base::WheelOdometry odometry(rosdemo_base::OdometryConfig{});
  odometry.update(wheelSample({0, 0, 0, 0}));
  odometry.update(wheelSample({100, 100, 100, 100}));
  const auto x_before = odometry.state().x_m;

  odometry.beginNewSession();
  EXPECT_FALSE(odometry.initialized());
  EXPECT_DOUBLE_EQ(odometry.state().linear_x_m_s, 0.0);
  odometry.update(wheelSample({50000, 50000, 50000, 50000}));
  EXPECT_NEAR(odometry.state().x_m, x_before, 1.0e-15);

  odometry.update(wheelSample({50100, 50100, 50100, 50100}));
  EXPECT_GT(odometry.state().x_m, x_before);
}

TEST(WheelOdometry, BuildsConsistentOdomMessageAndTransform)
{
  rosdemo_base::OdometryConfig config;
  rosdemo_base::OdometryState state;
  state.x_m = 1.25;
  state.y_m = -0.5;
  state.yaw_rad = 0.75;
  state.linear_x_m_s = 0.1;
  state.angular_z_rad_s = -0.2;
  config.pose_covariance_diagonal = {0.1, 0.2, 0.3};
  config.twist_covariance_diagonal = {0.4, 0.5, 0.6};
  builtin_interfaces::msg::Time stamp;
  stamp.sec = 42;
  stamp.nanosec = 123U;

  const auto message = rosdemo_base::makeOdometryMessage(state, stamp, config);
  const auto transform = rosdemo_base::makeOdometryTransform(state, stamp, config);

  EXPECT_EQ(message.header.frame_id, "odom");
  EXPECT_EQ(message.child_frame_id, "base_footprint");
  EXPECT_EQ(message.header.stamp, stamp);
  EXPECT_DOUBLE_EQ(message.pose.pose.position.x, state.x_m);
  EXPECT_DOUBLE_EQ(message.pose.pose.position.y, state.y_m);
  EXPECT_DOUBLE_EQ(message.twist.twist.linear.x, state.linear_x_m_s);
  EXPECT_DOUBLE_EQ(message.twist.twist.angular.z, state.angular_z_rad_s);
  EXPECT_DOUBLE_EQ(message.pose.covariance[0], 0.1);
  EXPECT_DOUBLE_EQ(message.pose.covariance[7], 0.2);
  EXPECT_DOUBLE_EQ(message.pose.covariance[35], 0.3);
  EXPECT_DOUBLE_EQ(message.twist.covariance[0], 0.4);
  EXPECT_DOUBLE_EQ(message.twist.covariance[7], 0.5);
  EXPECT_DOUBLE_EQ(message.twist.covariance[35], 0.6);
  EXPECT_DOUBLE_EQ(message.pose.covariance[14], 1.0e6);
  EXPECT_DOUBLE_EQ(message.twist.covariance[28], 1.0e6);
  EXPECT_NEAR(message.pose.pose.orientation.z, std::sin(0.5 * state.yaw_rad), 1.0e-15);
  EXPECT_NEAR(message.pose.pose.orientation.w, std::cos(0.5 * state.yaw_rad), 1.0e-15);
  EXPECT_EQ(transform.header.stamp, message.header.stamp);
  EXPECT_EQ(transform.header.frame_id, message.header.frame_id);
  EXPECT_EQ(transform.child_frame_id, message.child_frame_id);
  EXPECT_DOUBLE_EQ(transform.transform.translation.x, message.pose.pose.position.x);
  EXPECT_DOUBLE_EQ(transform.transform.translation.y, message.pose.pose.position.y);
  EXPECT_DOUBLE_EQ(transform.transform.rotation.z, message.pose.pose.orientation.z);
  EXPECT_DOUBLE_EQ(transform.transform.rotation.w, message.pose.pose.orientation.w);
}

}  // namespace
