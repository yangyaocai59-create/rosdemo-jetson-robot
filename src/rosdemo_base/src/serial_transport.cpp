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

#include "rosdemo_base/serial_transport.hpp"

#include <fcntl.h>
#include <poll.h>
#include <sys/file.h>
#include <sys/ioctl.h>
#include <termios.h>
#include <unistd.h>

#include <cerrno>
#include <cstring>
#include <stdexcept>
#include <string>
#include <utility>

namespace rosdemo_base
{
namespace
{

std::runtime_error systemError(const std::string & operation)
{
  return std::runtime_error(operation + ": " + std::strerror(errno));
}

speed_t baudConstant(std::uint32_t baud_rate)
{
  if (baud_rate != 115200U) {
    throw std::invalid_argument("USB CDC protocol v1 requires baud_rate=115200");
  }
  return B115200;
}

int boundedTimeout(std::chrono::milliseconds timeout)
{
  if (timeout.count() < 0 || timeout.count() > 60000) {
    throw std::invalid_argument("serial timeout must be in the range 0..60000 ms");
  }
  return static_cast<int>(timeout.count());
}

}  // namespace

SerialTransport::SerialTransport(SerialConfig config)
: config_(std::move(config))
{
  if (config_.device.empty()) {
    throw std::invalid_argument("serial device path must not be empty");
  }
  static_cast<void>(baudConstant(config_.baud_rate));
  static_cast<void>(boundedTimeout(config_.read_timeout));
  static_cast<void>(boundedTimeout(config_.write_timeout));
}

SerialTransport::~SerialTransport()
{
  close();
}

void SerialTransport::open()
{
  if (isOpen()) {
    throw std::logic_error("serial transport is already open");
  }

  const int descriptor = ::open(
    config_.device.c_str(), O_RDWR | O_NOCTTY | O_NONBLOCK | O_CLOEXEC);
  if (descriptor < 0) {
    throw systemError("open " + config_.device);
  }
  // All driver instances cooperate on the same device inode, including aliases.
  // Acquire ownership before changing termios or DTR on an already-used device.
  if (::flock(descriptor, LOCK_EX | LOCK_NB) != 0) {
    const auto error = systemError("lock " + config_.device);
    static_cast<void>(::close(descriptor));
    throw error;
  }
  file_descriptor_ = descriptor;

  try {
    termios attributes{};
    if (::tcgetattr(file_descriptor_, &attributes) != 0) {
      throw systemError("tcgetattr " + config_.device);
    }
    ::cfmakeraw(&attributes);
    const auto speed = baudConstant(config_.baud_rate);
    if (::cfsetispeed(&attributes, speed) != 0 || ::cfsetospeed(&attributes, speed) != 0) {
      throw systemError("set baud rate " + config_.device);
    }
    attributes.c_cflag |= static_cast<tcflag_t>(CLOCAL | CREAD);
    attributes.c_cflag &= static_cast<tcflag_t>(~CSTOPB);
    attributes.c_cflag &= static_cast<tcflag_t>(~CRTSCTS);
    attributes.c_cflag &= static_cast<tcflag_t>(~CSIZE);
    attributes.c_cflag |= CS8;
    attributes.c_cc[VMIN] = 0;
    attributes.c_cc[VTIME] = 0;
    if (::tcsetattr(file_descriptor_, TCSANOW, &attributes) != 0) {
      throw systemError("tcsetattr " + config_.device);
    }
    if (::tcflush(file_descriptor_, TCIFLUSH) != 0) {
      throw systemError("tcflush " + config_.device);
    }
    if (config_.assert_dtr) {
      setDtr(true);
    }
  } catch (...) {
    close();
    throw;
  }
}

void SerialTransport::close() noexcept
{
  if (!isOpen()) {
    return;
  }
  if (config_.assert_dtr) {
    try {
      setDtr(false);
    } catch (const std::exception &) {
      // Closing the file descriptor is still required if the device vanished.
    }
  }
  static_cast<void>(::close(file_descriptor_));
  file_descriptor_ = -1;
}

bool SerialTransport::isOpen() const noexcept
{
  return file_descriptor_ >= 0;
}

std::size_t SerialTransport::readSome(std::uint8_t * destination, std::size_t capacity)
{
  if (!isOpen()) {
    throw std::logic_error("read requested on a closed serial transport");
  }
  if (capacity != 0U && destination == nullptr) {
    throw std::invalid_argument("non-zero read capacity has a null destination");
  }
  if (capacity == 0U) {
    return 0U;
  }

  pollfd descriptor{file_descriptor_, POLLIN, 0};
  const int poll_result = ::poll(&descriptor, 1U, boundedTimeout(config_.read_timeout));
  if (poll_result < 0) {
    if (errno == EINTR) {
      return 0U;
    }
    throw systemError("poll read " + config_.device);
  }
  if (poll_result == 0) {
    return 0U;
  }
  if ((descriptor.revents & (POLLERR | POLLHUP | POLLNVAL)) != 0) {
    throw std::runtime_error("serial device disconnected while reading: " + config_.device);
  }

  const auto result = ::read(file_descriptor_, destination, capacity);
  if (result < 0) {
    if (errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR) {
      return 0U;
    }
    throw systemError("read " + config_.device);
  }
  if (result == 0) {
    throw std::runtime_error("serial device returned end-of-file: " + config_.device);
  }
  return static_cast<std::size_t>(result);
}

void SerialTransport::writeAll(const std::uint8_t * data, std::size_t size)
{
  if (!isOpen()) {
    throw std::logic_error("write requested on a closed serial transport");
  }
  if (size != 0U && data == nullptr) {
    throw std::invalid_argument("non-zero write size has a null source");
  }

  std::size_t offset = 0U;
  const auto deadline = std::chrono::steady_clock::now() + config_.write_timeout;
  bool first_attempt = true;
  while (offset < size) {
    const auto remaining = deadline - std::chrono::steady_clock::now();
    if (!first_attempt && remaining <= std::chrono::steady_clock::duration::zero()) {
      throw std::runtime_error("serial write timed out: " + config_.device);
    }
    first_attempt = false;
    const auto timeout = remaining > std::chrono::steady_clock::duration::zero() ?
      std::chrono::ceil<std::chrono::milliseconds>(remaining) : std::chrono::milliseconds(0);
    pollfd descriptor{file_descriptor_, POLLOUT, 0};
    const int poll_result = ::poll(&descriptor, 1U, boundedTimeout(timeout));
    if (poll_result < 0) {
      if (errno == EINTR) {
        continue;
      }
      throw systemError("poll write " + config_.device);
    }
    if (poll_result == 0) {
      throw std::runtime_error("serial write timed out: " + config_.device);
    }
    if ((descriptor.revents & (POLLERR | POLLHUP | POLLNVAL)) != 0) {
      throw std::runtime_error("serial device disconnected while writing: " + config_.device);
    }

    const auto result = ::write(file_descriptor_, data + offset, size - offset);
    if (result < 0) {
      if (errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR) {
        continue;
      }
      throw systemError("write " + config_.device);
    }
    if (result == 0) {
      throw std::runtime_error("serial write made no progress: " + config_.device);
    }
    offset += static_cast<std::size_t>(result);
  }
}

void SerialTransport::setDtr(bool asserted)
{
  int modem_bit = TIOCM_DTR;
  if (::ioctl(file_descriptor_, asserted ? TIOCMBIS : TIOCMBIC, &modem_bit) != 0) {
    throw systemError(std::string(asserted ? "assert" : "deassert") + " DTR " + config_.device);
  }
}

}  // namespace rosdemo_base
