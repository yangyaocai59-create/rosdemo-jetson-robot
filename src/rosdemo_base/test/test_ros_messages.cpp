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

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <stdexcept>
#include <string>

#include <diagnostic_msgs/msg/diagnostic_status.hpp>

#include "rosdemo_base/ros_messages.hpp"

namespace
{

constexpr double kPi = 3.14159265358979323846;

const diagnostic_msgs::msg::DiagnosticStatus & findStatus(
  const diagnostic_msgs::msg::DiagnosticArray & array,
  const std::string & name)
{
  for (const auto & status : array.status) {
    if (status.name == name) {
      return status;
    }
  }
  throw std::runtime_error("diagnostic status not found: " + name);
}

TEST(RosMessages, ExposesReadableRuntimeNames)
{
  EXPECT_STREQ(rosdemo_base::runtimeStateName(3U), "FAULT");
  EXPECT_STREQ(rosdemo_base::runtimeFaultName(5U), "HEALTH_MANAGER");
  EXPECT_STREQ(rosdemo_base::controllerFaultName(6U), "OVERSPEED");
  EXPECT_STREQ(rosdemo_base::stopReasonName(7U), "TRANSPORT_LOST");
  EXPECT_STREQ(rosdemo_base::runtimeStateName(99U), "UNKNOWN");
}

TEST(McuTimeMapper, PreservesSampleIntervalsAndHandlesWrap)
{
  rosdemo_base::McuTimeMapper mapper;
  EXPECT_EQ(mapper.toRosNanoseconds(1000U, 10000000000LL), 10000000000LL);
  EXPECT_EQ(mapper.toRosNanoseconds(1010U, 10025000000LL), 10010000000LL);
  EXPECT_EQ(mapper.toRosNanoseconds(900U, 10025000000LL), 9900000000LL);

  mapper.reset();
  EXPECT_EQ(
    mapper.toRosNanoseconds(0xFFFFFFF0U, 20000000000LL),
    20000000000LL);
  EXPECT_EQ(mapper.toRosNanoseconds(0x00000014U, 20100000000LL), 20036000000LL);
}

TEST(RosMessages, WheelJointStateUsesFirstSampleAsLocalOrigin)
{
  rosdemo_base::protocol_v1::WheelState wheel;
  wheel.accumulated_count = {10000, -20000, 30000, -40000};
  wheel.filtered_counts_per_second = {780, -390, 1560, 0};
  rosdemo_base::RosMessageConfig config;
  rosdemo_base::WheelJointStateMapper mapper;
  builtin_interfaces::msg::Time stamp;
  stamp.sec = 12;
  stamp.nanosec = 34U;

  const auto initial = mapper.makeMessage(wheel, stamp, config);

  EXPECT_TRUE(mapper.initialized());
  ASSERT_EQ(initial.position.size(), 4U);
  EXPECT_DOUBLE_EQ(initial.position[0], 0.0);
  EXPECT_DOUBLE_EQ(initial.position[1], 0.0);
  EXPECT_DOUBLE_EQ(initial.position[2], 0.0);
  EXPECT_DOUBLE_EQ(initial.position[3], 0.0);

  wheel.accumulated_count = {11560, -20780, 30390, -40000};
  const auto message = mapper.makeMessage(wheel, stamp, config);

  ASSERT_EQ(message.name.size(), 4U);
  EXPECT_EQ(message.name[0], "left_front_wheel_joint");
  EXPECT_EQ(message.name[1], "left_rear_wheel_joint");
  EXPECT_EQ(message.name[2], "right_front_wheel_joint");
  EXPECT_EQ(message.name[3], "right_rear_wheel_joint");
  ASSERT_EQ(message.position.size(), 4U);
  ASSERT_EQ(message.velocity.size(), 4U);
  EXPECT_NEAR(message.position[0], 2.0 * kPi, 1.0e-12);
  EXPECT_NEAR(message.position[1], -kPi, 1.0e-12);
  EXPECT_NEAR(message.position[2], 0.5 * kPi, 1.0e-12);
  EXPECT_DOUBLE_EQ(message.position[3], 0.0);
  EXPECT_NEAR(message.velocity[0], kPi, 1.0e-12);
  EXPECT_NEAR(message.velocity[1], -0.5 * kPi, 1.0e-12);
  EXPECT_NEAR(message.velocity[2], 2.0 * kPi, 1.0e-12);
  EXPECT_TRUE(message.effort.empty());
  EXPECT_EQ(message.header.stamp, stamp);

  mapper.reset();
  EXPECT_FALSE(mapper.initialized());
  const auto after_reset = mapper.makeMessage(wheel, stamp, config);
  EXPECT_DOUBLE_EQ(after_reset.position[0], 0.0);
  EXPECT_DOUBLE_EQ(after_reset.position[1], 0.0);
  EXPECT_DOUBLE_EQ(after_reset.position[2], 0.0);
  EXPECT_DOUBLE_EQ(after_reset.position[3], 0.0);
}

TEST(RosMessages, ConvertsImuMilliSiAndMarksOrientationUnavailable)
{
  rosdemo_base::protocol_v1::ImuState imu;
  imu.linear_acceleration_mm_s2 = {1000, -2000, 9810};
  imu.angular_velocity_mrad_s = {100, -250, 1500};
  rosdemo_base::RosMessageConfig config;
  config.imu_angular_velocity_covariance_diagonal = {1.0e-5, 2.0e-5, 3.0e-5};
  config.imu_linear_acceleration_covariance_diagonal = {1.0e-3, 2.0e-3, 3.0e-3};
  builtin_interfaces::msg::Time stamp;

  const auto message = rosdemo_base::makeImuMessage(imu, stamp, config);

  EXPECT_EQ(message.header.frame_id, "imu_link");
  EXPECT_DOUBLE_EQ(message.linear_acceleration.x, 1.0);
  EXPECT_DOUBLE_EQ(message.linear_acceleration.y, -2.0);
  EXPECT_DOUBLE_EQ(message.linear_acceleration.z, 9.81);
  EXPECT_DOUBLE_EQ(message.angular_velocity.x, 0.1);
  EXPECT_DOUBLE_EQ(message.angular_velocity.y, -0.25);
  EXPECT_DOUBLE_EQ(message.angular_velocity.z, 1.5);
  EXPECT_DOUBLE_EQ(message.orientation.w, 1.0);
  EXPECT_DOUBLE_EQ(message.orientation_covariance[0], -1.0);
  EXPECT_DOUBLE_EQ(message.angular_velocity_covariance[0], 1.0e-5);
  EXPECT_DOUBLE_EQ(message.angular_velocity_covariance[4], 2.0e-5);
  EXPECT_DOUBLE_EQ(message.angular_velocity_covariance[8], 3.0e-5);
  EXPECT_DOUBLE_EQ(message.linear_acceleration_covariance[0], 1.0e-3);
  EXPECT_DOUBLE_EQ(message.linear_acceleration_covariance[4], 2.0e-3);
  EXPECT_DOUBLE_EQ(message.linear_acceleration_covariance[8], 3.0e-3);
}

TEST(RosMessages, ConvertsRawV2UsingFractionalMilliRawBiasExactlyOnce)
{
  rosdemo_base::protocol_v1::ImuRawV2 imu;
  imu.angular_velocity_raw = {-52, 19, 147};
  imu.gyro_bias_milli_raw = {-52438, 19020, 146592};
  imu.linear_acceleration_raw = {0, 0, 8192};
  imu.gyro_sensitivity_x10 = 655U;
  imu.accel_sensitivity = 8192U;
  rosdemo_base::RosMessageConfig config;
  builtin_interfaces::msg::Time stamp;

  const auto message = rosdemo_base::makeImuMessage(imu, stamp, config);
  const double expected_z =
    (147.0 - 146.592) / 65.5 * kPi / 180.0;
  EXPECT_NEAR(
    message.angular_velocity.x,
    (-52.0 - (-52.438)) / 65.5 * kPi / 180.0, 1.0e-15);
  EXPECT_NEAR(
    message.angular_velocity.y,
    (19.0 - 19.020) / 65.5 * kPi / 180.0, 1.0e-15);
  EXPECT_NEAR(message.angular_velocity.z, expected_z, 1.0e-15);
  EXPECT_NEAR(message.linear_acceleration.z, 9.80665, 1.0e-12);
}

TEST(RosMessages, PublishesMotorBusVoltageWithoutInventingBatterySoc)
{
  rosdemo_base::protocol_v1::BatteryState battery;
  battery.motor_bus_mv = 11583U;
  battery.flags = 0x01U;
  rosdemo_base::RosMessageConfig config;
  builtin_interfaces::msg::Time stamp;

  const auto message = rosdemo_base::makeBatteryMessage(battery, stamp, config);

  EXPECT_NEAR(message.voltage, 11.583F, 1.0e-6F);
  EXPECT_TRUE(message.present);
  EXPECT_TRUE(std::isnan(message.percentage));
  EXPECT_TRUE(std::isnan(message.current));
  EXPECT_TRUE(std::isnan(message.temperature));
  EXPECT_EQ(message.location, "motor_bus_after_dc_dc");
  EXPECT_EQ(
    message.power_supply_status,
    sensor_msgs::msg::BatteryState::POWER_SUPPLY_STATUS_UNKNOWN);

  battery.flags = 0U;
  const auto invalid = rosdemo_base::makeBatteryMessage(battery, stamp, config);
  EXPECT_FALSE(invalid.present);
  EXPECT_TRUE(std::isnan(invalid.voltage));
}

TEST(RosMessages, DiagnosticsExposeKnownMonitorOnlyAndBiasLimitations)
{
  rosdemo_base::DiagnosticSnapshot snapshot;
  snapshot.connected = true;
  snapshot.synchronized = true;
  snapshot.hardware_id = "test-device";
  snapshot.receive_hz = {11.0, 20.0, 2.0, 100.0};
  snapshot.status.emplace();
  snapshot.status->runtime_state = 1U;
  snapshot.battery_state.emplace();
  snapshot.battery_state->state = 1U;
  snapshot.battery_state->flags = 0x01U;
  snapshot.battery_state->motor_bus_mv = 11583U;
  snapshot.imu_state.emplace();
  snapshot.imu_state->state = 2U;
  snapshot.imu_state->flags = 0x05U;
  builtin_interfaces::msg::Time stamp;

  const auto array = rosdemo_base::makeDiagnosticArray(snapshot, stamp);

  ASSERT_EQ(array.status.size(), 6U);
  EXPECT_EQ(
    findStatus(array, "rosdemo_base/connection").level,
    diagnostic_msgs::msg::DiagnosticStatus::OK);
  EXPECT_EQ(
    findStatus(array, "rosdemo_base/telemetry").level,
    diagnostic_msgs::msg::DiagnosticStatus::OK);
  EXPECT_EQ(
    findStatus(array, "rosdemo_base/protocol").level,
    diagnostic_msgs::msg::DiagnosticStatus::OK);
  EXPECT_EQ(
    findStatus(array, "rosdemo_base/chassis").level,
    diagnostic_msgs::msg::DiagnosticStatus::OK);
  EXPECT_EQ(
    findStatus(array, "rosdemo_base/motor_bus").level,
    diagnostic_msgs::msg::DiagnosticStatus::WARN);
  EXPECT_EQ(
    findStatus(array, "rosdemo_base/imu").level,
    diagnostic_msgs::msg::DiagnosticStatus::WARN);
}

TEST(RosMessages, DiagnosticsEscalateUnsafeAndInvalidStates)
{
  rosdemo_base::DiagnosticSnapshot snapshot;
  snapshot.connected = true;
  snapshot.synchronized = true;
  snapshot.hardware_id = "test-device";
  snapshot.receive_hz = {11.0, 20.0, 2.0, 100.0};
  snapshot.parser_statistics.crc_errors = 1U;
  snapshot.status.emplace();
  snapshot.status->runtime_state = 4U;
  snapshot.battery_state.emplace();
  snapshot.battery_state->state = 5U;
  snapshot.imu_state.emplace();
  snapshot.imu_state->state = 4U;
  builtin_interfaces::msg::Time stamp;

  const auto array = rosdemo_base::makeDiagnosticArray(snapshot, stamp);

  EXPECT_EQ(
    findStatus(array, "rosdemo_base/protocol").level,
    diagnostic_msgs::msg::DiagnosticStatus::WARN);
  EXPECT_EQ(
    findStatus(array, "rosdemo_base/chassis").level,
    diagnostic_msgs::msg::DiagnosticStatus::ERROR);
  EXPECT_EQ(
    findStatus(array, "rosdemo_base/motor_bus").level,
    diagnostic_msgs::msg::DiagnosticStatus::ERROR);
  EXPECT_EQ(
    findStatus(array, "rosdemo_base/imu").level,
    diagnostic_msgs::msg::DiagnosticStatus::ERROR);
}

TEST(RosMessages, DiagnosticsAllowActiveButRetainFaultAndIdleRequestErrors)
{
  rosdemo_base::DiagnosticSnapshot snapshot;
  snapshot.status.emplace();
  snapshot.status->runtime_state = 2U;
  snapshot.status->flags = 0x0171U;
  snapshot.status->requested_linear_x_mm_s = 40;
  snapshot.status->requested_angular_z_mrad_s = 380;
  builtin_interfaces::msg::Time stamp;

  auto array = rosdemo_base::makeDiagnosticArray(snapshot, stamp);
  EXPECT_EQ(
    findStatus(array, "rosdemo_base/chassis").level,
    diagnostic_msgs::msg::DiagnosticStatus::OK);
  EXPECT_EQ(findStatus(array, "rosdemo_base/chassis").message, "ACTIVE");

  snapshot.status->runtime_fault = 1U;
  array = rosdemo_base::makeDiagnosticArray(snapshot, stamp);
  EXPECT_EQ(
    findStatus(array, "rosdemo_base/chassis").level,
    diagnostic_msgs::msg::DiagnosticStatus::ERROR);

  snapshot.status->runtime_fault = 0U;
  snapshot.status->controller_fault = 1U;
  array = rosdemo_base::makeDiagnosticArray(snapshot, stamp);
  EXPECT_EQ(
    findStatus(array, "rosdemo_base/chassis").level,
    diagnostic_msgs::msg::DiagnosticStatus::ERROR);

  snapshot.status->controller_fault = 0U;
  snapshot.status->runtime_state = 1U;
  array = rosdemo_base::makeDiagnosticArray(snapshot, stamp);
  EXPECT_EQ(
    findStatus(array, "rosdemo_base/chassis").level,
    diagnostic_msgs::msg::DiagnosticStatus::ERROR);
}

TEST(RosMessages, IdleNonzeroRequestRemainsErrorAndNamesTheReason)
{
  rosdemo_base::DiagnosticSnapshot snapshot;
  snapshot.status.emplace();
  snapshot.status->runtime_state = 1U;
  snapshot.status->requested_angular_z_mrad_s = 60;
  builtin_interfaces::msg::Time stamp;
  auto array = rosdemo_base::makeDiagnosticArray(snapshot, stamp);
  const auto & diagnostic = findStatus(array, "rosdemo_base/chassis");
  EXPECT_EQ(diagnostic.level, diagnostic_msgs::msg::DiagnosticStatus::ERROR);
  EXPECT_EQ(diagnostic.message, "non-ACTIVE state with nonzero requested velocity");
  snapshot.status->runtime_state = 3U;
  snapshot.status->runtime_fault = 5U;
  array = rosdemo_base::makeDiagnosticArray(snapshot, stamp);
  const auto & fault = findStatus(array, "rosdemo_base/chassis");
  EXPECT_EQ(fault.level, diagnostic_msgs::msg::DiagnosticStatus::ERROR);
  EXPECT_EQ(fault.message, "fault, E-stop, or inconsistent motion state");
}

TEST(RosMessages, DiagnosticsExposeActiveImuCalibration)
{
  rosdemo_base::DiagnosticSnapshot snapshot;
  snapshot.connected = true;
  snapshot.synchronized = true;
  snapshot.hardware_id = "test-device";
  snapshot.receive_hz = {11.0, 20.0, 2.0, 100.0};
  snapshot.status.emplace();
  snapshot.status->runtime_state = 1U;
  snapshot.battery_state.emplace();
  snapshot.battery_state->state = 1U;
  snapshot.battery_state->flags = 0x01U;
  snapshot.imu_state.emplace();
  snapshot.imu_state->state = 2U;
  snapshot.imu_state->flags = 0x0DU;
  builtin_interfaces::msg::Time stamp;

  const auto array = rosdemo_base::makeDiagnosticArray(snapshot, stamp);
  const auto & imu = findStatus(array, "rosdemo_base/imu");
  EXPECT_EQ(imu.level, diagnostic_msgs::msg::DiagnosticStatus::WARN);
  EXPECT_EQ(imu.message, "IMU calibration active; keep chassis still");
  const auto active = std::find_if(
    imu.values.begin(), imu.values.end(),
    [](const auto & value) {return value.key == "calibration_active";});
  ASSERT_NE(active, imu.values.end());
  EXPECT_EQ(active->value, "true");
}

TEST(RosMessages, DiagnosticsTreatLowAsWarningAndCriticalFlagAsError)
{
  rosdemo_base::DiagnosticSnapshot snapshot;
  snapshot.connected = true;
  snapshot.synchronized = true;
  snapshot.hardware_id = "test-device";
  snapshot.receive_hz = {11.0, 20.0, 2.0, 100.0};
  snapshot.status.emplace();
  snapshot.status->runtime_state = 1U;
  snapshot.battery_state.emplace();
  snapshot.battery_state->state = 3U;
  snapshot.battery_state->flags = 0x07U;
  snapshot.imu_state.emplace();
  snapshot.imu_state->state = 2U;
  snapshot.imu_state->flags = 0x07U;
  builtin_interfaces::msg::Time stamp;

  const auto low = rosdemo_base::makeDiagnosticArray(snapshot, stamp);
  EXPECT_EQ(
    findStatus(low, "rosdemo_base/motor_bus").level,
    diagnostic_msgs::msg::DiagnosticStatus::WARN);

  snapshot.battery_state->flags = 0x0BU;
  const auto critical = rosdemo_base::makeDiagnosticArray(snapshot, stamp);
  EXPECT_EQ(
    findStatus(critical, "rosdemo_base/motor_bus").level,
    diagnostic_msgs::msg::DiagnosticStatus::ERROR);
}

}  // namespace
