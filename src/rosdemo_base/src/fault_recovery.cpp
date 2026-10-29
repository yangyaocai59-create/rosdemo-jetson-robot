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

#include "rosdemo_base/fault_recovery.hpp"

#include <algorithm>
#include <utility>

#include "rosdemo_base/velocity_command.hpp"

namespace rosdemo_base
{

FaultClearEligibility evaluateFaultClearEligibility(
  bool synchronized,
  const protocol_v1::Status & status) noexcept
{
  constexpr std::uint16_t command_valid = 0x0001U;
  constexpr std::uint16_t diagnostics_active = 0x0002U;
  constexpr std::uint16_t estop_flags = 0x000CU;
  constexpr std::uint16_t usb_and_dtr_ready = 0x0050U;
  constexpr std::uint16_t controller_active = 0x0020U;
  constexpr std::uint16_t watchdog_healthy = 0x0100U;

  if (!synchronized) {
    return FaultClearEligibility::kNotSynchronized;
  }
  if (status.runtime_state == 4U || (status.flags & estop_flags) != 0U) {
    return FaultClearEligibility::kEstopActive;
  }
  if (status.runtime_state != 3U || status.runtime_fault == 0U) {
    return FaultClearEligibility::kNotFaulted;
  }
  if ((status.flags & diagnostics_active) != 0U) {
    return FaultClearEligibility::kDiagnosticsActive;
  }
  if ((status.flags & controller_active) != 0U) {
    return FaultClearEligibility::kControllerActive;
  }
  const bool wheel_speeds_zero = std::all_of(
    status.wheel_speed_mm_s.begin(), status.wheel_speed_mm_s.end(),
    [](std::int16_t speed) {return speed == 0;});
  if ((status.flags & command_valid) != 0U ||
    status.requested_linear_x_mm_s != 0 || status.requested_angular_z_mrad_s != 0 ||
    !wheel_speeds_zero)
  {
    return FaultClearEligibility::kNotStopped;
  }
  if ((status.flags & usb_and_dtr_ready) != usb_and_dtr_ready ||
    (status.flags & watchdog_healthy) == 0U)
  {
    return FaultClearEligibility::kTransportNotReady;
  }
  return FaultClearEligibility::kAllowed;
}

const char * faultClearEligibilityMessage(FaultClearEligibility eligibility) noexcept
{
  switch (eligibility) {
    case FaultClearEligibility::kAllowed:
      return "fault clear is allowed";
    case FaultClearEligibility::kNotSynchronized:
      return "USB CDC session is not synchronized";
    case FaultClearEligibility::kNotFaulted:
      return "chassis is not in a clearable software FAULT state";
    case FaultClearEligibility::kNotStopped:
      return "chassis is not fully stopped";
    case FaultClearEligibility::kEstopActive:
      return "E-stop is active or latched; reset is required";
    case FaultClearEligibility::kDiagnosticsActive:
      return "firmware diagnostics currently own the motor path";
    case FaultClearEligibility::kControllerActive:
      return "motor controller is still active";
    case FaultClearEligibility::kTransportNotReady:
      return "USB/DTR or watchdog health is not ready";
  }
  return "unknown fault-clear eligibility";
}

bool FaultClearTransaction::start(
  std::uint16_t sequence,
  TimePoint now,
  std::chrono::milliseconds timeout)
{
  if (!terminal() && state_ != FaultClearState::kIdle) {
    return false;
  }
  if (timeout.count() <= 0) {
    fail("fault-clear timeout must be positive");
    return false;
  }
  sequence_ = sequence;
  deadline_ = now + timeout;
  state_ = FaultClearState::kWaitingForAck;
  message_ = "waiting for CMD_CLEAR_FAULT ACK";
  return true;
}

std::vector<std::uint8_t> FaultClearTransaction::commandFrame() const
{
  if (state_ != FaultClearState::kWaitingForAck) {
    return {};
  }
  return protocol_v1::encodeFrame(protocol_v1::MessageType::kCmdClearFault, sequence_);
}

void FaultClearTransaction::observeAck(
  std::uint16_t sequence,
  const protocol_v1::Ack & ack)
{
  if (state_ != FaultClearState::kWaitingForAck || sequence != sequence_ ||
    ack.request_type != static_cast<std::uint8_t>(protocol_v1::MessageType::kCmdClearFault))
  {
    return;
  }
  if (ack.result != 0U) {
    fail("STM32 rejected CMD_CLEAR_FAULT with result=" + std::to_string(ack.result));
    return;
  }
  if (ack.runtime_state != 1U || ack.runtime_fault != 0U) {
    fail("CMD_CLEAR_FAULT ACK did not report fault-free IDLE");
    return;
  }
  state_ = FaultClearState::kWaitingForSafeStatus;
  message_ = "waiting for fault-free IDLE STATUS";
}

void FaultClearTransaction::observeStatus(const protocol_v1::Status & status)
{
  if (state_ != FaultClearState::kWaitingForSafeStatus) {
    return;
  }
  const bool wheel_speeds_zero = std::all_of(
    status.wheel_speed_mm_s.begin(), status.wheel_speed_mm_s.end(),
    [](std::int16_t speed) {return speed == 0;});
  if (statusAllowsMotion(status) && statusIsStopped(status) && wheel_speeds_zero) {
    state_ = FaultClearState::kSucceeded;
    message_ = "fault cleared; USB session will be rebuilt and a fresh cmd_vel is required";
  }
}

void FaultClearTransaction::poll(TimePoint now)
{
  if (!terminal() && state_ != FaultClearState::kIdle && now >= deadline_) {
    fail("timed out waiting for fault-clear confirmation");
  }
}

FaultClearState FaultClearTransaction::state() const noexcept
{
  return state_;
}

bool FaultClearTransaction::terminal() const noexcept
{
  return state_ == FaultClearState::kSucceeded || state_ == FaultClearState::kFailed;
}

bool FaultClearTransaction::succeeded() const noexcept
{
  return state_ == FaultClearState::kSucceeded;
}

const std::string & FaultClearTransaction::message() const noexcept
{
  return message_;
}

void FaultClearTransaction::fail(std::string message)
{
  state_ = FaultClearState::kFailed;
  message_ = std::move(message);
}

}  // namespace rosdemo_base
