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

#include <fcntl.h>
#include <poll.h>
#include <pty.h>
#include <unistd.h>

#include <array>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <stdexcept>
#include <string>
#include <thread>
#include <vector>

#include "rosdemo_base/serial_transport.hpp"

namespace
{

class Pseudoterminal
{
public:
  Pseudoterminal()
  {
    std::array<char, 128> slave_name{};
    int slave_descriptor = -1;
    if (::openpty(
        &master_descriptor_, &slave_descriptor, slave_name.data(), nullptr,
        nullptr) != 0)
    {
      throw std::runtime_error("openpty failed");
    }
    slave_name_ = slave_name.data();
    static_cast<void>(::close(slave_descriptor));
  }

  ~Pseudoterminal()
  {
    closeMaster();
  }

  Pseudoterminal(const Pseudoterminal &) = delete;
  Pseudoterminal & operator=(const Pseudoterminal &) = delete;

  const std::string & slaveName() const noexcept
  {
    return slave_name_;
  }

  int masterDescriptor() const noexcept
  {
    return master_descriptor_;
  }

  void closeMaster() noexcept
  {
    if (master_descriptor_ >= 0) {
      static_cast<void>(::close(master_descriptor_));
      master_descriptor_ = -1;
    }
  }

private:
  int master_descriptor_{-1};
  std::string slave_name_;
};

rosdemo_base::SerialConfig makeConfig(const std::string & device)
{
  rosdemo_base::SerialConfig config;
  config.device = device;
  config.read_timeout = std::chrono::milliseconds(20);
  config.write_timeout = std::chrono::milliseconds(100);
  config.assert_dtr = false;
  return config;
}

TEST(SerialTransport, RejectsInvalidConfiguration)
{
  EXPECT_THROW(
    {
      rosdemo_base::SerialTransport transport(rosdemo_base::SerialConfig{});
    }, std::invalid_argument);
  auto config = makeConfig("/dev/null");
  config.baud_rate = 9600U;
  EXPECT_THROW(
    {
      rosdemo_base::SerialTransport transport(config);
    }, std::invalid_argument);
}

TEST(SerialTransport, ExchangesBytesThroughPseudoterminal)
{
  Pseudoterminal terminal;
  rosdemo_base::SerialTransport transport(makeConfig(terminal.slaveName()));
  transport.open();
  ASSERT_TRUE(transport.isOpen());

  const std::array<std::uint8_t, 4> from_device{0xA5U, 0x5AU, 0x01U, 0x80U};
  ASSERT_EQ(
    ::write(terminal.masterDescriptor(), from_device.data(), from_device.size()),
    static_cast<ssize_t>(from_device.size()));
  std::array<std::uint8_t, 16> received{};
  const auto received_size = transport.readSome(received.data(), received.size());
  ASSERT_EQ(received_size, from_device.size());
  EXPECT_TRUE(std::equal(from_device.begin(), from_device.end(), received.begin()));

  const std::array<std::uint8_t, 3> to_device{0x04U, 0x12U, 0x34U};
  transport.writeAll(to_device.data(), to_device.size());
  pollfd descriptor{terminal.masterDescriptor(), POLLIN, 0};
  ASSERT_EQ(::poll(&descriptor, 1U, 100), 1);
  std::array<std::uint8_t, 16> host_bytes{};
  const auto host_size = ::read(terminal.masterDescriptor(), host_bytes.data(), host_bytes.size());
  ASSERT_EQ(host_size, static_cast<ssize_t>(to_device.size()));
  EXPECT_TRUE(std::equal(to_device.begin(), to_device.end(), host_bytes.begin()));

  transport.close();
  EXPECT_FALSE(transport.isOpen());
}

TEST(SerialTransport, ReadTimeoutReturnsNoBytes)
{
  Pseudoterminal terminal;
  rosdemo_base::SerialTransport transport(makeConfig(terminal.slaveName()));
  transport.open();
  std::array<std::uint8_t, 8> received{};
  EXPECT_EQ(transport.readSome(received.data(), received.size()), 0U);
}

TEST(SerialTransport, DetectsPseudoterminalDisconnect)
{
  Pseudoterminal terminal;
  rosdemo_base::SerialTransport transport(makeConfig(terminal.slaveName()));
  transport.open();
  terminal.closeMaster();
  std::array<std::uint8_t, 8> received{};
  EXPECT_THROW(transport.readSome(received.data(), received.size()), std::runtime_error);
}

TEST(SerialTransport, PreventsTwoDriversFromOpeningTheSameDevice)
{
  Pseudoterminal terminal;
  rosdemo_base::SerialTransport first(makeConfig(terminal.slaveName()));
  rosdemo_base::SerialTransport second(makeConfig(terminal.slaveName()));
  first.open();
  EXPECT_THROW(second.open(), std::runtime_error);
  EXPECT_FALSE(second.isOpen());
  first.close();
  EXPECT_NO_THROW(second.open());
  EXPECT_TRUE(second.isOpen());
}

TEST(SerialTransport, WriteDeadlineAppliesToTheWholeBuffer)
{
  Pseudoterminal terminal;
  rosdemo_base::SerialTransport transport(makeConfig(terminal.slaveName()));
  transport.open();
  std::atomic<bool> draining{true};
  std::thread reader([&]() {
      std::array<std::uint8_t, 2048> buffer{};
      while (draining.load()) {
        pollfd descriptor{terminal.masterDescriptor(), POLLIN, 0};
        if (::poll(&descriptor, 1U, 10) > 0) {
          const auto received = ::read(
            terminal.masterDescriptor(), buffer.data(), buffer.size());
          if (received <= 0) {
            break;
          }
        }
        std::this_thread::sleep_for(std::chrono::milliseconds(5));
      }
    });
  const std::vector<std::uint8_t> data(128U * 1024U, 0x5AU);
  EXPECT_THROW(transport.writeAll(data.data(), data.size()), std::runtime_error);
  draining.store(false);
  reader.join();
}

TEST(SerialTransport, ZeroTimeoutAllowsAnImmediatelyWritableBuffer)
{
  Pseudoterminal terminal;
  auto config = makeConfig(terminal.slaveName());
  config.write_timeout = std::chrono::milliseconds(0);
  rosdemo_base::SerialTransport transport(config);
  transport.open();
  const std::array<std::uint8_t, 3> data{1U, 2U, 3U};
  EXPECT_NO_THROW(transport.writeAll(data.data(), data.size()));
}

}  // namespace
