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

#include "rosdemo_base/imu_calibration.hpp"

#include <algorithm>
#include <utility>

#include "rosdemo_base/velocity_command.hpp"

namespace rosdemo_base
{

ImuCalibrationEligibility evaluateImuCalibrationEligibility(
  bool synchronized,
  const std::optional<protocol_v1::Status> & status,
  const std::optional<protocol_v1::ImuState> & imu) noexcept
{
  if (!synchronized || !status) {
    return ImuCalibrationEligibility::kNotSynchronized;
  }
  if (!statusAllowsMotion(*status)) {
    return ImuCalibrationEligibility::kChassisNotSafe;
  }
  const bool wheels_stopped = std::all_of(
    status->wheel_speed_mm_s.begin(), status->wheel_speed_mm_s.end(),
    [](std::int16_t speed) {return speed == 0;});
  if (!statusIsStopped(*status) || !wheels_stopped) {
    return ImuCalibrationEligibility::kChassisNotStopped;
  }
  if (!imu || imu->state != 2U ||
    (imu->flags & (protocol_v1::kImuFlagValid | protocol_v1::kImuFlagInitialized)) !=
    (protocol_v1::kImuFlagValid | protocol_v1::kImuFlagInitialized))
  {
    return ImuCalibrationEligibility::kImuUnavailable;
  }
  if ((imu->flags & protocol_v1::kImuFlagCalibrationActive) != 0U) {
    return ImuCalibrationEligibility::kAlreadyActive;
  }
  return ImuCalibrationEligibility::kAllowed;
}

const char * imuCalibrationEligibilityMessage(ImuCalibrationEligibility eligibility) noexcept
{
  switch (eligibility) {
    case ImuCalibrationEligibility::kAllowed:
      return "IMU calibration is allowed";
    case ImuCalibrationEligibility::kNotSynchronized:
      return "USB CDC session is not synchronized";
    case ImuCalibrationEligibility::kChassisNotSafe:
      return "chassis runtime is not safe for IMU calibration";
    case ImuCalibrationEligibility::kChassisNotStopped:
      return "chassis and all wheels must be fully stopped";
    case ImuCalibrationEligibility::kImuUnavailable:
      return "IMU is not valid, initialized, and READY";
    case ImuCalibrationEligibility::kAlreadyActive:
      return "STM32 IMU calibration is already active";
  }
  return "unknown IMU calibration eligibility";
}

bool imuIsReadyWithCalibratedBias(
  const std::optional<protocol_v1::ImuState> & imu) noexcept
{
  if (!imu || imu->state != 2U) {
    return false;
  }
  const auto required = static_cast<std::uint8_t>(
    protocol_v1::kImuFlagValid |
    protocol_v1::kImuFlagGyroBiasValid |
    protocol_v1::kImuFlagInitialized);
  return (imu->flags & required) == required &&
         (imu->flags & protocol_v1::kImuFlagCalibrationActive) == 0U;
}

bool ImuCalibrationTransaction::start(
  std::uint16_t sequence,
  TimePoint now,
  std::chrono::milliseconds timeout)
{
  if (!terminal() && state_ != ImuCalibrationState::kIdle) {
    return false;
  }
  if (timeout.count() <= 0) {
    fail("IMU calibration timeout must be positive");
    return false;
  }
  sequence_ = sequence;
  deadline_ = now + timeout;
  active_seen_ = false;
  state_ = ImuCalibrationState::kWaitingForAck;
  message_ = "waiting for CMD_CALIBRATE_IMU ACK";
  return true;
}

std::vector<std::uint8_t> ImuCalibrationTransaction::commandFrame() const
{
  if (state_ != ImuCalibrationState::kWaitingForAck) {
    return {};
  }
  return protocol_v1::encodeFrame(protocol_v1::MessageType::kCmdCalibrateImu, sequence_);
}

void ImuCalibrationTransaction::observeAck(
  std::uint16_t sequence,
  const protocol_v1::Ack & ack)
{
  if (state_ != ImuCalibrationState::kWaitingForAck || sequence != sequence_ ||
    ack.request_type !=
    static_cast<std::uint8_t>(protocol_v1::MessageType::kCmdCalibrateImu))
  {
    return;
  }
  if (ack.result != 0U) {
    fail("STM32 rejected CMD_CALIBRATE_IMU with result=" + std::to_string(ack.result));
    return;
  }
  if (ack.runtime_state != 1U || ack.runtime_fault != 0U) {
    fail("CMD_CALIBRATE_IMU ACK did not report fault-free IDLE");
    return;
  }
  state_ = ImuCalibrationState::kWaitingForActive;
  message_ = "waiting for STM32 calibration-active flag";
}

void ImuCalibrationTransaction::observeImu(const protocol_v1::ImuState & imu)
{
  if (state_ != ImuCalibrationState::kWaitingForActive &&
    state_ != ImuCalibrationState::kWaitingForResult)
  {
    return;
  }
  const bool active = (imu.flags & protocol_v1::kImuFlagCalibrationActive) != 0U;
  if (active) {
    active_seen_ = true;
    state_ = ImuCalibrationState::kWaitingForResult;
    message_ = "STM32 IMU calibration is active";
    return;
  }
  if (!active_seen_ ||
    (imu.flags & protocol_v1::kImuFlagCalibrationResultValid) == 0U)
  {
    return;
  }
  if ((imu.flags & protocol_v1::kImuFlagCalibrationLastMoved) != 0U) {
    fail("IMU calibration failed because chassis motion was detected");
    return;
  }
  if ((imu.flags & protocol_v1::kImuFlagCalibrationLastRange) != 0U) {
    fail("IMU calibration failed because gyro bias exceeded its allowed range");
    return;
  }
  const auto successful_result = static_cast<std::uint8_t>(
    protocol_v1::kImuFlagCalibrationResultValid |
    protocol_v1::kImuFlagCalibrationLastSuccess);
  if (!imuIsReadyWithCalibratedBias(imu) ||
    (imu.flags & successful_result) != successful_result)
  {
    fail("STM32 reported an unsuccessful or incomplete IMU calibration result");
    return;
  }
  state_ = ImuCalibrationState::kSucceeded;
  message_ = "IMU calibration succeeded; motion remains inhibited until a fresh cmd_vel";
}

void ImuCalibrationTransaction::poll(TimePoint now)
{
  if (!terminal() && state_ != ImuCalibrationState::kIdle && now >= deadline_) {
    fail("timed out waiting for IMU calibration result");
  }
}

ImuCalibrationState ImuCalibrationTransaction::state() const noexcept
{
  return state_;
}

bool ImuCalibrationTransaction::terminal() const noexcept
{
  return state_ == ImuCalibrationState::kSucceeded ||
         state_ == ImuCalibrationState::kFailed;
}

bool ImuCalibrationTransaction::succeeded() const noexcept
{
  return state_ == ImuCalibrationState::kSucceeded;
}

const std::string & ImuCalibrationTransaction::message() const noexcept
{
  return message_;
}

void ImuCalibrationTransaction::fail(std::string message)
{
  state_ = ImuCalibrationState::kFailed;
  message_ = std::move(message);
}

}  // namespace rosdemo_base
