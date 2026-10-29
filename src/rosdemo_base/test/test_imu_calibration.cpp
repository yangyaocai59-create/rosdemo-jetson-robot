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
#include <optional>

#include "rosdemo_base/imu_calibration.hpp"

namespace
{

using namespace std::chrono_literals;
using rosdemo_base::ImuCalibrationEligibility;
using rosdemo_base::ImuCalibrationState;
using rosdemo_base::ImuCalibrationTransaction;
namespace protocol = rosdemo_base::protocol_v1;

const auto kEpoch = ImuCalibrationTransaction::TimePoint{} + 10s;

protocol::Status safeStoppedStatus()
{
  protocol::Status status;
  status.runtime_state = 1U;
  status.flags = 0x0150U;
  return status;
}

protocol::ImuState readyImu(std::uint8_t flags = 0x07U)
{
  protocol::ImuState imu;
  imu.state = 2U;
  imu.flags = flags;
  return imu;
}

TEST(ImuCalibrationEligibilityTest, RequiresSynchronizedSafeStoppedReadyHardware)
{
  auto status = safeStoppedStatus();
  auto imu = readyImu();
  EXPECT_EQ(
    rosdemo_base::evaluateImuCalibrationEligibility(true, status, imu),
    ImuCalibrationEligibility::kAllowed);
  EXPECT_EQ(
    rosdemo_base::evaluateImuCalibrationEligibility(false, status, imu),
    ImuCalibrationEligibility::kNotSynchronized);
  EXPECT_EQ(
    rosdemo_base::evaluateImuCalibrationEligibility(true, std::nullopt, imu),
    ImuCalibrationEligibility::kNotSynchronized);

  status.runtime_fault = 1U;
  EXPECT_EQ(
    rosdemo_base::evaluateImuCalibrationEligibility(true, status, imu),
    ImuCalibrationEligibility::kChassisNotSafe);
  status = safeStoppedStatus();
  status.wheel_speed_mm_s[2] = 1;
  EXPECT_EQ(
    rosdemo_base::evaluateImuCalibrationEligibility(true, status, imu),
    ImuCalibrationEligibility::kChassisNotStopped);

  imu.state = 3U;
  EXPECT_EQ(
    rosdemo_base::evaluateImuCalibrationEligibility(true, safeStoppedStatus(), imu),
    ImuCalibrationEligibility::kImuUnavailable);
  imu = readyImu(0x0FU);
  EXPECT_EQ(
    rosdemo_base::evaluateImuCalibrationEligibility(true, safeStoppedStatus(), imu),
    ImuCalibrationEligibility::kAlreadyActive);
}

TEST(ImuCalibrationEligibilityTest, IdentifiesOnlyReadyCalibratedInactiveImu)
{
  EXPECT_FALSE(rosdemo_base::imuIsReadyWithCalibratedBias(std::nullopt));
  EXPECT_FALSE(rosdemo_base::imuIsReadyWithCalibratedBias(readyImu(0x05U)));
  EXPECT_TRUE(rosdemo_base::imuIsReadyWithCalibratedBias(readyImu(0x07U)));
  EXPECT_FALSE(rosdemo_base::imuIsReadyWithCalibratedBias(readyImu(0x0FU)));
  auto disconnected = readyImu(0x07U);
  disconnected.state = 3U;
  EXPECT_FALSE(rosdemo_base::imuIsReadyWithCalibratedBias(disconnected));
}

TEST(ImuCalibrationTransactionTest, EncodesCommandAndRequiresMatchingAck)
{
  ImuCalibrationTransaction transaction;
  ASSERT_TRUE(transaction.start(0x1234U, kEpoch, 8s));
  EXPECT_EQ(
    transaction.commandFrame(),
    (std::vector<std::uint8_t>{
      0xA5U, 0x5AU, 0x01U, 0x05U, 0x34U, 0x12U, 0x00U, 0x00U, 0xFCU, 0xA3U}));

  transaction.observeAck(0x1235U, protocol::Ack{0x05U, 0U, 1U, 0U});
  EXPECT_EQ(transaction.state(), ImuCalibrationState::kWaitingForAck);
  transaction.observeAck(0x1234U, protocol::Ack{0x04U, 0U, 1U, 0U});
  EXPECT_EQ(transaction.state(), ImuCalibrationState::kWaitingForAck);
  transaction.observeAck(0x1234U, protocol::Ack{0x05U, 0U, 1U, 0U});
  EXPECT_EQ(transaction.state(), ImuCalibrationState::kWaitingForActive);
}

TEST(ImuCalibrationTransactionTest, RequiresActiveTransitionBeforeSuccessfulResult)
{
  ImuCalibrationTransaction transaction;
  ASSERT_TRUE(transaction.start(10U, kEpoch, 8s));
  transaction.observeAck(10U, protocol::Ack{0x05U, 0U, 1U, 0U});
  transaction.observeImu(readyImu(0x37U));
  EXPECT_EQ(transaction.state(), ImuCalibrationState::kWaitingForActive);
  transaction.observeImu(readyImu(0x0FU));
  EXPECT_EQ(transaction.state(), ImuCalibrationState::kWaitingForResult);
  transaction.observeImu(readyImu(0x37U));
  EXPECT_TRUE(transaction.terminal());
  EXPECT_TRUE(transaction.succeeded());
}

TEST(ImuCalibrationTransactionTest, ReportsFirmwareRejectionAndFailureReasons)
{
  ImuCalibrationTransaction rejected;
  ASSERT_TRUE(rejected.start(1U, kEpoch, 8s));
  rejected.observeAck(1U, protocol::Ack{0x05U, 3U, 1U, 0U});
  EXPECT_EQ(rejected.state(), ImuCalibrationState::kFailed);
  EXPECT_NE(rejected.message().find("result=3"), std::string::npos);

  ImuCalibrationTransaction moved;
  ASSERT_TRUE(moved.start(2U, kEpoch, 8s));
  moved.observeAck(2U, protocol::Ack{0x05U, 0U, 1U, 0U});
  moved.observeImu(readyImu(0x0FU));
  moved.observeImu(readyImu(0x57U));
  EXPECT_FALSE(moved.succeeded());
  EXPECT_NE(moved.message().find("motion"), std::string::npos);

  ImuCalibrationTransaction range;
  ASSERT_TRUE(range.start(3U, kEpoch, 8s));
  range.observeAck(3U, protocol::Ack{0x05U, 0U, 1U, 0U});
  range.observeImu(readyImu(0x0FU));
  range.observeImu(readyImu(0x97U));
  EXPECT_FALSE(range.succeeded());
  EXPECT_NE(range.message().find("range"), std::string::npos);
}

TEST(ImuCalibrationTransactionTest, TimesOutAndCannotBeStartedTwice)
{
  ImuCalibrationTransaction transaction;
  EXPECT_FALSE(transaction.start(1U, kEpoch, 0ms));
  ASSERT_TRUE(transaction.start(2U, kEpoch, 8s));
  EXPECT_FALSE(transaction.start(3U, kEpoch, 8s));
  transaction.poll(kEpoch + 7999ms);
  EXPECT_FALSE(transaction.terminal());
  transaction.poll(kEpoch + 8s);
  EXPECT_TRUE(transaction.terminal());
  EXPECT_FALSE(transaction.succeeded());
}

}  // namespace
