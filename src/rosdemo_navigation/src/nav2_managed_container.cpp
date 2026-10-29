// Copyright 2026 Yang
// SPDX-License-Identifier: Apache-2.0
// Humble Nav2 component lifetime belongs to this dedicated process. Close the
// lifecycle and ROS context cooperatively, then let the OS release component
// memory. Do not unload third-party plugin libraries during C++ destruction.
#include <chrono>
#include <csignal>
#include <cstdio>
#include <cstdlib>
#include <memory>
#include <thread>

#include "nav2_msgs/srv/manage_lifecycle_nodes.hpp"
#include "rclcpp/rclcpp.hpp"
#include "rclcpp_components/component_manager_isolated.hpp"

using namespace std::chrono_literals;
namespace
{
volatile std::sig_atomic_t stop_requested = 0;
void request_stop(int signal) {stop_requested = signal;}
}  // namespace

int main(int argc, char ** argv)
{
  rclcpp::init(argc, argv, rclcpp::InitOptions(), rclcpp::SignalHandlerOptions::None);
  std::signal(SIGINT, request_stop);
  std::signal(SIGTERM, request_stop);
  auto executor = std::make_shared<rclcpp::executors::SingleThreadedExecutor>();
  auto container = std::make_shared<rclcpp_components::ComponentManagerIsolated<>>(executor);
  auto control = std::make_shared<rclcpp::Node>(
    "nav2_shutdown_controller", rclcpp::NodeOptions().use_global_arguments(false));
  using Manage = nav2_msgs::srv::ManageLifecycleNodes;
  auto manager = control->create_client<Manage>("/lifecycle_manager_navigation/manage_nodes");
  executor->add_node(container);
  executor->add_node(control);
  while (rclcpp::ok() && !stop_requested) {executor->spin_once(100ms);}

  // Cleanup has a finite deadline even if a third-party callback blocks. This
  // process owns no maps/recordings; their writers live in separate processes.
  std::thread([]() {
    std::this_thread::sleep_for(12s);
    std::fprintf(stderr, "NAV2_SHUTDOWN_DEADLINE: exit 124; no motion recovery\n");
    std::fflush(stderr);
    std::_Exit(124);
  }).detach();
  int code = 0;
  try {
    if (rclcpp::ok() && manager->service_is_ready()) {
      auto request = std::make_shared<Manage::Request>();
      request->command = Manage::Request::SHUTDOWN;
      RCLCPP_INFO(control->get_logger(), "NAV2_ORDERLY_SHUTDOWN: sending ONE lifecycle shutdown");
      auto future = manager->async_send_request(request);
      if (executor->spin_until_future_complete(future, 6s) != rclcpp::FutureReturnCode::SUCCESS ||
        !future.get()->success)
      {
        RCLCPP_ERROR(control->get_logger(), "Lifecycle shutdown not acknowledged; bounded cleanup");
        code = 2;
      } else {
        RCLCPP_INFO(control->get_logger(), "NAV2_LIFECYCLE_SHUTDOWN_ACKNOWLEDGED");
      }
    } else {
      code = 2;  // Never report a successful shutdown without acknowledgement.
    }
    // Disables bonds, deactivates outputs, cleans plugins and finalizes all
    // managed nodes BEFORE shutting down context. Keep components alive while
    // their registered pre-shutdown callbacks execute.
    rclcpp::shutdown();
  } catch (const std::exception & error) {
    std::fprintf(stderr, "NAV2_SHUTDOWN_ERROR: %s\n", error.what());
    code = 2;
  }
  // Deliberate process-scoped release: no C++ component destructors/dlclose.
  // Their Humble teardown hung with the stock isolated manager and crashed
  // after replacing its thread join. Lifecycle cleanup above is still required
  // and failures stay nonzero. This is not a SIGKILL or an automatic respawn.
  std::fprintf(stdout, "NAV2_COMPONENT_DESTRUCTION_DEFERRED_TO_PROCESS_EXIT\n");
  std::fprintf(stdout, "NAV2_ORDERLY_PROCESS_EXIT code=%d\n", code);
  std::fflush(nullptr);
  std::_Exit(code);
}
