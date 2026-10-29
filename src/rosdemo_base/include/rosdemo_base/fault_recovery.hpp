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

#ifndef ROSDEMO_BASE__FAULT_RECOVERY_HPP_
#define ROSDEMO_BASE__FAULT_RECOVERY_HPP_

#include <chrono>
#include <cstdint>
#include <string>
#include <vector>

#include "rosdemo_base/protocol_v1.hpp"

namespace rosdemo_base
{

enum class FaultClearEligibility
{
  kAllowed,
  kNotSynchronized,
  kNotFaulted,
  kNotStopped,
  kEstopActive,
  kDiagnosticsActive,
  kControllerActive,
  kTransportNotReady,
};

FaultClearEligibility evaluateFaultClearEligibility(
  bool synchronized,
  const protocol_v1::Status & status) noexcept;

const char * faultClearEligibilityMessage(FaultClearEligibility eligibility) noexcept;

enum class FaultClearState
{
  kIdle,
  kWaitingForAck,
  kWaitingForSafeStatus,
  kSucceeded,
  kFailed,
};

class FaultClearTransaction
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
  void observeStatus(const protocol_v1::Status & status);
  void poll(TimePoint now);

  FaultClearState state() const noexcept;
  bool terminal() const noexcept;
  bool succeeded() const noexcept;
  const std::string & message() const noexcept;

private:
  void fail(std::string message);

  FaultClearState state_{FaultClearState::kIdle};
  std::uint16_t sequence_{};
  TimePoint deadline_{};
  std::string message_;
};

}  // namespace rosdemo_base

#endif  // ROSDEMO_BASE__FAULT_RECOVERY_HPP_
