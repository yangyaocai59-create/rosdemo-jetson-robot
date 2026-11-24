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

#include <atomic>
#include <chrono>
#include <future>
#include <pthread.h>
#include <stdexcept>
#include <string>
#include <thread>
#include <vector>

#include "rosdemo_base/output_work_queue.hpp"

namespace
{
using namespace std::chrono_literals;
using rosdemo_base::OutputWorkQueue;
using Failure = OutputWorkQueue::Failure;

struct ReleaseGuard
{
  std::promise<void> & promise;
  bool released{false};
  void release() {if (!released) {promise.set_value(); released = true;}}
  ~ReleaseGuard() {release();}
};

TEST(OutputWorkQueue, BlockedPublisherDoesNotBlockProducerOrReorderEvents)
{
  std::promise<void> entered, release, complete;
  auto entered_future = entered.get_future();
  auto release_future = release.get_future().share();
  auto complete_future = complete.get_future();
  std::vector<int> received;
  OutputWorkQueue queue(1024);
  ReleaseGuard guard{release};
  ASSERT_TRUE(queue.tryPush([&]() {entered.set_value(); release_future.wait();}));
  ASSERT_EQ(entered_future.wait_for(1s), std::future_status::ready);
  // A blocked consumer must not block serial-side submissions. ReleaseGuard
  // guarantees that even a failed expectation does not hang test teardown.
  const auto started = std::chrono::steady_clock::now();
  for (int value = 0; value < 1000; ++value) {
    ASSERT_TRUE(queue.tryPush([&, value]() {received.push_back(value);}));
  }
  ASSERT_TRUE(queue.tryPush([&]() {complete.set_value();}));
  EXPECT_LT(std::chrono::steady_clock::now() - started, 500ms);
  guard.release();
  ASSERT_EQ(complete_future.wait_for(1s), std::future_status::ready);
  queue.stop();
  ASSERT_EQ(received.size(), 1000U);
  for (int value = 0; value < 1000; ++value) {
    EXPECT_EQ(received[static_cast<std::size_t>(value)], value);
  }
}

TEST(OutputWorkQueue, FullQueueLatchesAndDoesNotSilentlyResume)
{
  std::promise<void> entered, release;
  auto entered_future = entered.get_future();
  auto release_future = release.get_future().share();
  std::atomic<int> pending_calls{0};
  OutputWorkQueue queue(2);
  ReleaseGuard guard{release};
  ASSERT_TRUE(queue.tryPush([&]() {entered.set_value(); release_future.wait();}));
  ASSERT_EQ(entered_future.wait_for(1s), std::future_status::ready);
  ASSERT_TRUE(queue.tryPush([&]() {++pending_calls;}));
  ASSERT_TRUE(queue.tryPush([&]() {++pending_calls;}));
  EXPECT_FALSE(queue.tryPush([]() {}));
  EXPECT_EQ(queue.failure(), Failure::kFull);
  guard.release();
  queue.stop();
  EXPECT_FALSE(queue.tryPush([]() {}));
  EXPECT_EQ(pending_calls.load(), 0);
}

TEST(OutputWorkQueue, OutputAgeUsesExisting300msBoundAndLatches)
{
  std::promise<void> entered, release;
  auto entered_future = entered.get_future();
  auto release_future = release.get_future().share();
  OutputWorkQueue queue(4);
  ReleaseGuard guard{release};
  const auto epoch = OutputWorkQueue::Clock::time_point{} + 10s;
  ASSERT_TRUE(
    queue.tryPush(
      [&]() {entered.set_value(); release_future.wait();}, epoch));
  ASSERT_EQ(entered_future.wait_for(1s), std::future_status::ready);
  EXPECT_EQ(queue.checkDeadline(epoch + 299ms, 300ms), Failure::kNone);
  EXPECT_EQ(queue.checkDeadline(epoch + 300ms, 300ms), Failure::kStalled);
  guard.release();
  queue.stop();
  EXPECT_EQ(queue.failure(), Failure::kStalled);
  EXPECT_FALSE(queue.tryPush([]() {}));
}

TEST(OutputWorkQueue, DiagnosticSnapshotSeparatesQueueWaitAndExecution)
{
  std::promise<void> entered, release;
  auto entered_future = entered.get_future();
  auto release_future = release.get_future().share();
  OutputWorkQueue queue(4);
  ReleaseGuard guard{release};
  EXPECT_FALSE(queue.snapshot(OutputWorkQueue::Clock::now()).available);
  const auto queued = OutputWorkQueue::Clock::now() - 200ms;
  ASSERT_TRUE(queue.tryPush(
      [&]() {entered.set_value(); release_future.wait();}, queued,
      OutputWorkQueue::JobKind::kTelemetry));
  ASSERT_EQ(entered_future.wait_for(1s), std::future_status::ready);
  ASSERT_TRUE(queue.tryPush([]() {}));
  const auto observation = queue.snapshot(OutputWorkQueue::Clock::now());
  ASSERT_TRUE(observation.available);
  EXPECT_EQ(observation.kind, OutputWorkQueue::JobKind::kTelemetry);
  EXPECT_GE(observation.queue_wait_ms, 200.0);
  EXPECT_GE(observation.running_ms, 0.0);
  EXPECT_EQ(observation.pending, 1U);
  // Diagnostic inspection neither trips nor clears the original deadline.
  EXPECT_EQ(queue.failure(), Failure::kNone);
  EXPECT_EQ(queue.checkDeadline(queued + 300ms, 300ms), Failure::kStalled);
  guard.release();
  queue.stop();
  EXPECT_EQ(queue.failure(), Failure::kStalled);
}

TEST(OutputWorkQueue, TelemetryStageCanBeObservedWithoutBlockingWorker)
{
  using Tracker = rosdemo_base::TelemetryStageTracker;
  Tracker tracker;
  std::promise<void> entered, release;
  auto entered_future = entered.get_future();
  auto release_future = release.get_future().share();
  OutputWorkQueue queue(4);
  ReleaseGuard guard{release};
  EXPECT_EQ(tracker.read(), Tracker::Stage::kIdle);
  ASSERT_TRUE(queue.tryPush([&]() {
      Tracker::Scope scope(tracker);
      tracker.set(Tracker::Stage::kJointPublish);
      entered.set_value();
      release_future.wait();
    }, OutputWorkQueue::Clock::now(), OutputWorkQueue::JobKind::kTelemetry));
  ASSERT_EQ(entered_future.wait_for(1s), std::future_status::ready);
  EXPECT_EQ(tracker.read(), Tracker::Stage::kJointPublish);
  EXPECT_TRUE(queue.snapshot(OutputWorkQueue::Clock::now()).available);
  guard.release();
  queue.stop();
  EXPECT_EQ(tracker.read(), Tracker::Stage::kIdle);
}

TEST(OutputWorkQueue, SnapshotSeparatesBlockedWallTimeAndWorkerCpuTime)
{
  std::promise<void> entered, release;
  auto entered_future = entered.get_future();
  auto release_future = release.get_future().share();
  OutputWorkQueue queue(4);
  ReleaseGuard guard{release};
  ASSERT_TRUE(queue.tryPush([&]() {entered.set_value(); release_future.wait();}));
  ASSERT_EQ(entered_future.wait_for(1s), std::future_status::ready);
  std::this_thread::sleep_for(50ms);
  const auto sample = queue.snapshot(OutputWorkQueue::Clock::now());
  ASSERT_TRUE(sample.available);
  ASSERT_TRUE(sample.worker_cpu_available);
  EXPECT_GE(sample.running_ms, 40.0);
  EXPECT_GE(sample.worker_cpu_ms, 0.0);
  EXPECT_LT(sample.worker_cpu_ms, sample.running_ms);
  EXPECT_EQ(queue.failure(), Failure::kNone);
  guard.release();
  queue.stop();
}

TEST(OutputWorkQueue, WorkerHasStableDiagnosticThreadName)
{
  std::promise<std::string> name;
  auto value = name.get_future();
  OutputWorkQueue queue(4);
  ASSERT_TRUE(queue.tryPush([&]() {
      char text[16]{};
      if (pthread_getname_np(pthread_self(), text, sizeof(text)) == 0) {
        name.set_value(text);
      } else {
        name.set_value("");
      }
    }));
  ASSERT_EQ(value.wait_for(1s), std::future_status::ready);
  EXPECT_EQ(value.get(), "ros_output");
  queue.stop();
}

TEST(OutputWorkQueue, TelemetryStageClearsOnException)
{
  using Tracker = rosdemo_base::TelemetryStageTracker;
  Tracker tracker;
  try {
    Tracker::Scope scope(tracker);
    tracker.set(Tracker::Stage::kImuPrepare);
    EXPECT_EQ(tracker.read(), Tracker::Stage::kImuPrepare);
    throw std::runtime_error("simulated publish error");
  } catch (const std::runtime_error &) {}
  EXPECT_EQ(tracker.read(), Tracker::Stage::kIdle);
}

TEST(OutputWorkQueue, PublisherExceptionLatchesInsteadOfKillingIoWorker)
{
  OutputWorkQueue queue(4);
  ASSERT_TRUE(queue.tryPush([]() {throw std::runtime_error("DDS failure");}));
  const auto deadline = std::chrono::steady_clock::now() + 1s;
  while (queue.failure() == Failure::kNone && std::chrono::steady_clock::now() < deadline) {
    std::this_thread::sleep_for(1ms);
  }
  EXPECT_EQ(queue.failure(), Failure::kJobException);
  EXPECT_FALSE(queue.tryPush([]() {}));
}

TEST(OutputWorkQueue, StopWaitsForInflightJobAndDiscardsPendingOutput)
{
  std::promise<void> entered, release;
  auto entered_future = entered.get_future();
  auto release_future = release.get_future().share();
  std::atomic<int> pending_calls{0};
  OutputWorkQueue queue(4);
  ReleaseGuard guard{release};
  ASSERT_TRUE(queue.tryPush([&]() {entered.set_value(); release_future.wait();}));
  ASSERT_EQ(entered_future.wait_for(1s), std::future_status::ready);
  ASSERT_TRUE(queue.tryPush([&]() {++pending_calls;}));
  auto stopped = std::async(std::launch::async, [&]() {queue.stop();});
  EXPECT_EQ(stopped.wait_for(20ms), std::future_status::timeout);
  guard.release();
  ASSERT_EQ(stopped.wait_for(1s), std::future_status::ready);
  EXPECT_EQ(pending_calls.load(), 0);
  queue.stop();
}

TEST(OutputWorkQueue, RejectsInvalidCapacityAndEmptyJobs)
{
  EXPECT_THROW(OutputWorkQueue(0), std::invalid_argument);
  EXPECT_THROW(OutputWorkQueue(4097), std::invalid_argument);
  OutputWorkQueue queue(4);
  EXPECT_THROW(queue.tryPush({}), std::invalid_argument);
}
}  // namespace
