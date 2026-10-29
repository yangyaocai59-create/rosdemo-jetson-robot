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

#ifndef ROSDEMO_BASE__READ_ONLY_SESSION_HPP_
#define ROSDEMO_BASE__READ_ONLY_SESSION_HPP_

#include <cstddef>
#include <cstdint>
#include <optional>
#include <variant>
#include <vector>

#include "rosdemo_base/protocol_v1.hpp"

namespace rosdemo_base
{

struct ReadOnlyCounters
{
  std::uint64_t ack{};
  std::uint64_t rejected_ack{};
  std::uint64_t status{};
  std::uint64_t wheel_state{};
  std::uint64_t battery_state{};
  std::uint64_t imu_state{};
  std::uint64_t imu_raw_v2{};
  std::uint64_t malformed_known_messages{};
  std::uint64_t unexpected_messages{};
  std::uint64_t timestamp_duplicates{};
  std::uint64_t timestamp_regressions{};
};

struct AckEvent
{
  std::uint16_t sequence{};
  protocol_v1::Ack ack;
};

using TelemetryEvent = std::variant<
  AckEvent,
  protocol_v1::Status,
  protocol_v1::WheelState,
  protocol_v1::BatteryState,
  protocol_v1::ImuState,
  protocol_v1::ImuRawV2>;

class ReadOnlySession
{
public:
  std::vector<std::uint8_t> start(std::uint16_t sequence);
  std::vector<std::uint8_t> makeKeepalive(std::uint16_t sequence) const;
  std::vector<std::uint8_t> makeSafetyStop(std::uint16_t sequence) const;
  std::vector<std::uint8_t> makeClearFault(std::uint16_t sequence) const;
  std::vector<std::uint8_t> makeSetImuStream(
    std::uint16_t sequence, protocol_v1::ImuStream stream) const;

  std::vector<TelemetryEvent> feed(const std::uint8_t * data, std::size_t size);
  std::vector<TelemetryEvent> feed(const std::vector<std::uint8_t> & data);

  bool synchronized() const noexcept;
  const ReadOnlyCounters & counters() const noexcept;
  const protocol_v1::ParserStatistics & parserStatistics() const noexcept;
  const std::optional<protocol_v1::Status> & latestStatus() const noexcept;
  const std::optional<protocol_v1::WheelState> & latestWheelState() const noexcept;
  const std::optional<protocol_v1::BatteryState> & latestBatteryState() const noexcept;
  const std::optional<protocol_v1::ImuState> & latestImuState() const noexcept;
  const std::optional<protocol_v1::ImuRawV2> & latestImuRawV2() const noexcept;

private:
  std::optional<TelemetryEvent> processFrame(const protocol_v1::Frame & frame);
  void trackTimestamp(std::optional<std::uint32_t> & previous, std::uint32_t current);

  protocol_v1::StreamParser parser_;
  std::uint16_t synchronization_sequence_{};
  bool synchronized_{};
  ReadOnlyCounters counters_;
  std::optional<protocol_v1::Status> latest_status_;
  std::optional<protocol_v1::WheelState> latest_wheel_state_;
  std::optional<protocol_v1::BatteryState> latest_battery_state_;
  std::optional<protocol_v1::ImuState> latest_imu_state_;
  std::optional<protocol_v1::ImuRawV2> latest_imu_raw_v2_;
  std::optional<std::uint32_t> previous_status_time_;
  std::optional<std::uint32_t> previous_wheel_time_;
  std::optional<std::uint32_t> previous_battery_time_;
  std::optional<std::uint32_t> previous_imu_time_;
  std::optional<std::uint32_t> previous_imu_raw_time_;
};

}  // namespace rosdemo_base

#endif  // ROSDEMO_BASE__READ_ONLY_SESSION_HPP_
