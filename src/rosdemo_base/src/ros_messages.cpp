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

#include "rosdemo_base/ros_messages.hpp"

#include <cmath>
#include <limits>
#include <sstream>
#include <string>
#include <utility>

#include <diagnostic_msgs/msg/diagnostic_status.hpp>
#include <diagnostic_msgs/msg/key_value.hpp>

namespace rosdemo_base
{
namespace
{

constexpr double kTwoPi = 6.28318530717958647692;
constexpr double kMilliToSi = 0.001;
constexpr std::int64_t kNanosecondsPerMillisecond = 1000000LL;

using DiagnosticStatus = diagnostic_msgs::msg::DiagnosticStatus;

void addValue(DiagnosticStatus & status, std::string key, std::string value)
{
  diagnostic_msgs::msg::KeyValue item;
  item.key = std::move(key);
  item.value = std::move(value);
  status.values.push_back(std::move(item));
}

template<typename T>
void addNumericValue(DiagnosticStatus & status, const std::string & key, T value)
{
  addValue(status, key, std::to_string(value));
}

DiagnosticStatus makeStatus(
  std::string name,
  std::string hardware_id,
  std::uint8_t level,
  std::string message)
{
  DiagnosticStatus status;
  status.name = std::move(name);
  status.hardware_id = std::move(hardware_id);
  status.level = level;
  status.message = std::move(message);
  return status;
}

std::string formatRate(double value)
{
  std::ostringstream stream;
  stream.setf(std::ios::fixed);
  stream.precision(1);
  stream << value;
  return stream.str();
}

}  // namespace

const char * runtimeStateName(std::uint8_t value) noexcept
{
  constexpr std::array<const char *, 5> names{"INIT", "IDLE", "ACTIVE", "FAULT", "ESTOP"};
  return value < names.size() ? names[value] : "UNKNOWN";
}

const char * runtimeFaultName(std::uint8_t value) noexcept
{
  constexpr std::array<const char *, 6> names{
    "NONE", "INVALID_COMMAND", "DIAGNOSTIC_CONFLICT", "CONTROLLER_START",
    "CONTROLLER_RUNTIME", "HEALTH_MANAGER"};
  return value < names.size() ? names[value] : "UNKNOWN";
}

const char * controllerFaultName(std::uint8_t value) noexcept
{
  constexpr std::array<const char *, 9> names{
    "NONE", "INVALID_COMMAND", "ESTOP", "SPEED_SNAPSHOT", "CONTROL_UPDATE",
    "OUTPUT", "OVERSPEED", "COMMAND_TIMEOUT", "CONTROL_TIMING"};
  return value < names.size() ? names[value] : "UNKNOWN";
}

const char * stopReasonName(std::uint8_t value) noexcept
{
  constexpr std::array<const char *, 8> names{
    "NONE", "ZERO_COMMAND", "EXPLICIT", "COMMAND_TIMEOUT", "DIAGNOSTIC",
    "ESTOP", "FAULT", "TRANSPORT_LOST"};
  return value < names.size() ? names[value] : "UNKNOWN";
}

std::int64_t McuTimeMapper::toRosNanoseconds(
  std::uint32_t mcu_time_ms,
  std::int64_t reception_time_ns) noexcept
{
  if (!initialized_) {
    initialized_ = true;
    anchor_mcu_time_ms_ = mcu_time_ms;
    anchor_ros_time_ns_ = reception_time_ns;
    return reception_time_ns;
  }

  const auto forward_delta = static_cast<std::uint32_t>(mcu_time_ms - anchor_mcu_time_ms_);
  std::int64_t signed_delta_ms{};
  if (forward_delta <= 0x7FFFFFFFU) {
    signed_delta_ms = static_cast<std::int64_t>(forward_delta);
  } else {
    const auto backward_delta =
      static_cast<std::uint32_t>(anchor_mcu_time_ms_ - mcu_time_ms);
    signed_delta_ms = -static_cast<std::int64_t>(backward_delta);
  }
  return anchor_ros_time_ns_ + signed_delta_ms * kNanosecondsPerMillisecond;
}

void McuTimeMapper::reset() noexcept
{
  initialized_ = false;
  anchor_mcu_time_ms_ = 0U;
  anchor_ros_time_ns_ = 0;
}

sensor_msgs::msg::JointState WheelJointStateMapper::makeMessage(
  const protocol_v1::WheelState & wheel,
  const builtin_interfaces::msg::Time & stamp,
  const RosMessageConfig & config)
{
  if (!origin_) {
    origin_ = wheel.accumulated_count;
  }
  sensor_msgs::msg::JointState message;
  message.header.stamp = stamp;
  message.name.assign(config.wheel_joint_names.begin(), config.wheel_joint_names.end());
  message.position.resize(4U);
  message.velocity.resize(4U);
  const double radians_per_count = kTwoPi / config.counts_per_wheel_revolution;
  for (std::size_t index = 0U; index < 4U; ++index) {
    const auto relative_count =
      static_cast<long double>(wheel.accumulated_count[index]) -
      static_cast<long double>((*origin_)[index]);
    message.position[index] = static_cast<double>(relative_count) * radians_per_count;
    message.velocity[index] =
      static_cast<double>(wheel.filtered_counts_per_second[index]) * radians_per_count;
  }
  return message;
}

void WheelJointStateMapper::reset() noexcept
{
  origin_.reset();
}

bool WheelJointStateMapper::initialized() const noexcept
{
  return origin_.has_value();
}

sensor_msgs::msg::Imu makeImuMessage(
  const protocol_v1::ImuState & imu,
  const builtin_interfaces::msg::Time & stamp,
  const RosMessageConfig & config)
{
  sensor_msgs::msg::Imu message;
  message.header.stamp = stamp;
  message.header.frame_id = config.imu_frame_id;
  message.orientation.w = 1.0;
  message.orientation_covariance[0] = -1.0;
  message.angular_velocity.x =
    static_cast<double>(imu.angular_velocity_mrad_s[0]) * kMilliToSi;
  message.angular_velocity.y =
    static_cast<double>(imu.angular_velocity_mrad_s[1]) * kMilliToSi;
  message.angular_velocity.z =
    static_cast<double>(imu.angular_velocity_mrad_s[2]) * kMilliToSi;
  message.linear_acceleration.x =
    static_cast<double>(imu.linear_acceleration_mm_s2[0]) * kMilliToSi;
  message.linear_acceleration.y =
    static_cast<double>(imu.linear_acceleration_mm_s2[1]) * kMilliToSi;
  message.linear_acceleration.z =
    static_cast<double>(imu.linear_acceleration_mm_s2[2]) * kMilliToSi;
  for (std::size_t index = 0U; index < 3U; ++index) {
    const auto diagonal_index = 3U * index + index;
    message.angular_velocity_covariance[diagonal_index] =
      config.imu_angular_velocity_covariance_diagonal[index];
    message.linear_acceleration_covariance[diagonal_index] =
      config.imu_linear_acceleration_covariance_diagonal[index];
  }
  return message;
}

sensor_msgs::msg::Imu makeImuMessage(
  const protocol_v1::ImuRawV2 & imu,
  const builtin_interfaces::msg::Time & stamp,
  const RosMessageConfig & config)
{
  sensor_msgs::msg::Imu message;
  message.header.stamp = stamp;
  message.header.frame_id = config.imu_frame_id;
  message.orientation.w = 1.0;
  message.orientation_covariance[0] = -1.0;
  constexpr double kGravity = 9.80665;
  constexpr double kRadPerDegree = 0.017453292519943295769;
  const double gyro_scale = static_cast<double>(imu.gyro_sensitivity_x10) / 10.0;
  const double accel_scale = static_cast<double>(imu.accel_sensitivity);
  std::array<double, 3> angular_velocity{};
  std::array<double, 3> linear_acceleration{};
  for (std::size_t index = 0U; index < 3U; ++index) {
    const double bias_raw = static_cast<double>(imu.gyro_bias_milli_raw[index]) / 1000.0;
    const double residual_raw =
      static_cast<double>(imu.angular_velocity_raw[index]) - bias_raw;
    angular_velocity[index] = residual_raw / gyro_scale * kRadPerDegree;
    linear_acceleration[index] =
      static_cast<double>(imu.linear_acceleration_raw[index]) / accel_scale * kGravity;
    const auto diagonal_index = 3U * index + index;
    message.angular_velocity_covariance[diagonal_index] =
      config.imu_angular_velocity_covariance_diagonal[index];
    message.linear_acceleration_covariance[diagonal_index] =
      config.imu_linear_acceleration_covariance_diagonal[index];
  }
  message.angular_velocity.x = angular_velocity[0];
  message.angular_velocity.y = angular_velocity[1];
  message.angular_velocity.z = angular_velocity[2];
  message.linear_acceleration.x = linear_acceleration[0];
  message.linear_acceleration.y = linear_acceleration[1];
  message.linear_acceleration.z = linear_acceleration[2];
  return message;
}

sensor_msgs::msg::BatteryState makeBatteryMessage(
  const protocol_v1::BatteryState & battery,
  const builtin_interfaces::msg::Time & stamp,
  const RosMessageConfig & config)
{
  sensor_msgs::msg::BatteryState message;
  message.header.stamp = stamp;
  message.header.frame_id = config.battery_frame_id;
  const float unknown = std::numeric_limits<float>::quiet_NaN();
  const bool valid = (battery.flags & 0x01U) != 0U;
  message.voltage = valid ? static_cast<float>(battery.motor_bus_mv) * 0.001F : unknown;
  message.temperature = unknown;
  message.current = unknown;
  message.charge = unknown;
  message.capacity = unknown;
  message.design_capacity = unknown;
  message.percentage = unknown;
  message.power_supply_status = sensor_msgs::msg::BatteryState::POWER_SUPPLY_STATUS_UNKNOWN;
  message.power_supply_health = sensor_msgs::msg::BatteryState::POWER_SUPPLY_HEALTH_UNKNOWN;
  message.power_supply_technology =
    sensor_msgs::msg::BatteryState::POWER_SUPPLY_TECHNOLOGY_UNKNOWN;
  message.present = valid;
  message.location = config.battery_location;
  return message;
}

diagnostic_msgs::msg::DiagnosticArray makeDiagnosticArray(
  const DiagnosticSnapshot & snapshot,
  const builtin_interfaces::msg::Time & stamp)
{
  diagnostic_msgs::msg::DiagnosticArray array;
  array.header.stamp = stamp;

  std::uint8_t connection_level = DiagnosticStatus::STALE;
  std::string connection_summary = snapshot.connection_message;
  if (snapshot.connected && snapshot.synchronized) {
    connection_level = DiagnosticStatus::OK;
    connection_summary = "USB CDC session synchronized";
  } else if (snapshot.connected) {
    connection_summary = "USB CDC connected; waiting for matching ACK";
  } else if (connection_summary.empty()) {
    connection_summary = "USB CDC disconnected";
  }
  auto connection = makeStatus(
    "rosdemo_base/connection", snapshot.hardware_id, connection_level,
    connection_summary);
  addValue(connection, "connected", snapshot.connected ? "true" : "false");
  addValue(connection, "synchronized", snapshot.synchronized ? "true" : "false");
  array.status.push_back(std::move(connection));

  auto telemetry = makeStatus(
    "rosdemo_base/telemetry", snapshot.hardware_id, DiagnosticStatus::STALE,
    "telemetry unavailable");
  addValue(telemetry, "status_hz", formatRate(snapshot.receive_hz[0]));
  addValue(telemetry, "wheel_hz", formatRate(snapshot.receive_hz[1]));
  addValue(telemetry, "battery_hz", formatRate(snapshot.receive_hz[2]));
  addValue(telemetry, "imu_hz", formatRate(snapshot.receive_hz[3]));
  if (snapshot.connected && snapshot.synchronized) {
    const bool rates_healthy =
      snapshot.receive_hz[0] >= 5.0 && snapshot.receive_hz[1] >= 10.0 &&
      snapshot.receive_hz[2] >= 1.0 && snapshot.receive_hz[3] >= 80.0;
    telemetry.level = rates_healthy ? DiagnosticStatus::OK : DiagnosticStatus::WARN;
    telemetry.message = rates_healthy ? "telemetry rates healthy" : "telemetry rate below limit";
  }
  array.status.push_back(std::move(telemetry));

  const auto host_errors =
    snapshot.parser_statistics.crc_errors + snapshot.parser_statistics.version_errors +
    snapshot.parser_statistics.length_errors + snapshot.parser_statistics.discarded_bytes +
    snapshot.counters.rejected_ack + snapshot.counters.malformed_known_messages +
    snapshot.counters.unexpected_messages +
    snapshot.counters.timestamp_regressions;
  std::uint64_t controller_errors{};
  if (snapshot.status) {
    controller_errors =
      static_cast<std::uint64_t>(snapshot.status->crc_errors) +
      static_cast<std::uint64_t>(snapshot.status->rx_overflow_packets) +
      static_cast<std::uint64_t>(snapshot.status->dropped_tx_frames);
  }
  auto protocol = makeStatus(
    "rosdemo_base/protocol", snapshot.hardware_id,
    (host_errors == 0U && controller_errors == 0U) ? DiagnosticStatus::OK : DiagnosticStatus::WARN,
    (host_errors == 0U && controller_errors == 0U) ?
    "no communication errors" : "communication error counters are nonzero");
  if (!snapshot.connected || !snapshot.synchronized) {
    protocol.level = DiagnosticStatus::STALE;
    protocol.message = "protocol session unavailable";
  }
  addNumericValue(protocol, "host_valid_frames", snapshot.parser_statistics.valid_frames);
  addNumericValue(protocol, "host_crc_errors", snapshot.parser_statistics.crc_errors);
  addNumericValue(protocol, "host_version_errors", snapshot.parser_statistics.version_errors);
  addNumericValue(protocol, "host_length_errors", snapshot.parser_statistics.length_errors);
  addNumericValue(protocol, "host_discarded_bytes", snapshot.parser_statistics.discarded_bytes);
  addNumericValue(protocol, "rejected_ack", snapshot.counters.rejected_ack);
  addNumericValue(protocol, "malformed_messages", snapshot.counters.malformed_known_messages);
  addNumericValue(protocol, "unexpected_messages", snapshot.counters.unexpected_messages);
  addNumericValue(protocol, "timestamp_duplicates", snapshot.counters.timestamp_duplicates);
  addNumericValue(protocol, "timestamp_regressions", snapshot.counters.timestamp_regressions);
  if (snapshot.status) {
    addNumericValue(protocol, "mcu_crc_errors", snapshot.status->crc_errors);
    addNumericValue(protocol, "mcu_rx_overflow_packets", snapshot.status->rx_overflow_packets);
    addNumericValue(protocol, "mcu_dropped_tx_frames", snapshot.status->dropped_tx_frames);
  }
  array.status.push_back(std::move(protocol));

  auto chassis = makeStatus(
    "rosdemo_base/chassis", snapshot.hardware_id, DiagnosticStatus::STALE,
    "STATUS unavailable");
  if (snapshot.status) {
    const auto & status = *snapshot.status;
    const bool invalid_state = status.runtime_state > 4U;
    const bool active = status.runtime_state == 2U;
    const bool unexpected_request = !active &&
      (status.requested_linear_x_mm_s != 0 || status.requested_angular_z_mrad_s != 0);
    const bool unsafe = invalid_state ||
      status.runtime_state == 3U || status.runtime_state == 4U ||
      status.runtime_fault != 0U || status.controller_fault != 0U ||
      unexpected_request;
    chassis.level = unsafe ? DiagnosticStatus::ERROR :
      ((status.runtime_state == 1U || active) ? DiagnosticStatus::OK : DiagnosticStatus::WARN);
    const bool reported_fault = invalid_state ||
      status.runtime_state == 3U || status.runtime_state == 4U ||
      status.runtime_fault != 0U || status.controller_fault != 0U;
    chassis.message = unsafe ?
      (reported_fault ? "fault, E-stop, or inconsistent motion state" :
      "non-ACTIVE state with nonzero requested velocity") :
      (active ? "ACTIVE" :
      (status.runtime_state == 1U ? "IDLE with zero requested velocity" :
      "chassis initializing"));
    addNumericValue(chassis, "runtime_state", status.runtime_state);
    addValue(chassis, "runtime_state_name", runtimeStateName(status.runtime_state));
    addNumericValue(chassis, "runtime_fault", status.runtime_fault);
    addValue(chassis, "runtime_fault_name", runtimeFaultName(status.runtime_fault));
    addNumericValue(chassis, "controller_fault", status.controller_fault);
    addValue(chassis, "controller_fault_name", controllerFaultName(status.controller_fault));
    addNumericValue(chassis, "last_stop_reason", status.last_stop_reason);
    addValue(chassis, "last_stop_reason_name", stopReasonName(status.last_stop_reason));
    addNumericValue(chassis, "flags", status.flags);
    addValue(
      chassis, "health_fault_latched", (status.flags & 0x0080U) != 0U ? "true" : "false");
    addValue(chassis, "estop_latched", (status.flags & 0x0004U) != 0U ? "true" : "false");
    addValue(chassis, "estop_input_active", (status.flags & 0x0008U) != 0U ? "true" : "false");
    addNumericValue(chassis, "requested_linear_x_mm_s", status.requested_linear_x_mm_s);
    addNumericValue(chassis, "requested_angular_z_mrad_s", status.requested_angular_z_mrad_s);
  }
  array.status.push_back(std::move(chassis));

  auto battery = makeStatus(
    "rosdemo_base/motor_bus", snapshot.hardware_id, DiagnosticStatus::STALE,
    "BATTERY_STATE unavailable");
  if (snapshot.battery_state) {
    const auto & state = *snapshot.battery_state;
    const bool valid = (state.flags & 0x01U) != 0U;
    const bool critical = state.state == 4U || (state.flags & 0x08U) != 0U;
    const bool adc_fault = state.state == 5U || (state.flags & 0x10U) != 0U;
    const bool invalid_state = state.state > 5U;
    const bool error = !valid || critical || adc_fault || invalid_state ||
      state.consecutive_errors != 0U;
    const bool monitor_only = state.state == 1U || (state.flags & 0x02U) == 0U;
    const bool low = state.state == 3U || (state.flags & 0x04U) != 0U;
    battery.level = error ? DiagnosticStatus::ERROR :
      ((low || monitor_only) ? DiagnosticStatus::WARN : DiagnosticStatus::OK);
    battery.message = error ? "motor-bus measurement invalid or critical" :
      (low ? "motor-bus voltage low" :
      (monitor_only ? "motor-bus monitor only; battery SOC unavailable" :
      "motor-bus voltage normal"));
    addNumericValue(battery, "motor_bus_mv", state.motor_bus_mv);
    addNumericValue(battery, "state", state.state);
    addNumericValue(battery, "flags", state.flags);
    addNumericValue(battery, "adc_errors", state.adc_errors);
    addNumericValue(battery, "consecutive_errors", state.consecutive_errors);
    addNumericValue(battery, "low_threshold_mv", state.low_threshold_mv);
    addNumericValue(battery, "critical_threshold_mv", state.critical_threshold_mv);
  }
  array.status.push_back(std::move(battery));

  auto imu = makeStatus(
    "rosdemo_base/imu", snapshot.hardware_id, DiagnosticStatus::STALE,
    "IMU_STATE unavailable");
  if (snapshot.imu_state) {
    const auto & state = *snapshot.imu_state;
    const bool valid = (state.flags & protocol_v1::kImuFlagValid) != 0U;
    const bool bias_valid = (state.flags & protocol_v1::kImuFlagGyroBiasValid) != 0U;
    const bool initialized = (state.flags & protocol_v1::kImuFlagInitialized) != 0U;
    const bool calibration_active =
      (state.flags & protocol_v1::kImuFlagCalibrationActive) != 0U;
    const bool calibration_result_valid =
      (state.flags & protocol_v1::kImuFlagCalibrationResultValid) != 0U;
    const bool calibration_last_success =
      (state.flags & protocol_v1::kImuFlagCalibrationLastSuccess) != 0U;
    const bool calibration_last_moved =
      (state.flags & protocol_v1::kImuFlagCalibrationLastMoved) != 0U;
    const bool calibration_last_range =
      (state.flags & protocol_v1::kImuFlagCalibrationLastRange) != 0U;
    const bool error = !valid || state.state == 3U || state.state == 4U ||
      state.state > 4U ||
      state.consecutive_errors != 0U;
    imu.level = error ? DiagnosticStatus::ERROR :
      ((calibration_active || !bias_valid || state.state != 2U) ?
      DiagnosticStatus::WARN : DiagnosticStatus::OK);
    imu.message = error ? "IMU invalid or unavailable" :
      (calibration_active ? "IMU calibration active; keep chassis still" :
      (!bias_valid ? "IMU valid; runtime gyro bias is not calibrated" :
      (state.state == 2U ? "IMU READY with calibrated gyro bias" : "IMU initializing")));
    addNumericValue(imu, "state", state.state);
    addValue(imu, "valid", valid ? "true" : "false");
    addValue(imu, "gyro_bias_valid", bias_valid ? "true" : "false");
    addValue(imu, "service_initialized", initialized ? "true" : "false");
    addValue(imu, "calibration_active", calibration_active ? "true" : "false");
    addValue(
      imu, "calibration_result_valid", calibration_result_valid ? "true" : "false");
    addValue(
      imu, "calibration_last_success", calibration_last_success ? "true" : "false");
    addValue(imu, "calibration_last_moved", calibration_last_moved ? "true" : "false");
    addValue(imu, "calibration_last_range", calibration_last_range ? "true" : "false");
    addNumericValue(imu, "read_errors", state.read_errors);
    addNumericValue(imu, "consecutive_errors", state.consecutive_errors);
    addNumericValue(imu, "temperature_millidegrees_c", state.temperature_millidegrees_c);
    if (snapshot.imu_raw_v2) {
      const auto & raw = *snapshot.imu_raw_v2;
      addValue(imu, "stream", "RAW_V2");
      addNumericValue(imu, "raw_format", raw.format);
      addNumericValue(imu, "gyro_bias_milli_raw_x", raw.gyro_bias_milli_raw[0]);
      addNumericValue(imu, "gyro_bias_milli_raw_y", raw.gyro_bias_milli_raw[1]);
      addNumericValue(imu, "gyro_bias_milli_raw_z", raw.gyro_bias_milli_raw[2]);
      addNumericValue(imu, "gyro_sensitivity_x10", raw.gyro_sensitivity_x10);
      addNumericValue(imu, "raw_sample_count", raw.sample_count);
    }
  }
  array.status.push_back(std::move(imu));

  return array;
}

}  // namespace rosdemo_base
