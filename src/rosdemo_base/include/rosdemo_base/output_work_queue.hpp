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

#ifndef ROSDEMO_BASE__OUTPUT_WORK_QUEUE_HPP_
#define ROSDEMO_BASE__OUTPUT_WORK_QUEUE_HPP_

#include <atomic>
#include <chrono>
#include <cstddef>
#include <cstdint>
#include <functional>
#include <thread>
#include <vector>

namespace rosdemo_base
{

// One producer (serial worker), one consumer. The consumer never holds a
// producer mutex while executing a potentially blocking ROS/DDS operation.
// Failure is sticky: callers must inhibit motion rather than silently drop data.
class OutputWorkQueue
{
public:
  using Clock = std::chrono::steady_clock;
  using Job = std::function<void ()>;
  enum class Failure {kNone, kFull, kJobException, kStalled};

  explicit OutputWorkQueue(std::size_t capacity);
  ~OutputWorkQueue();
  OutputWorkQueue(const OutputWorkQueue &) = delete;
  OutputWorkQueue & operator=(const OutputWorkQueue &) = delete;

  bool tryPush(Job job, Clock::time_point queued_at = Clock::now());
  Failure failure() const noexcept;
  Failure checkDeadline(Clock::time_point now, Clock::duration maximum_age) noexcept;
  // Stop/discard pending output, then join the in-flight call. The serial
  // owner must send STOP/close the transport before waiting here.
  void stop();

private:
  struct Item {Job job; Clock::time_point queued_at;};
  void run() noexcept;
  void fail(Failure reason) noexcept;
  std::vector<Item> items_;
  std::atomic<std::size_t> read_{0};
  std::atomic<std::size_t> write_{0};
  std::atomic<bool> stopping_{false};
  std::atomic<Failure> failure_{Failure::kNone};
  std::atomic<std::int64_t> active_queued_ticks_{0};
  std::atomic<bool> active_{false};
  std::thread thread_;
};

}  // namespace rosdemo_base
#endif  // ROSDEMO_BASE__OUTPUT_WORK_QUEUE_HPP_
