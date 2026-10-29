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

#include "rosdemo_base/output_work_queue.hpp"

#include <stdexcept>
#include <utility>

namespace rosdemo_base
{
namespace
{
std::size_t checkedSlots(std::size_t capacity)
{
  if (capacity == 0U || capacity > 4096U) {
    throw std::invalid_argument("ROS output capacity must be in 1..4096");
  }
  return capacity + 1U;
}
}  // namespace

OutputWorkQueue::OutputWorkQueue(std::size_t capacity)
: items_(checkedSlots(capacity)), thread_(&OutputWorkQueue::run, this) {}

OutputWorkQueue::~OutputWorkQueue() {stop();}

void OutputWorkQueue::fail(Failure reason) noexcept
{
  auto expected = Failure::kNone;
  failure_.compare_exchange_strong(expected, reason, std::memory_order_acq_rel);
}

OutputWorkQueue::Failure OutputWorkQueue::failure() const noexcept
{
  return failure_.load(std::memory_order_acquire);
}

bool OutputWorkQueue::tryPush(Job job, Clock::time_point queued_at)
{
  if (!job) {throw std::invalid_argument("empty ROS output job");}
  if (stopping_.load(std::memory_order_acquire) || failure() != Failure::kNone) {
    return false;
  }
  const auto write = write_.load(std::memory_order_relaxed);
  const auto next = (write + 1U) % items_.size();
  if (next == read_.load(std::memory_order_acquire)) {
    fail(Failure::kFull);
    return false;
  }
  items_[write] = Item{std::move(job), queued_at};
  write_.store(next, std::memory_order_release);
  return true;
}

OutputWorkQueue::Failure OutputWorkQueue::checkDeadline(
  Clock::time_point now, Clock::duration maximum_age) noexcept
{
  if (active_.load(std::memory_order_acquire)) {
    const Clock::time_point queued_at{Clock::duration{
        active_queued_ticks_.load(std::memory_order_relaxed)}};
    if (now - queued_at >= maximum_age) {fail(Failure::kStalled);}
  }
  return failure();
}

void OutputWorkQueue::run() noexcept
{
  while (!stopping_.load(std::memory_order_acquire) && failure() == Failure::kNone) {
    const auto read = read_.load(std::memory_order_relaxed);
    if (read == write_.load(std::memory_order_acquire)) {
      std::this_thread::sleep_for(std::chrono::milliseconds(1));
      continue;
    }
    auto item = std::move(items_[read]);
    active_queued_ticks_.store(
      item.queued_at.time_since_epoch().count(),
      std::memory_order_relaxed);
    active_.store(true, std::memory_order_release);
    read_.store((read + 1U) % items_.size(), std::memory_order_release);
    try {
      if (!stopping_.load(std::memory_order_acquire) && failure() == Failure::kNone) {
        item.job();
      }
    } catch (...) {
      fail(Failure::kJobException);
    }
    active_.store(false, std::memory_order_release);
  }
}

void OutputWorkQueue::stop()
{
  stopping_.store(true, std::memory_order_release);
  if (thread_.joinable()) {thread_.join();}
}

}  // namespace rosdemo_base
