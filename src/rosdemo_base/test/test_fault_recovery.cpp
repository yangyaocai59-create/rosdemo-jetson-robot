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

#include "rosdemo_base/fault_recovery.hpp"

namespace
{

using namespace std::chrono_literals;
using rosdemo_base::FaultClearEligibility;
using rosdemo_base::FaultClearState;
using rosdemo_base::FaultClearTransaction;
namespace protocol = rosdemo_base::protocol_v1;

protocol::Status clearableStatus()
{
  protocol::Status status;
  status.runtime_state = 3U;
  status.runtime_fault = 5U;
  status.last_stop_reason = 6U;
  status.flags = 0x01D0U;
  return status;
}

protocol::Status safeIdleStatus()
{
  protocol::Status status;
  status.runtime_state = 1U;
  status.flags = 0x0150U;
  return status;
}

TEST(FaultClearEligibility, RequiresSynchronizedStoppedSoftwareFault)
{
  auto status = clearableStatus();
  EXPECT_EQ(
    rosdemo_base::evaluateFaultClearEligibility(true, status),
    FaultClearEligibility::kAllowed);
  EXPECT_EQ(
    rosdemo_base::evaluateFaultClearEligibility(false, status),
    FaultClearEligibility::kNotSynchronized);

  status.runtime_state = 1U;
  status.runtime_fault = 0U;
  EXPECT_EQ(
    rosdemo_base::evaluateFaultClearEligibility(true, status),
    FaultClearEligibility::kNotFaulted);

  status = clearableStatus();
  status.requested_angular_z_mrad_s = 1;
  EXPECT_EQ(
    rosdemo_base::evaluateFaultClearEligibility(true, status),
    FaultClearEligibility::kNotStopped);

  status = clearableStatus();
  status.wheel_speed_mm_s[2] = 1;
  EXPECT_EQ(
    rosdemo_base::evaluateFaultClearEligibility(true, status),
    FaultClearEligibility::kNotStopped);
}

TEST(FaultClearEligibility, RejectsEstopDiagnosticsControllerAndUnhealthyTransport)
{
  auto status = clearableStatus();
  status.flags |= 0x0004U;
  EXPECT_EQ(
    rosdemo_base::evaluateFaultClearEligibility(true, status),
    FaultClearEligibility::kEstopActive);

  status = clearableStatus();
  status.flags |= 0x0002U;
  EXPECT_EQ(
    rosdemo_base::evaluateFaultClearEligibility(true, status),
    FaultClearEligibility::kDiagnosticsActive);

  status = clearableStatus();
  status.flags |= 0x0020U;
  EXPECT_EQ(
    rosdemo_base::evaluateFaultClearEligibility(true, status),
    FaultClearEligibility::kControllerActive);

  status = clearableStatus();
  status.flags &= static_cast<std::uint16_t>(~0x0100U);
  EXPECT_EQ(
    rosdemo_base::evaluateFaultClearEligibility(true, status),
    FaultClearEligibility::kTransportNotReady);
}

TEST(FaultClearTransaction, MatchesAckThenRequiresSafeIdleStatus)
{
  const auto epoch = FaultClearTransaction::TimePoint{} + 1s;
  FaultClearTransaction transaction;
  ASSERT_TRUE(transaction.start(0x1234U, epoch, 500ms));

  protocol::StreamParser parser;
  const auto frames = parser.feed(transaction.commandFrame());
  ASSERT_EQ(frames.size(), 1U);
  EXPECT_EQ(
    frames.front().message_type,
    static_cast<std::uint8_t>(protocol::MessageType::kCmdClearFault));
  EXPECT_EQ(frames.front().sequence, 0x1234U);

  transaction.observeAck(0x1233U, {3U, 0U, 1U, 0U});
  EXPECT_EQ(transaction.state(), FaultClearState::kWaitingForAck);
  transaction.observeAck(0x1234U, {3U, 0U, 1U, 0U});
  EXPECT_EQ(transaction.state(), FaultClearState::kWaitingForSafeStatus);

  transaction.observeStatus(clearableStatus());
  EXPECT_EQ(transaction.state(), FaultClearState::kWaitingForSafeStatus);
  auto moving_idle = safeIdleStatus();
  moving_idle.wheel_speed_mm_s[0] = 1;
  transaction.observeStatus(moving_idle);
  EXPECT_EQ(transaction.state(), FaultClearState::kWaitingForSafeStatus);
  transaction.observeStatus(safeIdleStatus());
  EXPECT_TRUE(transaction.succeeded());
}

TEST(FaultClearTransaction, RejectsBadAckAndTimesOut)
{
  const auto epoch = FaultClearTransaction::TimePoint{} + 1s;
  FaultClearTransaction rejected;
  ASSERT_TRUE(rejected.start(7U, epoch, 100ms));
  rejected.observeAck(7U, {3U, 3U, 3U, 5U});
  EXPECT_EQ(rejected.state(), FaultClearState::kFailed);
  EXPECT_FALSE(rejected.succeeded());

  FaultClearTransaction timeout;
  ASSERT_TRUE(timeout.start(8U, epoch, 100ms));
  timeout.poll(epoch + 99ms);
  EXPECT_EQ(timeout.state(), FaultClearState::kWaitingForAck);
  timeout.poll(epoch + 100ms);
  EXPECT_EQ(timeout.state(), FaultClearState::kFailed);
}

}  // namespace
