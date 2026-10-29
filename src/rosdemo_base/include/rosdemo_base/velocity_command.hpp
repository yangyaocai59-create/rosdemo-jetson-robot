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

#ifndef ROSDEMO_BASE__VELOCITY_COMMAND_HPP_
#define ROSDEMO_BASE__VELOCITY_COMMAND_HPP_

#include <chrono>
#include <cstdint>
#include <mutex>
#include <optional>

#include "rosdemo_base/protocol_v1.hpp"

namespace rosdemo_base
{

struct VelocityCommandConfig
{
  std::chrono::milliseconds send_period{50};
  std::chrono::milliseconds timeout{200};
  double max_linear_x_m_s{0.20};
  double max_angular_z_rad_s{1.50};
};

enum class VelocitySubmitResult
{
  kAccepted,
  kNotReady,
  kInvalid,
};

enum class VelocityActionType
{
  kNone,
  kVelocity,
  kStop,
};

struct VelocityAction
{
  VelocityActionType type{VelocityActionType::kNone};
  std::int32_t linear_x_mm_s{};
  std::int32_t angular_z_mrad_s{};
};

bool statusAllowsMotion(const protocol_v1::Status & status) noexcept;
bool statusIsStopped(const protocol_v1::Status & status) noexcept;

class VelocityCommandGate
{
public:
  using Clock = std::chrono::steady_clock;
  using TimePoint = Clock::time_point;

  explicit VelocityCommandGate(VelocityCommandConfig config);

  // Starts a disconnected/unsynchronized session and destroys all prior commands.
  void beginSession();
  // Enables input only after the current USB session is synchronized and safe.
  void markSessionReady();
  // Disables input and requests one STOP if a transport is still available.
  void inhibit();
  // Disables input without emitting STOP. Used only after telemetry proves that
  // a software-faulted chassis is already fully stopped, so the fault remains
  // latched for an explicit CMD_CLEAR_FAULT transaction.
  void inhibitPreservingFault();

  VelocitySubmitResult submit(
    double linear_x_m_s,
    double angular_z_rad_s,
    TimePoint reception_time);
  VelocityAction poll(TimePoint now);

  bool ready() const;

private:
  struct Command
  {
    std::int32_t linear_x_mm_s{};
    std::int32_t angular_z_mrad_s{};
    TimePoint reception_time{};
  };

  VelocityCommandConfig config_;
  mutable std::mutex mutex_;
  bool ready_{};
  bool stop_pending_{};
  bool zero_latched_{};
  std::optional<Command> command_;
  TimePoint next_send_{};
};

}  // namespace rosdemo_base

#endif  // ROSDEMO_BASE__VELOCITY_COMMAND_HPP_
