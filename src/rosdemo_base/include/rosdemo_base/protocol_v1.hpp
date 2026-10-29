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

#ifndef ROSDEMO_BASE__PROTOCOL_V1_HPP_
#define ROSDEMO_BASE__PROTOCOL_V1_HPP_

#include <array>
#include <cstddef>
#include <cstdint>
#include <optional>
#include <vector>

namespace rosdemo_base::protocol_v1
{

inline constexpr std::uint8_t kSof0 = 0xA5U;
inline constexpr std::uint8_t kSof1 = 0x5AU;
inline constexpr std::uint8_t kVersion = 1U;
inline constexpr std::size_t kHeaderSize = 8U;
inline constexpr std::size_t kCrcSize = 2U;
inline constexpr std::size_t kFrameOverhead = kHeaderSize + kCrcSize;
inline constexpr std::size_t kMaxPayloadSize = 52U;
inline constexpr std::size_t kMaxFrameSize = kFrameOverhead + kMaxPayloadSize;
inline constexpr std::int32_t kMaxLinearXMillimetresPerSecond = 200;
inline constexpr std::int32_t kMaxAngularZMilliradiansPerSecond = 1500;

enum class MessageType : std::uint8_t
{
  kCmdVelocity = 0x01U,
  kCmdStop = 0x02U,
  kCmdClearFault = 0x03U,
  kCmdGetStatus = 0x04U,
  kCmdCalibrateImu = 0x05U,
  kCmdSetImuStream = 0x06U,
  kAck = 0x80U,
  kStatus = 0x81U,
  kWheelState = 0x82U,
  kBatteryState = 0x83U,
  kImuState = 0x84U,
  kImuRawV1 = 0x85U,
  kImuRawV2 = 0x86U,
};

enum class ImuStream : std::uint8_t
{
  kLegacySi = 0U,
  kRawV1 = 1U,
  kRawV2 = 2U,
};

inline constexpr std::uint8_t kImuFlagValid = 0x01U;
inline constexpr std::uint8_t kImuFlagGyroBiasValid = 0x02U;
inline constexpr std::uint8_t kImuFlagInitialized = 0x04U;
inline constexpr std::uint8_t kImuFlagCalibrationActive = 0x08U;
inline constexpr std::uint8_t kImuFlagCalibrationResultValid = 0x10U;
inline constexpr std::uint8_t kImuFlagCalibrationLastSuccess = 0x20U;
inline constexpr std::uint8_t kImuFlagCalibrationLastMoved = 0x40U;
inline constexpr std::uint8_t kImuFlagCalibrationLastRange = 0x80U;

struct Frame
{
  std::uint8_t message_type{};
  std::uint16_t sequence{};
  std::vector<std::uint8_t> payload;

  bool operator==(const Frame & other) const;
};

std::uint16_t crc16CcittFalse(const std::uint8_t * data, std::size_t size) noexcept;
std::uint16_t crc16CcittFalse(const std::vector<std::uint8_t> & data) noexcept;

std::vector<std::uint8_t> encodeFrame(
  std::uint8_t message_type,
  std::uint16_t sequence,
  const std::vector<std::uint8_t> & payload = {});

std::vector<std::uint8_t> encodeFrame(
  MessageType message_type,
  std::uint16_t sequence,
  const std::vector<std::uint8_t> & payload = {});

std::vector<std::uint8_t> encodeVelocityCommand(
  std::uint16_t sequence,
  std::int32_t linear_x_mm_s,
  std::int32_t angular_z_mrad_s);

std::vector<std::uint8_t> encodeImuStreamCommand(
  std::uint16_t sequence,
  ImuStream stream);

struct ParserStatistics
{
  std::uint64_t valid_frames{};
  std::uint64_t crc_errors{};
  std::uint64_t version_errors{};
  std::uint64_t length_errors{};
  std::uint64_t discarded_bytes{};
};

class StreamParser
{
public:
  std::vector<Frame> feed(const std::uint8_t * data, std::size_t size);
  std::vector<Frame> feed(const std::vector<std::uint8_t> & data);
  void reset() noexcept;

  const ParserStatistics & statistics() const noexcept;
  std::size_t bufferedBytes() const noexcept;

private:
  void discardPrefix(std::size_t count);

  std::vector<std::uint8_t> buffer_;
  ParserStatistics statistics_;
};

struct Ack
{
  std::uint8_t request_type{};
  std::uint8_t result{};
  std::uint8_t runtime_state{};
  std::uint8_t runtime_fault{};
};

struct Status
{
  std::uint32_t uptime_ms{};
  std::uint32_t runtime_command_sequence{};
  std::uint32_t accepted_commands{};
  std::uint32_t rejected_commands{};
  std::uint16_t last_host_sequence{};
  std::uint8_t runtime_state{};
  std::uint8_t runtime_fault{};
  std::uint8_t last_stop_reason{};
  std::uint8_t controller_fault{};
  std::uint16_t flags{};
  std::int16_t requested_linear_x_mm_s{};
  std::int16_t requested_angular_z_mrad_s{};
  std::array<std::int16_t, 4> wheel_speed_mm_s{};
  std::uint32_t valid_protocol_frames{};
  std::uint32_t crc_errors{};
  std::uint32_t rx_overflow_packets{};
  std::uint32_t dropped_tx_frames{};
};

struct WheelState
{
  std::uint32_t sample_time_ms{};
  std::array<std::int64_t, 4> accumulated_count{};
  std::array<std::int32_t, 4> filtered_counts_per_second{};
};

struct BatteryState
{
  std::uint32_t sample_time_ms{};
  std::uint32_t sample_count{};
  std::uint32_t adc_errors{};
  std::uint16_t raw_average{};
  std::uint16_t filtered_raw{};
  std::uint16_t adc_pin_mv{};
  std::uint16_t motor_bus_mv{};
  std::uint8_t state{};
  std::uint8_t flags{};
  std::uint16_t consecutive_errors{};
  std::uint16_t low_threshold_mv{};
  std::uint16_t critical_threshold_mv{};
};

struct ImuState
{
  std::uint32_t sample_time_ms{};
  std::uint32_t sample_count{};
  std::array<std::int32_t, 3> linear_acceleration_mm_s2{};
  std::array<std::int32_t, 3> angular_velocity_mrad_s{};
  std::int32_t temperature_millidegrees_c{};
  std::uint32_t read_errors{};
  std::uint32_t consecutive_errors{};
  std::uint8_t state{};
  std::uint8_t flags{};
};

struct ImuRawV2
{
  std::uint32_t sample_time_ms{};
  std::uint32_t sample_count{};
  std::array<std::int16_t, 3> linear_acceleration_raw{};
  std::array<std::int16_t, 3> angular_velocity_raw{};
  std::array<std::int32_t, 3> gyro_bias_milli_raw{};
  std::int32_t temperature_millidegrees_c{};
  std::uint32_t read_errors{};
  std::uint32_t consecutive_errors{};
  std::uint16_t gyro_sensitivity_x10{};
  std::uint16_t accel_sensitivity{};
  std::uint8_t state{};
  std::uint8_t flags{};
  std::uint8_t format{};
  std::uint8_t reserved{};
};

std::optional<Ack> decodeAck(const Frame & frame) noexcept;
std::optional<Status> decodeStatus(const Frame & frame) noexcept;
std::optional<WheelState> decodeWheelState(const Frame & frame) noexcept;
std::optional<BatteryState> decodeBatteryState(const Frame & frame) noexcept;
std::optional<ImuState> decodeImuState(const Frame & frame) noexcept;
std::optional<ImuRawV2> decodeImuRawV2(const Frame & frame) noexcept;
ImuState imuStateView(const ImuRawV2 & raw) noexcept;

}  // namespace rosdemo_base::protocol_v1

#endif  // ROSDEMO_BASE__PROTOCOL_V1_HPP_
