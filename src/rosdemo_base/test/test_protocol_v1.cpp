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

#include <array>
#include <cstdint>
#include <limits>
#include <stdexcept>
#include <type_traits>
#include <vector>

#include "rosdemo_base/protocol_v1.hpp"

namespace protocol = rosdemo_base::protocol_v1;

namespace
{

template<typename Unsigned>
void appendUnsigned(std::vector<std::uint8_t> & data, Unsigned value)
{
  static_assert(std::is_unsigned_v<Unsigned>);
  for (std::size_t index = 0; index < sizeof(Unsigned); ++index) {
    data.push_back(static_cast<std::uint8_t>((value >> (index * 8U)) & 0xFFU));
  }
}

template<typename Signed>
void appendSigned(std::vector<std::uint8_t> & data, Signed value)
{
  static_assert(std::is_signed_v<Signed>);
  appendUnsigned(data, static_cast<std::make_unsigned_t<Signed>>(value));
}

protocol::Frame makeFrame(protocol::MessageType type, std::vector<std::uint8_t> payload)
{
  return {static_cast<std::uint8_t>(type), 7U, std::move(payload)};
}

TEST(ProtocolV1Crc, MatchesCcittFalseCheckValue)
{
  const std::vector<std::uint8_t> input{'1', '2', '3', '4', '5', '6', '7', '8', '9'};
  EXPECT_EQ(protocol::crc16CcittFalse(input), 0x29B1U);
}

TEST(ProtocolV1Encoding, MatchesPythonReferenceFrames)
{
  EXPECT_EQ(
    protocol::encodeFrame(protocol::MessageType::kCmdGetStatus, 0x1234U),
    (std::vector<std::uint8_t>{
      0xA5, 0x5A, 0x01, 0x04, 0x34, 0x12, 0x00, 0x00, 0xAD, 0x09}));

  const std::vector<std::uint8_t> velocity_payload{
    0x28, 0x00, 0x00, 0x00, 0x06, 0xFF, 0xFF, 0xFF};
  EXPECT_EQ(
    protocol::encodeFrame(protocol::MessageType::kCmdVelocity, 0x1234U, velocity_payload),
    (std::vector<std::uint8_t>{
      0xA5, 0x5A, 0x01, 0x01, 0x34, 0x12, 0x08, 0x00,
      0x28, 0x00, 0x00, 0x00, 0x06, 0xFF, 0xFF, 0xFF, 0xCE, 0xEC}));
}

TEST(ProtocolV1Encoding, EncodesImuCalibrationCommandWithoutPayload)
{
  EXPECT_EQ(
    protocol::encodeFrame(protocol::MessageType::kCmdCalibrateImu, 0x1234U),
    (std::vector<std::uint8_t>{
      0xA5U, 0x5AU, 0x01U, 0x05U, 0x34U, 0x12U, 0x00U, 0x00U, 0xFCU, 0xA3U}));
}

TEST(ProtocolV1Encoding, EnforcesMaximumPayload)
{
  EXPECT_EQ(
    protocol::encodeFrame(0x81U, 1U, std::vector<std::uint8_t>(52U)).size(),
    protocol::kMaxFrameSize);
  EXPECT_THROW(
    static_cast<void>(protocol::encodeFrame(0x81U, 1U, std::vector<std::uint8_t>(53U))),
    std::invalid_argument);
}

TEST(ProtocolV1Encoding, EncodesAndBoundsVelocityCommand)
{
  EXPECT_EQ(
    protocol::encodeVelocityCommand(0x1234U, 40, -250),
    (std::vector<std::uint8_t>{
      0xA5, 0x5A, 0x01, 0x01, 0x34, 0x12, 0x08, 0x00,
      0x28, 0x00, 0x00, 0x00, 0x06, 0xFF, 0xFF, 0xFF, 0xCE, 0xEC}));
  EXPECT_NO_THROW(protocol::encodeVelocityCommand(1U, -200, 1500));
  EXPECT_THROW(
    static_cast<void>(protocol::encodeVelocityCommand(1U, 201, 0)),
    std::invalid_argument);
  EXPECT_THROW(
    static_cast<void>(protocol::encodeVelocityCommand(1U, 0, -1501)),
    std::invalid_argument);
  EXPECT_THROW(
    static_cast<void>(protocol::encodeVelocityCommand(
      1U, std::numeric_limits<std::int32_t>::min(), 0)),
    std::invalid_argument);
}

TEST(ProtocolV1Parser, AcceptsEveryPossibleTwoPartSplit)
{
  const auto encoded = protocol::encodeFrame(0x91U, 0xBEEFU, {1U, 2U, 3U, 4U});
  for (std::size_t split = 0; split < encoded.size(); ++split) {
    protocol::StreamParser parser;
    std::vector<std::uint8_t> first(encoded.begin(), encoded.begin() + split);
    std::vector<std::uint8_t> second(encoded.begin() + split, encoded.end());
    EXPECT_TRUE(parser.feed(first).empty()) << "split=" << split;
    const auto frames = parser.feed(second);
    ASSERT_EQ(frames.size(), 1U) << "split=" << split;
    EXPECT_EQ(frames.front(), (protocol::Frame{0x91U, 0xBEEFU, {1U, 2U, 3U, 4U}}));
  }
}

TEST(ProtocolV1Parser, ParsesConcatenatedFrames)
{
  const auto first = protocol::encodeFrame(0x80U, 1U, {1U, 0U, 1U, 0U});
  const auto second = protocol::encodeFrame(0x84U, 2U, std::vector<std::uint8_t>(46U, 0x55U));
  auto bytes = first;
  bytes.insert(bytes.end(), second.begin(), second.end());

  protocol::StreamParser parser;
  const auto frames = parser.feed(bytes);
  ASSERT_EQ(frames.size(), 2U);
  EXPECT_EQ(frames[0].sequence, 1U);
  EXPECT_EQ(frames[1].sequence, 2U);
  EXPECT_EQ(parser.statistics().valid_frames, 2U);
}

TEST(ProtocolV1Parser, PreservesPartialSofAcrossNoiseChunks)
{
  const auto encoded = protocol::encodeFrame(0x80U, 0xCAFEU, {4U, 0U, 1U, 0U});
  protocol::StreamParser parser;
  EXPECT_TRUE(parser.feed({0x00U, 0xFFU, 0xA5U}).empty());
  EXPECT_EQ(parser.bufferedBytes(), 1U);

  std::vector<std::uint8_t> remainder(encoded.begin() + 1, encoded.end());
  const auto frames = parser.feed(remainder);
  ASSERT_EQ(frames.size(), 1U);
  EXPECT_EQ(frames.front().sequence, 0xCAFEU);
  EXPECT_EQ(parser.statistics().discarded_bytes, 2U);
}

TEST(ProtocolV1Parser, ResynchronizesAfterInvalidLengthAndVersion)
{
  const auto valid = protocol::encodeFrame(0x80U, 9U, {4U, 0U, 1U, 0U});
  std::vector<std::uint8_t> bytes{
    0xA5U, 0x5AU, 0x01U, 0x81U, 0U, 0U, 53U, 0U,
    0xA5U, 0x5AU, 0x02U, 0x80U, 0U, 0U, 0U, 0U};
  bytes.insert(bytes.end(), valid.begin(), valid.end());

  protocol::StreamParser parser;
  const auto frames = parser.feed(bytes);
  ASSERT_EQ(frames.size(), 1U);
  EXPECT_EQ(frames.front().sequence, 9U);
  EXPECT_EQ(parser.statistics().length_errors, 1U);
  EXPECT_EQ(parser.statistics().version_errors, 1U);
}

TEST(ProtocolV1Parser, ResynchronizesAfterBadCrc)
{
  auto damaged = protocol::encodeFrame(0x81U, 10U, {0xA5U, 0x5AU, 0x10U});
  damaged.back() ^= 0x01U;
  const auto valid = protocol::encodeFrame(0x80U, 11U, {4U, 0U, 1U, 0U});
  damaged.insert(damaged.end(), valid.begin(), valid.end());

  protocol::StreamParser parser;
  const auto frames = parser.feed(damaged);
  ASSERT_EQ(frames.size(), 1U);
  EXPECT_EQ(frames.front().sequence, 11U);
  EXPECT_EQ(parser.statistics().crc_errors, 1U);
}

TEST(ProtocolV1Parser, RecoversValidFrameEmbeddedInCorruptCandidate)
{
  const auto valid = protocol::encodeFrame(0x80U, 12U, {4U, 0U, 1U, 0U});
  std::vector<std::uint8_t> bytes{
    0xA5U, 0x5AU, 0x01U, 0x99U, 0U, 0U,
    static_cast<std::uint8_t>(valid.size()), 0U};
  bytes.insert(bytes.end(), valid.begin(), valid.end());
  bytes.push_back(0U);
  bytes.push_back(0U);

  protocol::StreamParser parser;
  const auto frames = parser.feed(bytes);
  ASSERT_EQ(frames.size(), 1U);
  EXPECT_EQ(frames.front().sequence, 12U);
  EXPECT_EQ(parser.statistics().crc_errors, 1U);
}

TEST(ProtocolV1Parser, ResetClearsBufferedDataAndStatistics)
{
  protocol::StreamParser parser;
  parser.feed({0x00U, 0xA5U});
  ASSERT_NE(parser.bufferedBytes(), 0U);
  ASSERT_NE(parser.statistics().discarded_bytes, 0U);
  parser.reset();
  EXPECT_EQ(parser.bufferedBytes(), 0U);
  EXPECT_EQ(parser.statistics().discarded_bytes, 0U);
}

TEST(ProtocolV1Payloads, DecodesAckAndRejectsWrongTypeOrLength)
{
  const auto decoded = protocol::decodeAck(
    makeFrame(
      protocol::MessageType::kAck, {0x04U, 0x00U, 0x01U, 0x05U}));
  ASSERT_TRUE(decoded.has_value());
  EXPECT_EQ(decoded->request_type, 0x04U);
  EXPECT_EQ(decoded->runtime_fault, 0x05U);
  EXPECT_FALSE(protocol::decodeAck(makeFrame(protocol::MessageType::kStatus, {0U, 0U, 0U, 0U})));
  EXPECT_FALSE(protocol::decodeAck(makeFrame(protocol::MessageType::kAck, {0U, 0U, 0U})));
}

TEST(ProtocolV1Payloads, DecodesStatusLittleEndianFields)
{
  std::vector<std::uint8_t> payload;
  appendUnsigned(payload, std::uint32_t{0x78563412U});
  appendUnsigned(payload, std::uint32_t{2U});
  appendUnsigned(payload, std::uint32_t{3U});
  appendUnsigned(payload, std::uint32_t{4U});
  appendUnsigned(payload, std::uint16_t{0xBEEFU});
  payload.insert(payload.end(), {2U, 5U, 7U, 9U});
  appendUnsigned(payload, std::uint16_t{0x0181U});
  appendSigned(payload, std::int16_t{-200});
  appendSigned(payload, std::int16_t{1500});
  appendSigned(payload, std::int16_t{-1});
  appendSigned(payload, std::int16_t{2});
  appendSigned(payload, std::int16_t{-3});
  appendSigned(payload, std::int16_t{4});
  appendUnsigned(payload, std::uint32_t{10U});
  appendUnsigned(payload, std::uint32_t{11U});
  appendUnsigned(payload, std::uint32_t{12U});
  appendUnsigned(payload, std::uint32_t{13U});
  ASSERT_EQ(payload.size(), 52U);

  const auto decoded = protocol::decodeStatus(makeFrame(protocol::MessageType::kStatus, payload));
  ASSERT_TRUE(decoded.has_value());
  EXPECT_EQ(decoded->uptime_ms, 0x78563412U);
  EXPECT_EQ(decoded->last_host_sequence, 0xBEEFU);
  EXPECT_EQ(decoded->flags, 0x0181U);
  EXPECT_EQ(decoded->requested_linear_x_mm_s, -200);
  EXPECT_EQ(decoded->requested_angular_z_mrad_s, 1500);
  EXPECT_EQ(decoded->wheel_speed_mm_s, (std::array<std::int16_t, 4>{-1, 2, -3, 4}));
  EXPECT_EQ(decoded->dropped_tx_frames, 13U);
}

TEST(ProtocolV1Payloads, DecodesWheelStateSignedLittleEndianFields)
{
  std::vector<std::uint8_t> payload;
  appendUnsigned(payload, std::uint32_t{1234U});
  appendSigned(payload, std::int64_t{-1});
  appendSigned(payload, std::int64_t{2});
  appendSigned(payload, std::numeric_limits<std::int64_t>::min());
  appendSigned(payload, std::numeric_limits<std::int64_t>::max());
  appendSigned(payload, std::int32_t{-5});
  appendSigned(payload, std::int32_t{6});
  appendSigned(payload, std::int32_t{-7});
  appendSigned(payload, std::int32_t{8});
  ASSERT_EQ(payload.size(), 52U);

  const auto decoded = protocol::decodeWheelState(
    makeFrame(
      protocol::MessageType::kWheelState, payload));
  ASSERT_TRUE(decoded.has_value());
  EXPECT_EQ(
    decoded->accumulated_count,
    (std::array<std::int64_t, 4>{
      -1, 2, std::numeric_limits<std::int64_t>::min(),
      std::numeric_limits<std::int64_t>::max()}));
  EXPECT_EQ(decoded->filtered_counts_per_second, (std::array<std::int32_t, 4>{-5, 6, -7, 8}));
}

TEST(ProtocolV1Payloads, DecodesBatteryStateLittleEndianFields)
{
  std::vector<std::uint8_t> payload;
  appendUnsigned(payload, std::uint32_t{1000U});
  appendUnsigned(payload, std::uint32_t{12U});
  appendUnsigned(payload, std::uint32_t{3U});
  appendUnsigned(payload, std::uint16_t{1354U});
  appendUnsigned(payload, std::uint16_t{1350U});
  appendUnsigned(payload, std::uint16_t{1088U});
  appendUnsigned(payload, std::uint16_t{11968U});
  payload.insert(payload.end(), {1U, 1U});
  appendUnsigned(payload, std::uint16_t{4U});
  appendUnsigned(payload, std::uint16_t{9000U});
  appendUnsigned(payload, std::uint16_t{8500U});
  ASSERT_EQ(payload.size(), 28U);

  const auto decoded = protocol::decodeBatteryState(
    makeFrame(
      protocol::MessageType::kBatteryState, payload));
  ASSERT_TRUE(decoded.has_value());
  EXPECT_EQ(decoded->motor_bus_mv, 11968U);
  EXPECT_EQ(decoded->state, 1U);
  EXPECT_EQ(decoded->critical_threshold_mv, 8500U);
}

TEST(ProtocolV1Payloads, DecodesImuStateSignedLittleEndianFields)
{
  std::vector<std::uint8_t> payload;
  appendUnsigned(payload, std::uint32_t{1234U});
  appendUnsigned(payload, std::uint32_t{100U});
  for (const std::int32_t value : {10, -20, 9807, 1, -2, 3, -40000}) {
    appendSigned(payload, value);
  }
  appendUnsigned(payload, std::uint32_t{5U});
  appendUnsigned(payload, std::uint32_t{6U});
  payload.insert(payload.end(), {2U, 7U});
  ASSERT_EQ(payload.size(), 46U);

  const auto decoded =
    protocol::decodeImuState(makeFrame(protocol::MessageType::kImuState, payload));
  ASSERT_TRUE(decoded.has_value());
  EXPECT_EQ(decoded->linear_acceleration_mm_s2, (std::array<std::int32_t, 3>{10, -20, 9807}));
  EXPECT_EQ(decoded->angular_velocity_mrad_s, (std::array<std::int32_t, 3>{1, -2, 3}));
  EXPECT_EQ(decoded->temperature_millidegrees_c, -40000);
  EXPECT_EQ(decoded->read_errors, 5U);
  EXPECT_EQ(decoded->consecutive_errors, 6U);
  EXPECT_EQ(decoded->state, 2U);
  EXPECT_EQ(decoded->flags, 7U);
}

TEST(ProtocolV1Payloads, DecodesPreciseImuRawV2AndConvertsStateView)
{
  std::vector<std::uint8_t> payload;
  appendUnsigned(payload, std::uint32_t{1234U});
  appendUnsigned(payload, std::uint32_t{100U});
  for (const std::int16_t value : {100, -200, 8192, -57, 25, 146}) {
    appendSigned(payload, value);
  }
  for (const std::int32_t value : {-52438, 19020, 146592}) {
    appendSigned(payload, value);
  }
  appendSigned(payload, std::int32_t{28500});
  appendUnsigned(payload, std::uint32_t{0U});
  appendUnsigned(payload, std::uint32_t{0U});
  appendUnsigned(payload, std::uint16_t{655U});
  appendUnsigned(payload, std::uint16_t{8192U});
  payload.insert(payload.end(), {2U, 0x07U, 2U, 0U});
  ASSERT_EQ(payload.size(), 52U);

  const auto decoded = protocol::decodeImuRawV2(
    makeFrame(protocol::MessageType::kImuRawV2, payload));
  ASSERT_TRUE(decoded.has_value());
  EXPECT_EQ(decoded->gyro_bias_milli_raw, (std::array<std::int32_t, 3>{-52438, 19020, 146592}));
  EXPECT_EQ(decoded->angular_velocity_raw, (std::array<std::int16_t, 3>{-57, 25, 146}));
  EXPECT_EQ(decoded->format, 2U);
  EXPECT_EQ(decoded->reserved, 0U);
  const auto state = protocol::imuStateView(*decoded);
  EXPECT_EQ(state.flags, 0x07U);
  EXPECT_EQ(state.sample_count, 100U);
  EXPECT_EQ(state.temperature_millidegrees_c, 28500);

  auto invalid = payload;
  invalid[50] = 1U;
  EXPECT_FALSE(protocol::decodeImuRawV2(makeFrame(protocol::MessageType::kImuRawV2, invalid)));
}

TEST(ProtocolV1Encoding, SelectsPreciseImuStream)
{
  const auto frame = protocol::encodeImuStreamCommand(0x1234U, protocol::ImuStream::kRawV2);
  const auto frames = protocol::StreamParser{}.feed(frame);
  ASSERT_EQ(frames.size(), 1U);
  EXPECT_EQ(
    frames.front().message_type,
    static_cast<std::uint8_t>(protocol::MessageType::kCmdSetImuStream));
  EXPECT_EQ(frames.front().payload, (std::vector<std::uint8_t>{2U}));
}

}  // namespace
