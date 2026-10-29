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

#include <chrono>
#include <limits>

#include "rosdemo_base/velocity_command.hpp"

namespace
{

using namespace std::chrono_literals;
using rosdemo_base::VelocityActionType;
using rosdemo_base::VelocityCommandConfig;
using rosdemo_base::VelocityCommandGate;
using rosdemo_base::VelocitySubmitResult;

const auto kEpoch = VelocityCommandGate::TimePoint{} + 10s;

TEST(VelocityCommandStatus, RequiresHealthyRuntimeUsbAndWatchdog)
{
  rosdemo_base::protocol_v1::Status status;
  status.runtime_state = 1U;
  status.flags = 0x0150U;
  EXPECT_TRUE(rosdemo_base::statusAllowsMotion(status));
  EXPECT_TRUE(rosdemo_base::statusIsStopped(status));

  status.runtime_state = 2U;
  status.requested_linear_x_mm_s = 10;
  EXPECT_TRUE(rosdemo_base::statusAllowsMotion(status));
  EXPECT_FALSE(rosdemo_base::statusIsStopped(status));

  status.runtime_state = 3U;
  EXPECT_FALSE(rosdemo_base::statusAllowsMotion(status));
  status.runtime_state = 1U;
  status.runtime_fault = 1U;
  EXPECT_FALSE(rosdemo_base::statusAllowsMotion(status));
  status.runtime_fault = 0U;
  status.controller_fault = 1U;
  EXPECT_FALSE(rosdemo_base::statusAllowsMotion(status));
  status.controller_fault = 0U;
  status.flags = 0x0152U;
  EXPECT_FALSE(rosdemo_base::statusAllowsMotion(status));
  status.flags = 0x0050U;
  EXPECT_FALSE(rosdemo_base::statusAllowsMotion(status));
}

TEST(VelocityCommandGate, RejectsUnsafeConfiguration)
{
  auto config = VelocityCommandConfig{};
  config.send_period = 0ms;
  EXPECT_THROW(static_cast<void>(VelocityCommandGate(config)), std::invalid_argument);

  config = VelocityCommandConfig{};
  config.timeout = 50ms;
  EXPECT_THROW(static_cast<void>(VelocityCommandGate(config)), std::invalid_argument);

  config = VelocityCommandConfig{};
  config.timeout = 250ms;
  EXPECT_THROW(static_cast<void>(VelocityCommandGate(config)), std::invalid_argument);

  config = VelocityCommandConfig{};
  config.max_linear_x_m_s = 0.201;
  EXPECT_THROW(static_cast<void>(VelocityCommandGate(config)), std::invalid_argument);

  config = VelocityCommandConfig{};
  config.max_angular_z_rad_s = 1.501;
  EXPECT_THROW(static_cast<void>(VelocityCommandGate(config)), std::invalid_argument);
}

TEST(VelocityCommandGate, RequiresReadySessionAndFreshPostReadyCommand)
{
  VelocityCommandGate gate(VelocityCommandConfig{});
  gate.beginSession();
  EXPECT_EQ(gate.submit(0.1, 0.2, kEpoch), VelocitySubmitResult::kNotReady);
  EXPECT_EQ(gate.poll(kEpoch).type, VelocityActionType::kNone);

  gate.markSessionReady();
  EXPECT_EQ(gate.poll(kEpoch).type, VelocityActionType::kNone);
  EXPECT_EQ(gate.submit(0.1, 0.2, kEpoch), VelocitySubmitResult::kAccepted);
  const auto action = gate.poll(kEpoch);
  EXPECT_EQ(action.type, VelocityActionType::kVelocity);
  EXPECT_EQ(action.linear_x_mm_s, 100);
  EXPECT_EQ(action.angular_z_mrad_s, 200);
}

TEST(VelocityCommandGate, ClampsAndRoundsToProtocolUnits)
{
  auto config = VelocityCommandConfig{};
  config.max_linear_x_m_s = 0.12;
  config.max_angular_z_rad_s = 0.80;
  VelocityCommandGate gate(config);
  gate.markSessionReady();

  EXPECT_EQ(gate.submit(-0.50, 2.0, kEpoch), VelocitySubmitResult::kAccepted);
  const auto action = gate.poll(kEpoch);
  EXPECT_EQ(action.type, VelocityActionType::kVelocity);
  EXPECT_EQ(action.linear_x_mm_s, -120);
  EXPECT_EQ(action.angular_z_mrad_s, 800);
}

TEST(VelocityCommandGate, SendsAtTwentyHertzUsingLatestCommand)
{
  VelocityCommandGate gate(VelocityCommandConfig{});
  gate.markSessionReady();
  ASSERT_EQ(gate.submit(0.10, 0.0, kEpoch), VelocitySubmitResult::kAccepted);
  EXPECT_EQ(gate.poll(kEpoch).type, VelocityActionType::kVelocity);
  EXPECT_EQ(gate.poll(kEpoch + 49ms).type, VelocityActionType::kNone);

  ASSERT_EQ(gate.submit(0.15, -0.3, kEpoch + 25ms), VelocitySubmitResult::kAccepted);
  const auto next = gate.poll(kEpoch + 50ms);
  EXPECT_EQ(next.type, VelocityActionType::kVelocity);
  EXPECT_EQ(next.linear_x_mm_s, 150);
  EXPECT_EQ(next.angular_z_mrad_s, -300);
  EXPECT_EQ(gate.poll(kEpoch + 99ms).type, VelocityActionType::kNone);
  EXPECT_EQ(gate.poll(kEpoch + 100ms).type, VelocityActionType::kVelocity);
}

TEST(VelocityCommandGate, LatePollDoesNotAccumulateSchedulerDrift)
{
  VelocityCommandGate gate(VelocityCommandConfig{});
  gate.markSessionReady();
  ASSERT_EQ(gate.submit(0.10, 0.0, kEpoch), VelocitySubmitResult::kAccepted);
  EXPECT_EQ(gate.poll(kEpoch).type, VelocityActionType::kVelocity);
  EXPECT_EQ(gate.poll(kEpoch + 60ms).type, VelocityActionType::kVelocity);
  EXPECT_EQ(gate.poll(kEpoch + 99ms).type, VelocityActionType::kNone);
  EXPECT_EQ(gate.poll(kEpoch + 100ms).type, VelocityActionType::kVelocity);
}

TEST(VelocityCommandGate, StopsOnceAtHostTimeout)
{
  VelocityCommandGate gate(VelocityCommandConfig{});
  gate.markSessionReady();
  ASSERT_EQ(gate.submit(0.10, 0.0, kEpoch), VelocitySubmitResult::kAccepted);
  EXPECT_EQ(gate.poll(kEpoch).type, VelocityActionType::kVelocity);
  EXPECT_EQ(gate.poll(kEpoch + 199ms).type, VelocityActionType::kVelocity);
  EXPECT_EQ(gate.poll(kEpoch + 200ms).type, VelocityActionType::kStop);
  EXPECT_EQ(gate.poll(kEpoch + 500ms).type, VelocityActionType::kNone);
}

TEST(VelocityCommandGate, ZeroCommandStopsWithoutRepeatedStopFrames)
{
  VelocityCommandGate gate(VelocityCommandConfig{});
  gate.markSessionReady();
  ASSERT_EQ(gate.submit(0.10, 0.0, kEpoch), VelocitySubmitResult::kAccepted);
  ASSERT_EQ(gate.poll(kEpoch).type, VelocityActionType::kVelocity);

  EXPECT_EQ(gate.submit(0.0, 0.0, kEpoch + 10ms), VelocitySubmitResult::kAccepted);
  EXPECT_EQ(gate.poll(kEpoch + 10ms).type, VelocityActionType::kStop);
  EXPECT_EQ(gate.poll(kEpoch + 20ms).type, VelocityActionType::kNone);
  EXPECT_EQ(gate.submit(0.0, 0.0, kEpoch + 30ms), VelocitySubmitResult::kAccepted);
  EXPECT_EQ(gate.poll(kEpoch + 30ms).type, VelocityActionType::kNone);
}

TEST(VelocityCommandGate, InvalidNumericInputStopsActiveCommand)
{
  VelocityCommandGate gate(VelocityCommandConfig{});
  gate.markSessionReady();
  ASSERT_EQ(gate.submit(0.10, 0.0, kEpoch), VelocitySubmitResult::kAccepted);
  ASSERT_EQ(gate.poll(kEpoch).type, VelocityActionType::kVelocity);

  EXPECT_EQ(
    gate.submit(std::numeric_limits<double>::quiet_NaN(), 0.0, kEpoch + 1ms),
    VelocitySubmitResult::kInvalid);
  EXPECT_EQ(gate.poll(kEpoch + 1ms).type, VelocityActionType::kStop);
  EXPECT_EQ(gate.poll(kEpoch + 2ms).type, VelocityActionType::kNone);
  EXPECT_FALSE(gate.ready());
  EXPECT_EQ(
    gate.submit(0.05, 0.0, kEpoch + 3ms),
    VelocitySubmitResult::kNotReady);
}

TEST(VelocityCommandGate, PendingStopCannotBeCancelledByNewVelocity)
{
  VelocityCommandGate gate(VelocityCommandConfig{});
  gate.markSessionReady();
  ASSERT_EQ(gate.submit(0.0, 0.0, kEpoch), VelocitySubmitResult::kAccepted);
  ASSERT_EQ(gate.submit(0.10, 0.0, kEpoch + 1ms), VelocitySubmitResult::kAccepted);
  EXPECT_EQ(gate.poll(kEpoch + 1ms).type, VelocityActionType::kStop);
  EXPECT_EQ(gate.poll(kEpoch + 2ms).type, VelocityActionType::kVelocity);
}

TEST(VelocityCommandGate, ReconnectCannotReplayOrAcceptDisconnectedCommand)
{
  VelocityCommandGate gate(VelocityCommandConfig{});
  gate.markSessionReady();
  ASSERT_EQ(gate.submit(0.10, 0.0, kEpoch), VelocitySubmitResult::kAccepted);
  ASSERT_EQ(gate.poll(kEpoch).type, VelocityActionType::kVelocity);

  gate.beginSession();
  EXPECT_EQ(
    gate.submit(0.20, 1.0, kEpoch + 10ms),
    VelocitySubmitResult::kNotReady);
  gate.markSessionReady();
  EXPECT_EQ(gate.poll(kEpoch + 20ms).type, VelocityActionType::kNone);

  EXPECT_EQ(
    gate.submit(-0.05, 0.0, kEpoch + 30ms),
    VelocitySubmitResult::kAccepted);
  const auto fresh = gate.poll(kEpoch + 30ms);
  EXPECT_EQ(fresh.type, VelocityActionType::kVelocity);
  EXPECT_EQ(fresh.linear_x_mm_s, -50);
}

TEST(VelocityCommandGate, InhibitRequestsStopAndRequiresNewSessionReady)
{
  VelocityCommandGate gate(VelocityCommandConfig{});
  gate.markSessionReady();
  ASSERT_EQ(gate.submit(0.10, 0.0, kEpoch), VelocitySubmitResult::kAccepted);
  gate.inhibit();
  EXPECT_FALSE(gate.ready());
  EXPECT_EQ(gate.poll(kEpoch).type, VelocityActionType::kStop);
  EXPECT_EQ(gate.submit(0.1, 0.0, kEpoch), VelocitySubmitResult::kNotReady);
}

TEST(VelocityCommandGate, FaultPreservingInhibitDropsCommandWithoutStop)
{
  VelocityCommandGate gate(VelocityCommandConfig{});
  gate.markSessionReady();
  ASSERT_EQ(gate.submit(0.10, 0.0, kEpoch), VelocitySubmitResult::kAccepted);

  gate.inhibitPreservingFault();

  EXPECT_FALSE(gate.ready());
  EXPECT_EQ(gate.poll(kEpoch).type, VelocityActionType::kNone);
  EXPECT_EQ(gate.submit(0.1, 0.0, kEpoch), VelocitySubmitResult::kNotReady);
}

}  // namespace
