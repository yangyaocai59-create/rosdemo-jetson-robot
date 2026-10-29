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

#include "rosdemo_base/protocol_v1.hpp"

#include <algorithm>
#include <cmath>
#include <limits>
#include <stdexcept>
#include <type_traits>

namespace rosdemo_base::protocol_v1
{
namespace
{

template<typename Unsigned>
Unsigned readUnsigned(const std::vector<std::uint8_t> & data, std::size_t offset) noexcept
{
  static_assert(std::is_unsigned_v<Unsigned>);
  std::uint64_t value = 0U;
  for (std::size_t index = 0; index < sizeof(Unsigned); ++index) {
    value |= static_cast<std::uint64_t>(data[offset + index]) << (index * 8U);
  }
  return static_cast<Unsigned>(value);
}

template<typename Signed>
Signed readSigned(const std::vector<std::uint8_t> & data, std::size_t offset) noexcept
{
  static_assert(std::is_signed_v<Signed>);
  using Unsigned = std::make_unsigned_t<Signed>;
  const auto bits = readUnsigned<Unsigned>(data, offset);
  constexpr auto signed_max = static_cast<Unsigned>(std::numeric_limits<Signed>::max());
  if (bits <= signed_max) {
    return static_cast<Signed>(bits);
  }
  return static_cast<Signed>(-1 - static_cast<Signed>(static_cast<Unsigned>(~bits)));
}

template<typename Unsigned>
void appendUnsigned(std::vector<std::uint8_t> & destination, Unsigned value)
{
  static_assert(std::is_unsigned_v<Unsigned>);
  for (std::size_t index = 0; index < sizeof(Unsigned); ++index) {
    destination.push_back(static_cast<std::uint8_t>((value >> (index * 8U)) & 0xFFU));
  }
}

bool hasTypeAndSize(const Frame & frame, MessageType type, std::size_t payload_size) noexcept
{
  return frame.message_type == static_cast<std::uint8_t>(type) &&
         frame.payload.size() == payload_size;
}

}  // namespace

bool Frame::operator==(const Frame & other) const
{
  return message_type == other.message_type && sequence == other.sequence &&
         payload == other.payload;
}

std::uint16_t crc16CcittFalse(const std::uint8_t * data, std::size_t size) noexcept
{
  std::uint16_t crc = 0xFFFFU;
  for (std::size_t index = 0; index < size; ++index) {
    crc ^= static_cast<std::uint16_t>(data[index]) << 8U;
    for (unsigned int bit = 0; bit < 8U; ++bit) {
      crc = (crc & 0x8000U) != 0U ?
        static_cast<std::uint16_t>((crc << 1U) ^ 0x1021U) :
        static_cast<std::uint16_t>(crc << 1U);
    }
  }
  return crc;
}

std::uint16_t crc16CcittFalse(const std::vector<std::uint8_t> & data) noexcept
{
  return crc16CcittFalse(data.data(), data.size());
}

std::vector<std::uint8_t> encodeFrame(
  std::uint8_t message_type,
  std::uint16_t sequence,
  const std::vector<std::uint8_t> & payload)
{
  if (payload.size() > kMaxPayloadSize) {
    throw std::invalid_argument("protocol v1 payload exceeds 52 bytes");
  }

  std::vector<std::uint8_t> encoded;
  encoded.reserve(kFrameOverhead + payload.size());
  encoded.push_back(kSof0);
  encoded.push_back(kSof1);
  encoded.push_back(kVersion);
  encoded.push_back(message_type);
  appendUnsigned(encoded, sequence);
  appendUnsigned(encoded, static_cast<std::uint16_t>(payload.size()));
  encoded.insert(encoded.end(), payload.begin(), payload.end());

  const auto crc = crc16CcittFalse(encoded.data() + 2U, encoded.size() - 2U);
  appendUnsigned(encoded, crc);
  return encoded;
}

std::vector<std::uint8_t> encodeFrame(
  MessageType message_type,
  std::uint16_t sequence,
  const std::vector<std::uint8_t> & payload)
{
  return encodeFrame(static_cast<std::uint8_t>(message_type), sequence, payload);
}

std::vector<std::uint8_t> encodeVelocityCommand(
  std::uint16_t sequence,
  std::int32_t linear_x_mm_s,
  std::int32_t angular_z_mrad_s)
{
  if (linear_x_mm_s < -kMaxLinearXMillimetresPerSecond ||
    linear_x_mm_s > kMaxLinearXMillimetresPerSecond ||
    angular_z_mrad_s < -kMaxAngularZMilliradiansPerSecond ||
    angular_z_mrad_s > kMaxAngularZMilliradiansPerSecond)
  {
    throw std::invalid_argument("velocity command exceeds protocol v1 limits");
  }

  std::vector<std::uint8_t> payload;
  payload.reserve(8U);
  appendUnsigned(payload, static_cast<std::uint32_t>(linear_x_mm_s));
  appendUnsigned(payload, static_cast<std::uint32_t>(angular_z_mrad_s));
  return encodeFrame(MessageType::kCmdVelocity, sequence, payload);
}

std::vector<std::uint8_t> encodeImuStreamCommand(
  std::uint16_t sequence,
  ImuStream stream)
{
  return encodeFrame(
    MessageType::kCmdSetImuStream, sequence,
    {static_cast<std::uint8_t>(stream)});
}

std::vector<Frame> StreamParser::feed(const std::uint8_t * data, std::size_t size)
{
  if (size != 0U && data == nullptr) {
    throw std::invalid_argument("non-zero parser input has a null data pointer");
  }
  if (size != 0U) {
    buffer_.insert(buffer_.end(), data, data + size);
  }
  std::vector<Frame> frames;
  constexpr std::array<std::uint8_t, 2> sof_pattern{kSof0, kSof1};

  while (true) {
    const auto sof = std::search(
      buffer_.begin(), buffer_.end(),
      sof_pattern.begin(), sof_pattern.end());

    if (sof == buffer_.end()) {
      const bool preserve_partial_sof = !buffer_.empty() && buffer_.back() == kSof0;
      const auto discard_count = buffer_.size() - (preserve_partial_sof ? 1U : 0U);
      discardPrefix(discard_count);
      break;
    }

    discardPrefix(static_cast<std::size_t>(std::distance(buffer_.begin(), sof)));
    if (buffer_.size() < kHeaderSize) {
      break;
    }

    if (buffer_[2] != kVersion) {
      ++statistics_.version_errors;
      discardPrefix(1U);
      continue;
    }

    const auto payload_length = readUnsigned<std::uint16_t>(buffer_, 6U);
    if (payload_length > kMaxPayloadSize) {
      ++statistics_.length_errors;
      discardPrefix(1U);
      continue;
    }

    const auto frame_size = kFrameOverhead + static_cast<std::size_t>(payload_length);
    if (buffer_.size() < frame_size) {
      break;
    }

    const auto received_crc = readUnsigned<std::uint16_t>(buffer_, kHeaderSize + payload_length);
    const auto calculated_crc = crc16CcittFalse(
      buffer_.data() + 2U, 6U + static_cast<std::size_t>(payload_length));
    if (received_crc != calculated_crc) {
      ++statistics_.crc_errors;
      discardPrefix(1U);
      continue;
    }

    Frame frame;
    frame.message_type = buffer_[3];
    frame.sequence = readUnsigned<std::uint16_t>(buffer_, 4U);
    frame.payload.assign(
      buffer_.begin() + static_cast<std::ptrdiff_t>(kHeaderSize),
      buffer_.begin() + static_cast<std::ptrdiff_t>(kHeaderSize + payload_length));
    frames.push_back(std::move(frame));
    ++statistics_.valid_frames;
    buffer_.erase(buffer_.begin(), buffer_.begin() + static_cast<std::ptrdiff_t>(frame_size));
  }

  return frames;
}

std::vector<Frame> StreamParser::feed(const std::vector<std::uint8_t> & data)
{
  return feed(data.data(), data.size());
}

void StreamParser::reset() noexcept
{
  buffer_.clear();
  statistics_ = {};
}

const ParserStatistics & StreamParser::statistics() const noexcept
{
  return statistics_;
}

std::size_t StreamParser::bufferedBytes() const noexcept
{
  return buffer_.size();
}

void StreamParser::discardPrefix(std::size_t count)
{
  if (count == 0U) {
    return;
  }
  statistics_.discarded_bytes += count;
  buffer_.erase(buffer_.begin(), buffer_.begin() + static_cast<std::ptrdiff_t>(count));
}

std::optional<Ack> decodeAck(const Frame & frame) noexcept
{
  if (!hasTypeAndSize(frame, MessageType::kAck, 4U)) {
    return std::nullopt;
  }
  return Ack{frame.payload[0], frame.payload[1], frame.payload[2], frame.payload[3]};
}

std::optional<Status> decodeStatus(const Frame & frame) noexcept
{
  if (!hasTypeAndSize(frame, MessageType::kStatus, 52U)) {
    return std::nullopt;
  }
  Status status;
  status.uptime_ms = readUnsigned<std::uint32_t>(frame.payload, 0U);
  status.runtime_command_sequence = readUnsigned<std::uint32_t>(frame.payload, 4U);
  status.accepted_commands = readUnsigned<std::uint32_t>(frame.payload, 8U);
  status.rejected_commands = readUnsigned<std::uint32_t>(frame.payload, 12U);
  status.last_host_sequence = readUnsigned<std::uint16_t>(frame.payload, 16U);
  status.runtime_state = frame.payload[18];
  status.runtime_fault = frame.payload[19];
  status.last_stop_reason = frame.payload[20];
  status.controller_fault = frame.payload[21];
  status.flags = readUnsigned<std::uint16_t>(frame.payload, 22U);
  status.requested_linear_x_mm_s = readSigned<std::int16_t>(frame.payload, 24U);
  status.requested_angular_z_mrad_s = readSigned<std::int16_t>(frame.payload, 26U);
  for (std::size_t index = 0; index < status.wheel_speed_mm_s.size(); ++index) {
    status.wheel_speed_mm_s[index] = readSigned<std::int16_t>(frame.payload, 28U + index * 2U);
  }
  status.valid_protocol_frames = readUnsigned<std::uint32_t>(frame.payload, 36U);
  status.crc_errors = readUnsigned<std::uint32_t>(frame.payload, 40U);
  status.rx_overflow_packets = readUnsigned<std::uint32_t>(frame.payload, 44U);
  status.dropped_tx_frames = readUnsigned<std::uint32_t>(frame.payload, 48U);
  return status;
}

std::optional<WheelState> decodeWheelState(const Frame & frame) noexcept
{
  if (!hasTypeAndSize(frame, MessageType::kWheelState, 52U)) {
    return std::nullopt;
  }
  WheelState state;
  state.sample_time_ms = readUnsigned<std::uint32_t>(frame.payload, 0U);
  for (std::size_t index = 0; index < state.accumulated_count.size(); ++index) {
    state.accumulated_count[index] = readSigned<std::int64_t>(frame.payload, 4U + index * 8U);
    state.filtered_counts_per_second[index] =
      readSigned<std::int32_t>(frame.payload, 36U + index * 4U);
  }
  return state;
}

std::optional<BatteryState> decodeBatteryState(const Frame & frame) noexcept
{
  if (!hasTypeAndSize(frame, MessageType::kBatteryState, 28U)) {
    return std::nullopt;
  }
  BatteryState state;
  state.sample_time_ms = readUnsigned<std::uint32_t>(frame.payload, 0U);
  state.sample_count = readUnsigned<std::uint32_t>(frame.payload, 4U);
  state.adc_errors = readUnsigned<std::uint32_t>(frame.payload, 8U);
  state.raw_average = readUnsigned<std::uint16_t>(frame.payload, 12U);
  state.filtered_raw = readUnsigned<std::uint16_t>(frame.payload, 14U);
  state.adc_pin_mv = readUnsigned<std::uint16_t>(frame.payload, 16U);
  state.motor_bus_mv = readUnsigned<std::uint16_t>(frame.payload, 18U);
  state.state = frame.payload[20];
  state.flags = frame.payload[21];
  state.consecutive_errors = readUnsigned<std::uint16_t>(frame.payload, 22U);
  state.low_threshold_mv = readUnsigned<std::uint16_t>(frame.payload, 24U);
  state.critical_threshold_mv = readUnsigned<std::uint16_t>(frame.payload, 26U);
  return state;
}

std::optional<ImuState> decodeImuState(const Frame & frame) noexcept
{
  if (!hasTypeAndSize(frame, MessageType::kImuState, 46U)) {
    return std::nullopt;
  }
  ImuState state;
  state.sample_time_ms = readUnsigned<std::uint32_t>(frame.payload, 0U);
  state.sample_count = readUnsigned<std::uint32_t>(frame.payload, 4U);
  for (std::size_t index = 0; index < 3U; ++index) {
    state.linear_acceleration_mm_s2[index] = readSigned<std::int32_t>(
      frame.payload, 8U + index * 4U);
    state.angular_velocity_mrad_s[index] = readSigned<std::int32_t>(
      frame.payload, 20U + index * 4U);
  }
  state.temperature_millidegrees_c = readSigned<std::int32_t>(frame.payload, 32U);
  state.read_errors = readUnsigned<std::uint32_t>(frame.payload, 36U);
  state.consecutive_errors = readUnsigned<std::uint32_t>(frame.payload, 40U);
  state.state = frame.payload[44];
  state.flags = frame.payload[45];
  return state;
}

std::optional<ImuRawV2> decodeImuRawV2(const Frame & frame) noexcept
{
  if (!hasTypeAndSize(frame, MessageType::kImuRawV2, 52U) ||
    frame.payload[50] != 2U || frame.payload[51] != 0U)
  {
    return std::nullopt;
  }
  ImuRawV2 raw;
  raw.sample_time_ms = readUnsigned<std::uint32_t>(frame.payload, 0U);
  raw.sample_count = readUnsigned<std::uint32_t>(frame.payload, 4U);
  for (std::size_t index = 0U; index < 3U; ++index) {
    raw.linear_acceleration_raw[index] = readSigned<std::int16_t>(
      frame.payload, 8U + index * 2U);
    raw.angular_velocity_raw[index] = readSigned<std::int16_t>(
      frame.payload, 14U + index * 2U);
    raw.gyro_bias_milli_raw[index] = readSigned<std::int32_t>(
      frame.payload, 20U + index * 4U);
  }
  raw.temperature_millidegrees_c = readSigned<std::int32_t>(frame.payload, 32U);
  raw.read_errors = readUnsigned<std::uint32_t>(frame.payload, 36U);
  raw.consecutive_errors = readUnsigned<std::uint32_t>(frame.payload, 40U);
  raw.gyro_sensitivity_x10 = readUnsigned<std::uint16_t>(frame.payload, 44U);
  raw.accel_sensitivity = readUnsigned<std::uint16_t>(frame.payload, 46U);
  raw.state = frame.payload[48];
  raw.flags = frame.payload[49];
  raw.format = frame.payload[50];
  raw.reserved = frame.payload[51];
  if (raw.gyro_sensitivity_x10 == 0U || raw.accel_sensitivity == 0U) {
    return std::nullopt;
  }
  return raw;
}

ImuState imuStateView(const ImuRawV2 & raw) noexcept
{
  ImuState state;
  state.sample_time_ms = raw.sample_time_ms;
  state.sample_count = raw.sample_count;
  state.temperature_millidegrees_c = raw.temperature_millidegrees_c;
  state.read_errors = raw.read_errors;
  state.consecutive_errors = raw.consecutive_errors;
  state.state = raw.state;
  state.flags = raw.flags;
  const double gyro_scale = static_cast<double>(raw.gyro_sensitivity_x10) / 10.0;
  constexpr double kRadPerDegree = 0.017453292519943295769;
  for (std::size_t index = 0U; index < 3U; ++index) {
    const double residual_raw =
      static_cast<double>(raw.angular_velocity_raw[index]) -
      static_cast<double>(raw.gyro_bias_milli_raw[index]) / 1000.0;
    state.angular_velocity_mrad_s[index] = static_cast<std::int32_t>(std::lround(
        residual_raw / gyro_scale * kRadPerDegree * 1000.0));
    state.linear_acceleration_mm_s2[index] = static_cast<std::int32_t>(std::lround(
        static_cast<double>(raw.linear_acceleration_raw[index]) /
        static_cast<double>(raw.accel_sensitivity) * 9.80665 * 1000.0));
  }
  return state;
}

}  // namespace rosdemo_base::protocol_v1
