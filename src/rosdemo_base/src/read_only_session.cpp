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

#include "rosdemo_base/read_only_session.hpp"

#include <utility>

namespace rosdemo_base
{

std::vector<std::uint8_t> ReadOnlySession::start(std::uint16_t sequence)
{
  parser_.reset();
  synchronization_sequence_ = sequence;
  synchronized_ = false;
  counters_ = {};
  latest_status_.reset();
  latest_wheel_state_.reset();
  latest_battery_state_.reset();
  latest_imu_state_.reset();
  latest_imu_raw_v2_.reset();
  previous_status_time_.reset();
  previous_wheel_time_.reset();
  previous_battery_time_.reset();
  previous_imu_time_.reset();
  previous_imu_raw_time_.reset();
  return makeKeepalive(sequence);
}

std::vector<std::uint8_t> ReadOnlySession::makeKeepalive(std::uint16_t sequence) const
{
  return protocol_v1::encodeFrame(protocol_v1::MessageType::kCmdGetStatus, sequence);
}

std::vector<std::uint8_t> ReadOnlySession::makeSafetyStop(std::uint16_t sequence) const
{
  return protocol_v1::encodeFrame(protocol_v1::MessageType::kCmdStop, sequence);
}

std::vector<std::uint8_t> ReadOnlySession::makeClearFault(std::uint16_t sequence) const
{
  return protocol_v1::encodeFrame(protocol_v1::MessageType::kCmdClearFault, sequence);
}

std::vector<std::uint8_t> ReadOnlySession::makeSetImuStream(
  std::uint16_t sequence, protocol_v1::ImuStream stream) const
{
  return protocol_v1::encodeImuStreamCommand(sequence, stream);
}

std::vector<TelemetryEvent> ReadOnlySession::feed(const std::uint8_t * data, std::size_t size)
{
  std::vector<TelemetryEvent> events;
  for (const auto & frame : parser_.feed(data, size)) {
    if (auto event = processFrame(frame)) {
      events.push_back(std::move(*event));
    }
  }
  return events;
}

std::vector<TelemetryEvent> ReadOnlySession::feed(const std::vector<std::uint8_t> & data)
{
  return feed(data.data(), data.size());
}

bool ReadOnlySession::synchronized() const noexcept
{
  return synchronized_;
}

const ReadOnlyCounters & ReadOnlySession::counters() const noexcept
{
  return counters_;
}

const protocol_v1::ParserStatistics & ReadOnlySession::parserStatistics() const noexcept
{
  return parser_.statistics();
}

const std::optional<protocol_v1::Status> & ReadOnlySession::latestStatus() const noexcept
{
  return latest_status_;
}

const std::optional<protocol_v1::WheelState> & ReadOnlySession::latestWheelState() const noexcept
{
  return latest_wheel_state_;
}

const std::optional<protocol_v1::BatteryState> & ReadOnlySession::latestBatteryState() const
noexcept
{
  return latest_battery_state_;
}

const std::optional<protocol_v1::ImuState> & ReadOnlySession::latestImuState() const noexcept
{
  return latest_imu_state_;
}

const std::optional<protocol_v1::ImuRawV2> & ReadOnlySession::latestImuRawV2() const noexcept
{
  return latest_imu_raw_v2_;
}

std::optional<TelemetryEvent> ReadOnlySession::processFrame(
  const protocol_v1::Frame & frame)
{
  switch (static_cast<protocol_v1::MessageType>(frame.message_type)) {
    case protocol_v1::MessageType::kAck:
      {
        const bool was_synchronized = synchronized_;
        const auto ack = protocol_v1::decodeAck(frame);
        if (!ack) {
          ++counters_.malformed_known_messages;
          return std::nullopt;
        }
        ++counters_.ack;
        if (ack->result != 0U) {
          ++counters_.rejected_ack;
        }
        if (
          frame.sequence == synchronization_sequence_ &&
          ack->request_type == static_cast<std::uint8_t>(protocol_v1::MessageType::kCmdGetStatus) &&
          ack->result == 0U)
        {
          synchronized_ = true;
        }
        if (was_synchronized) {
          return TelemetryEvent{AckEvent{frame.sequence, *ack}};
        }
        return std::nullopt;
      }
    case protocol_v1::MessageType::kStatus:
      {
        const auto decoded = protocol_v1::decodeStatus(frame);
        if (!decoded) {
          ++counters_.malformed_known_messages;
          return std::nullopt;
        }
        trackTimestamp(previous_status_time_, decoded->uptime_ms);
        latest_status_ = decoded;
        ++counters_.status;
        if (synchronized_) {
          return TelemetryEvent{*decoded};
        }
        return std::nullopt;
      }
    case protocol_v1::MessageType::kWheelState:
      {
        const auto decoded = protocol_v1::decodeWheelState(frame);
        if (!decoded) {
          ++counters_.malformed_known_messages;
          return std::nullopt;
        }
        trackTimestamp(previous_wheel_time_, decoded->sample_time_ms);
        latest_wheel_state_ = decoded;
        ++counters_.wheel_state;
        if (synchronized_) {
          return TelemetryEvent{*decoded};
        }
        return std::nullopt;
      }
    case protocol_v1::MessageType::kBatteryState:
      {
        const auto decoded = protocol_v1::decodeBatteryState(frame);
        if (!decoded) {
          ++counters_.malformed_known_messages;
          return std::nullopt;
        }
        trackTimestamp(previous_battery_time_, decoded->sample_time_ms);
        latest_battery_state_ = decoded;
        ++counters_.battery_state;
        if (synchronized_) {
          return TelemetryEvent{*decoded};
        }
        return std::nullopt;
      }
    case protocol_v1::MessageType::kImuState:
      {
        const auto decoded = protocol_v1::decodeImuState(frame);
        if (!decoded) {
          ++counters_.malformed_known_messages;
          return std::nullopt;
        }
        trackTimestamp(previous_imu_time_, decoded->sample_time_ms);
        latest_imu_state_ = decoded;
        ++counters_.imu_state;
        if (synchronized_) {
          return TelemetryEvent{*decoded};
        }
        return std::nullopt;
      }
    case protocol_v1::MessageType::kImuRawV2:
      {
        const auto decoded = protocol_v1::decodeImuRawV2(frame);
        if (!decoded) {
          ++counters_.malformed_known_messages;
          return std::nullopt;
        }
        trackTimestamp(previous_imu_raw_time_, decoded->sample_time_ms);
        latest_imu_raw_v2_ = decoded;
        // The safety and calibration gates consume the common state/flags;
        // publication uses the raw v2 sample to preserve fractional bias.
        latest_imu_state_ = protocol_v1::imuStateView(*decoded);
        ++counters_.imu_raw_v2;
        if (synchronized_) {
          return TelemetryEvent{*decoded};
        }
        return std::nullopt;
      }
    default:
      ++counters_.unexpected_messages;
      return std::nullopt;
  }
}

void ReadOnlySession::trackTimestamp(
  std::optional<std::uint32_t> & previous,
  std::uint32_t current)
{
  if (previous) {
    const auto delta = static_cast<std::uint32_t>(current - *previous);
    if (delta == 0U) {
      ++counters_.timestamp_duplicates;
    } else if (delta > 0x80000000U) {
      ++counters_.timestamp_regressions;
    }
  }
  previous = current;
}

}  // namespace rosdemo_base
