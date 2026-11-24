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
#include <time.h>
#include <thread>
#include <vector>

namespace rosdemo_base
{

// Last stage entered by the telemetry worker. This is an observational hint:
// a thread may be descheduled at any point and stage changes can race sampling.
class TelemetryStageTracker
{
public:
  enum class Stage {
    kIdle, kEvent, kStatus, kWheel, kWheelCapture, kJointPublish,
    kOdometry, kOdometryPublish, kTfPublish, kBattery, kBatteryPublish,
    kImu, kRawCapture, kImuPublish, kJointPrepare, kImuPrepare
  };
  class Scope
  {
  public:
    explicit Scope(TelemetryStageTracker & tracker) noexcept : tracker_(tracker)
    {tracker_.set(Stage::kEvent);}
    ~Scope() {tracker_.set(Stage::kIdle);}
    Scope(const Scope &) = delete;
    Scope & operator=(const Scope &) = delete;
  private:
    TelemetryStageTracker & tracker_;
  };
  void set(Stage stage) noexcept {stage_.store(stage, std::memory_order_relaxed);}
  Stage read() const noexcept {return stage_.load(std::memory_order_relaxed);}
private:
  std::atomic<Stage> stage_{Stage::kIdle};
};

// One producer (serial worker), one consumer. The consumer never holds a
// producer mutex while executing a potentially blocking ROS/DDS operation.
// Failure is sticky: callers must inhibit motion rather than silently drop data.
class OutputWorkQueue
{
public:
  using Clock = std::chrono::steady_clock;
  using Job = std::function<void ()>;
  enum class Failure {kNone, kFull, kJobException, kStalled};
  enum class JobKind {kUnspecified, kTelemetry, kSessionReport};

  // Diagnostic observation only. It is not a safety decision or proof that
  // a particular DDS call caused a stall. A racing transition is unavailable.
  struct Snapshot
  {
    bool available{false};
    JobKind kind{JobKind::kUnspecified};
    double queue_wait_ms{0.0};
    double running_ms{0.0};
    bool worker_cpu_available{false};
    double worker_cpu_ms{0.0};
    std::size_t pending{0};
  };

  explicit OutputWorkQueue(std::size_t capacity);
  ~OutputWorkQueue();
  OutputWorkQueue(const OutputWorkQueue &) = delete;
  OutputWorkQueue & operator=(const OutputWorkQueue &) = delete;

  bool tryPush(
    Job job, Clock::time_point queued_at = Clock::now(),
    JobKind kind = JobKind::kUnspecified);
  Failure failure() const noexcept;
  Failure checkDeadline(Clock::time_point now, Clock::duration maximum_age) noexcept;
  Snapshot snapshot(Clock::time_point now) const noexcept;
  // Stop/discard pending output, then join the in-flight call. The serial
  // owner must send STOP/close the transport before waiting here.
  void stop();

private:
  struct Item {Job job; Clock::time_point queued_at; JobKind kind;};
  void run() noexcept;
  void fail(Failure reason) noexcept;
  std::vector<Item> items_;
  std::atomic<std::size_t> read_{0};
  std::atomic<std::size_t> write_{0};
  std::atomic<bool> stopping_{false};
  std::atomic<Failure> failure_{Failure::kNone};
  std::atomic<std::int64_t> active_queued_ticks_{0};
  std::atomic<std::int64_t> active_started_ticks_{0};
  std::atomic<std::int64_t> active_cpu_started_ns_{-1};
  std::atomic<JobKind> active_kind_{JobKind::kUnspecified};
  std::atomic<std::uint64_t> active_generation_{0};
  std::atomic<bool> active_{false};
  std::thread thread_;
  clockid_t worker_cpu_clock_{};
  std::atomic<bool> worker_cpu_clock_valid_{false};
};

}  // namespace rosdemo_base
#endif  // ROSDEMO_BASE__OUTPUT_WORK_QUEUE_HPP_
