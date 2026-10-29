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

#ifndef ROSDEMO_BASE__IMU_CALIBRATION_HPP_
#define ROSDEMO_BASE__IMU_CALIBRATION_HPP_

#include <chrono>
#include <cstdint>
#include <optional>
#include <string>
#include <vector>

#include "rosdemo_base/protocol_v1.hpp"

namespace rosdemo_base
{

enum class ImuCalibrationEligibility
{
  kAllowed,
  kNotSynchronized,
  kChassisNotSafe,
  kChassisNotStopped,
  kImuUnavailable,
  kAlreadyActive,
};

ImuCalibrationEligibility evaluateImuCalibrationEligibility(
  bool synchronized,
  const std::optional<protocol_v1::Status> & status,
  const std::optional<protocol_v1::ImuState> & imu) noexcept;

const char * imuCalibrationEligibilityMessage(ImuCalibrationEligibility eligibility) noexcept;

bool imuIsReadyWithCalibratedBias(
  const std::optional<protocol_v1::ImuState> & imu) noexcept;

enum class ImuCalibrationState
{
  kIdle,
  kWaitingForAck,
  kWaitingForActive,
  kWaitingForResult,
  kSucceeded,
  kFailed,
};

class ImuCalibrationTransaction
{
public:
  using Clock = std::chrono::steady_clock;
  using TimePoint = Clock::time_point;

  bool start(
    std::uint16_t sequence,
    TimePoint now,
    std::chrono::milliseconds timeout);
  std::vector<std::uint8_t> commandFrame() const;
  void observeAck(std::uint16_t sequence, const protocol_v1::Ack & ack);
  void observeImu(const protocol_v1::ImuState & imu);
  void poll(TimePoint now);

  ImuCalibrationState state() const noexcept;
  bool terminal() const noexcept;
  bool succeeded() const noexcept;
  const std::string & message() const noexcept;

private:
  void fail(std::string message);

  ImuCalibrationState state_{ImuCalibrationState::kIdle};
  std::uint16_t sequence_{};
  TimePoint deadline_{};
  bool active_seen_{};
  std::string message_;
};

}  // namespace rosdemo_base

#endif  // ROSDEMO_BASE__IMU_CALIBRATION_HPP_
