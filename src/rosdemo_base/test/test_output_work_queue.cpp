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
#include <stdexcept>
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
