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

#ifndef ROSDEMO_BASE__SERIAL_TRANSPORT_HPP_
#define ROSDEMO_BASE__SERIAL_TRANSPORT_HPP_

#include <chrono>
#include <cstddef>
#include <cstdint>
#include <string>

namespace rosdemo_base
{

struct SerialConfig
{
  std::string device;
  std::uint32_t baud_rate{115200U};
  std::chrono::milliseconds read_timeout{20};
  std::chrono::milliseconds write_timeout{200};
  bool assert_dtr{true};
};

class SerialTransport
{
public:
  explicit SerialTransport(SerialConfig config);
  ~SerialTransport();

  SerialTransport(const SerialTransport &) = delete;
  SerialTransport & operator=(const SerialTransport &) = delete;
  SerialTransport(SerialTransport &&) = delete;
  SerialTransport & operator=(SerialTransport &&) = delete;

  void open();
  void close() noexcept;
  bool isOpen() const noexcept;

  std::size_t readSome(std::uint8_t * destination, std::size_t capacity);
  void writeAll(const std::uint8_t * data, std::size_t size);

private:
  void setDtr(bool asserted);

  SerialConfig config_;
  int file_descriptor_{-1};
};

}  // namespace rosdemo_base

#endif  // ROSDEMO_BASE__SERIAL_TRANSPORT_HPP_
