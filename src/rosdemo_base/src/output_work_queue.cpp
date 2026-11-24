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
#include <pthread.h>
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
: items_(checkedSlots(capacity)), thread_(&OutputWorkQueue::run, this)
{
  clockid_t clock{};
  if (pthread_getcpuclockid(thread_.native_handle(), &clock) == 0) {
    worker_cpu_clock_ = clock;
    worker_cpu_clock_valid_.store(true, std::memory_order_release);
  }
}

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

bool OutputWorkQueue::tryPush(Job job, Clock::time_point queued_at, JobKind kind)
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
  items_[write] = Item{std::move(job), queued_at, kind};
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

OutputWorkQueue::Snapshot OutputWorkQueue::snapshot(Clock::time_point now) const noexcept
{
  // Bounded, nonblocking observation: never make STOP wait for the consumer.
  for (int attempt = 0; attempt < 3; ++attempt) {
    const auto before = active_generation_.load();
    if ((before & 1U) != 0U) {continue;}
    const bool active = active_.load();
    const auto queued = active_queued_ticks_.load();
    const auto started = active_started_ticks_.load();
    const auto cpu_started = active_cpu_started_ns_.load();
    const auto kind = active_kind_.load();
    const auto read = read_.load();
    const auto write = write_.load();
    timespec cpu_time{};
    const bool cpu_available = worker_cpu_clock_valid_.load(std::memory_order_acquire) &&
      cpu_started >= 0 && clock_gettime(worker_cpu_clock_, &cpu_time) == 0;
    const auto after = active_generation_.load();
    if (before != after || (after & 1U) != 0U) {continue;}
    if (!active) {return {};}
    const Clock::time_point queued_at{Clock::duration{queued}};
    const Clock::time_point started_at{Clock::duration{started}};
    if (started_at < queued_at || now < started_at) {return {};}
    Snapshot result;
    result.available = true;
    result.kind = kind;
    result.queue_wait_ms = std::chrono::duration<double, std::milli>(started_at - queued_at).count();
    result.running_ms = std::chrono::duration<double, std::milli>(now - started_at).count();
    if (cpu_available) {
      const auto cpu_now = static_cast<std::int64_t>(cpu_time.tv_sec) * 1000000000LL +
        static_cast<std::int64_t>(cpu_time.tv_nsec);
      if (cpu_now >= cpu_started) {
        result.worker_cpu_available = true;
        result.worker_cpu_ms = static_cast<double>(cpu_now - cpu_started) / 1000000.0;
      }
    }
    result.pending = (write + items_.size() - read) % items_.size();
    return result;
  }
  return {};
}

void OutputWorkQueue::run() noexcept
{
  // Diagnostic label only; failure to set it never changes the safety path.
  static_cast<void>(pthread_setname_np(pthread_self(), "ros_output"));
  while (!stopping_.load(std::memory_order_acquire) && failure() == Failure::kNone) {
    const auto read = read_.load(std::memory_order_relaxed);
    if (read == write_.load(std::memory_order_acquire)) {
      std::this_thread::sleep_for(std::chrono::milliseconds(1));
      continue;
    }
    auto item = std::move(items_[read]);
    active_generation_.fetch_add(1);
    active_queued_ticks_.store(
      item.queued_at.time_since_epoch().count(),
      std::memory_order_relaxed);
    active_started_ticks_.store(Clock::now().time_since_epoch().count());
    timespec cpu_start{};
    const auto cpu_start_ns = clock_gettime(CLOCK_THREAD_CPUTIME_ID, &cpu_start) == 0 ?
      static_cast<std::int64_t>(cpu_start.tv_sec) * 1000000000LL +
      static_cast<std::int64_t>(cpu_start.tv_nsec) : -1;
    active_cpu_started_ns_.store(cpu_start_ns);
    active_kind_.store(item.kind);
    active_.store(true, std::memory_order_release);
    active_generation_.fetch_add(1);
    read_.store((read + 1U) % items_.size(), std::memory_order_release);
    try {
      if (!stopping_.load(std::memory_order_acquire) && failure() == Failure::kNone) {
        item.job();
      }
    } catch (...) {
      fail(Failure::kJobException);
    }
    active_generation_.fetch_add(1);
    active_.store(false, std::memory_order_release);
    active_generation_.fetch_add(1);
  }
}

void OutputWorkQueue::stop()
{
  stopping_.store(true, std::memory_order_release);
  if (thread_.joinable()) {thread_.join();}
}

}  // namespace rosdemo_base
