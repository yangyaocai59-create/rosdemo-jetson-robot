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

#include <cstddef>
#include <cstdint>
#include <vector>

#include "rosdemo_base/protocol_v1.hpp"
#include "rosdemo_base/read_only_session.hpp"

namespace protocol = rosdemo_base::protocol_v1;

namespace
{

std::vector<protocol::Frame> parseOneCommand(const std::vector<std::uint8_t> & bytes)
{
  protocol::StreamParser parser;
  return parser.feed(bytes);
}

std::vector<std::uint8_t> payloadWithTimestamp(std::size_t size, std::uint32_t timestamp)
{
  std::vector<std::uint8_t> payload(size, 0U);
  for (std::size_t index = 0; index < sizeof(timestamp); ++index) {
    payload[index] = static_cast<std::uint8_t>((timestamp >> (index * 8U)) & 0xFFU);
  }
  return payload;
}

TEST(ReadOnlySession, SynchronizesOnlyWithMatchingSuccessfulGetStatusAck)
{
  rosdemo_base::ReadOnlySession session;
  const auto request = session.start(0x1234U);
  const auto request_frames = parseOneCommand(request);
  ASSERT_EQ(request_frames.size(), 1U);
  EXPECT_EQ(
    request_frames.front().message_type,
    static_cast<std::uint8_t>(protocol::MessageType::kCmdGetStatus));
  EXPECT_EQ(request_frames.front().sequence, 0x1234U);
  EXPECT_TRUE(request_frames.front().payload.empty());

  session.feed(protocol::encodeFrame(protocol::MessageType::kAck, 0x1233U, {4U, 0U, 1U, 0U}));
  EXPECT_FALSE(session.synchronized());
  session.feed(protocol::encodeFrame(protocol::MessageType::kAck, 0x1234U, {4U, 1U, 1U, 0U}));
  EXPECT_FALSE(session.synchronized());

  const auto valid_ack = protocol::encodeFrame(
    protocol::MessageType::kAck, 0x1234U, {4U, 0U, 1U, 0U});
  session.feed(valid_ack.data(), 3U);
  EXPECT_FALSE(session.synchronized());
  session.feed(valid_ack.data() + 3U, valid_ack.size() - 3U);
  EXPECT_TRUE(session.synchronized());
  EXPECT_EQ(session.counters().ack, 3U);
  EXPECT_EQ(session.counters().rejected_ack, 1U);
}

TEST(ReadOnlySession, OutgoingCommandSurfaceIsExplicitAndSafetyOnly)
{
  rosdemo_base::ReadOnlySession session;
  const std::vector<std::vector<std::uint8_t>> commands{
    session.start(1U), session.makeKeepalive(2U), session.makeSafetyStop(3U),
    session.makeClearFault(4U)};
  const std::vector<std::uint8_t> expected_types{
    static_cast<std::uint8_t>(protocol::MessageType::kCmdGetStatus),
    static_cast<std::uint8_t>(protocol::MessageType::kCmdGetStatus),
    static_cast<std::uint8_t>(protocol::MessageType::kCmdStop),
    static_cast<std::uint8_t>(protocol::MessageType::kCmdClearFault)};

  for (std::size_t index = 0; index < commands.size(); ++index) {
    const auto frames = parseOneCommand(commands[index]);
    ASSERT_EQ(frames.size(), 1U);
    EXPECT_EQ(frames.front().message_type, expected_types[index]);
    EXPECT_NE(
      frames.front().message_type,
      static_cast<std::uint8_t>(protocol::MessageType::kCmdVelocity));
    EXPECT_TRUE(frames.front().payload.empty());
  }
}

TEST(ReadOnlySession, EmitsPostSynchronizationAckWithSequence)
{
  rosdemo_base::ReadOnlySession session;
  static_cast<void>(session.start(1U));
  session.feed(protocol::encodeFrame(protocol::MessageType::kAck, 1U, {4U, 0U, 1U, 0U}));
  ASSERT_TRUE(session.synchronized());

  const auto events = session.feed(
    protocol::encodeFrame(protocol::MessageType::kAck, 2U, {3U, 0U, 1U, 0U}));
  ASSERT_EQ(events.size(), 1U);
  ASSERT_TRUE(std::holds_alternative<rosdemo_base::AckEvent>(events.front()));
  const auto & ack = std::get<rosdemo_base::AckEvent>(events.front());
  EXPECT_EQ(ack.sequence, 2U);
  EXPECT_EQ(ack.ack.request_type, 3U);
  EXPECT_EQ(ack.ack.result, 0U);
}

TEST(ReadOnlySession, AcceptsOnlyTheFourDocumentedTelemetryMessages)
{
  rosdemo_base::ReadOnlySession session;
  static_cast<void>(session.start(1U));
  session.feed(
    protocol::encodeFrame(
      protocol::MessageType::kStatus, 10U, payloadWithTimestamp(52U, 1000U)));
  session.feed(
    protocol::encodeFrame(
      protocol::MessageType::kWheelState, 11U, payloadWithTimestamp(52U, 1010U)));
  session.feed(
    protocol::encodeFrame(
      protocol::MessageType::kBatteryState, 12U, payloadWithTimestamp(28U, 1020U)));
  session.feed(
    protocol::encodeFrame(
      protocol::MessageType::kImuState, 13U, payloadWithTimestamp(46U, 1030U)));

  EXPECT_EQ(session.counters().status, 1U);
  EXPECT_EQ(session.counters().wheel_state, 1U);
  EXPECT_EQ(session.counters().battery_state, 1U);
  EXPECT_EQ(session.counters().imu_state, 1U);
  EXPECT_TRUE(session.latestStatus().has_value());
  EXPECT_TRUE(session.latestWheelState().has_value());
  EXPECT_TRUE(session.latestBatteryState().has_value());
  EXPECT_TRUE(session.latestImuState().has_value());
}

TEST(ReadOnlySession, CountsMalformedKnownAndUnexpectedMessages)
{
  rosdemo_base::ReadOnlySession session;
  static_cast<void>(session.start(1U));
  session.feed(protocol::encodeFrame(protocol::MessageType::kStatus, 2U, {0U}));
  session.feed(protocol::encodeFrame(0x90U, 3U, {}));
  EXPECT_EQ(session.counters().malformed_known_messages, 1U);
  EXPECT_EQ(session.counters().unexpected_messages, 1U);
}

TEST(ReadOnlySession, HandlesTimestampWrapAndDetectsDuplicateAndRegression)
{
  rosdemo_base::ReadOnlySession session;
  static_cast<void>(session.start(1U));
  for (const auto timestamp : {0xFFFFFFF0U, 0x00000010U, 0x00000010U, 0x0000000FU}) {
    session.feed(
      protocol::encodeFrame(
        protocol::MessageType::kWheelState, 2U, payloadWithTimestamp(52U, timestamp)));
  }
  EXPECT_EQ(session.counters().timestamp_duplicates, 1U);
  EXPECT_EQ(session.counters().timestamp_regressions, 1U);
}

TEST(ReadOnlySession, RestartClearsParserTelemetryAndSynchronization)
{
  rosdemo_base::ReadOnlySession session;
  static_cast<void>(session.start(1U));
  session.feed(
    protocol::encodeFrame(
      protocol::MessageType::kAck, 1U, {4U, 0U, 1U, 0U}));
  session.feed(
    protocol::encodeFrame(
      protocol::MessageType::kStatus, 2U, payloadWithTimestamp(52U, 100U)));
  ASSERT_TRUE(session.synchronized());
  ASSERT_TRUE(session.latestStatus().has_value());

  static_cast<void>(session.start(77U));
  EXPECT_FALSE(session.synchronized());
  EXPECT_FALSE(session.latestStatus().has_value());
  EXPECT_EQ(session.counters().status, 0U);
  EXPECT_EQ(session.parserStatistics().valid_frames, 0U);
}

TEST(ReadOnlySession, EmitsEveryTelemetryFrameOnlyAfterMatchingAck)
{
  rosdemo_base::ReadOnlySession session;
  static_cast<void>(session.start(0x4242U));
  const auto before_ack = session.feed(
    protocol::encodeFrame(
      protocol::MessageType::kImuState, 1U, payloadWithTimestamp(46U, 100U)));
  EXPECT_TRUE(before_ack.empty());

  auto bytes = protocol::encodeFrame(
    protocol::MessageType::kAck, 0x4242U, {4U, 0U, 1U, 0U});
  const auto first_imu = protocol::encodeFrame(
    protocol::MessageType::kImuState, 2U, payloadWithTimestamp(46U, 110U));
  const auto second_imu = protocol::encodeFrame(
    protocol::MessageType::kImuState, 3U, payloadWithTimestamp(46U, 120U));
  bytes.insert(bytes.end(), first_imu.begin(), first_imu.end());
  bytes.insert(bytes.end(), second_imu.begin(), second_imu.end());

  const auto events = session.feed(bytes);
  ASSERT_TRUE(session.synchronized());
  ASSERT_EQ(events.size(), 2U);
  ASSERT_TRUE(std::holds_alternative<protocol::ImuState>(events[0]));
  ASSERT_TRUE(std::holds_alternative<protocol::ImuState>(events[1]));
  EXPECT_EQ(std::get<protocol::ImuState>(events[0]).sample_time_ms, 110U);
  EXPECT_EQ(std::get<protocol::ImuState>(events[1]).sample_time_ms, 120U);
}

TEST(ReadOnlySession, AcceptsPreciseRawV2AndExposesCommonImuState)
{
  rosdemo_base::ReadOnlySession session;
  static_cast<void>(session.start(0x1111U));
  session.feed(
    protocol::encodeFrame(
      protocol::MessageType::kAck, 0x1111U, {4U, 0U, 1U, 0U}));
  std::vector<std::uint8_t> payload(52U, 0U);
  payload[0] = 0x2AU;
  payload[4] = 1U;
  payload[14] = 0x92U;
  payload[20] = 0xCAU;
  payload[21] = 0x33U;
  payload[22] = 0x01U;
  payload[24] = 0x8EU;
  payload[25] = 0x03U;
  payload[44] = 0x8FU;
  payload[46] = 0x00U;
  payload[47] = 0x20U;
  payload[48] = 2U;
  payload[49] = 7U;
  payload[50] = 2U;
  const auto events = session.feed(
    protocol::encodeFrame(protocol::MessageType::kImuRawV2, 2U, payload));
  ASSERT_EQ(events.size(), 1U);
  ASSERT_TRUE(std::holds_alternative<protocol::ImuRawV2>(events.front()));
  ASSERT_TRUE(session.latestImuRawV2().has_value());
  ASSERT_TRUE(session.latestImuState().has_value());
  EXPECT_EQ(session.counters().imu_raw_v2, 1U);
  EXPECT_EQ(session.latestImuState()->flags, 7U);
}

}  // namespace
