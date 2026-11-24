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

#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <cinttypes>
#include <cmath>
#include <condition_variable>
#include <cstdint>
#include <exception>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <limits>
#include <memory>
#include <mutex>
#include <optional>
#include <set>
#include <stdexcept>
#include <string>
#include <thread>
#include <utility>
#include <vector>

#include <rclcpp/rclcpp.hpp>
#include <rclcpp_lifecycle/lifecycle_node.hpp>
#include <geometry_msgs/msg/twist.hpp>
#include <std_srvs/srv/trigger.hpp>
#include "tf2_ros/transform_broadcaster.h"

#include "rosdemo_base/fault_recovery.hpp"
#include "rosdemo_base/imu_calibration.hpp"
#include "rosdemo_base/odometry.hpp"
#include "rosdemo_base/output_work_queue.hpp"
#include "rosdemo_base/read_only_session.hpp"
#include "rosdemo_base/ros_messages.hpp"
#include "rosdemo_base/serial_transport.hpp"
#include "rosdemo_base/velocity_command.hpp"

namespace rosdemo_base
{

class BaseDriverNode : public rclcpp_lifecycle::LifecycleNode
{
public:
  using CallbackReturn = rclcpp_lifecycle::node_interfaces::LifecycleNodeInterface::CallbackReturn;

  explicit BaseDriverNode(const rclcpp::NodeOptions & options)
  : rclcpp_lifecycle::LifecycleNode("rosdemo_base_driver", options)
  {
    declare_parameter<std::string>("transport.device", "");
    declare_parameter<std::int64_t>("transport.baud_rate", 115200);
    declare_parameter<std::int64_t>("transport.read_timeout_ms", 20);
    declare_parameter<std::int64_t>("transport.write_timeout_ms", 200);
    declare_parameter<std::int64_t>("transport.reconnect_period_ms", 1000);
    declare_parameter<bool>("transport.assert_dtr", true);
    declare_parameter<std::int64_t>("protocol.keepalive_period_ms", 800);
    declare_parameter<std::int64_t>("protocol.reply_timeout_ms", 500);
    declare_parameter<std::int64_t>("protocol.report_period_ms", 1000);
    declare_parameter<std::int64_t>("command.send_period_ms", 50);
    declare_parameter<std::int64_t>("command.timeout_ms", 200);
    declare_parameter<std::int64_t>("command.status_timeout_ms", 300);
    declare_parameter<std::int64_t>("command.fault_clear_timeout_ms", 1500);
    declare_parameter<bool>("command.require_calibrated_imu", false);
    declare_parameter<std::int64_t>("imu.calibration_timeout_ms", 8000);
    declare_parameter<std::int64_t>("imu.stream_mode", 2);
    declare_parameter<std::string>("imu.raw_capture_path", "");
    declare_parameter<std::string>("wheel.raw_capture_path", "");
    declare_parameter<double>("command.max_linear_x_m_s", 0.20);
    declare_parameter<double>("command.max_angular_z_rad_s", 1.50);
    declare_parameter<double>("wheels.counts_per_revolution", 1560.0);
    declare_parameter<std::vector<std::string>>(
      "wheels.joint_names",
      {"left_front_wheel_joint", "left_rear_wheel_joint",
        "right_front_wheel_joint", "right_rear_wheel_joint"});
    declare_parameter<std::string>("frames.imu", "imu_link");
    declare_parameter<std::vector<double>>(
      "imu.angular_velocity_covariance_diagonal",
      std::vector<double>{4.0e-6, 4.0e-6, 4.0e-6});
    declare_parameter<std::vector<double>>(
      "imu.linear_acceleration_covariance_diagonal",
      std::vector<double>{1.0e-2, 1.0e-2, 1.0e-2});
    declare_parameter<std::string>("frames.battery", "base_link");
    declare_parameter<std::string>("frames.odom", "odom");
    declare_parameter<std::string>("frames.base_footprint", "base_footprint");
    declare_parameter<std::string>("battery.location", "motor_bus_after_dc_dc");
    declare_parameter<double>("geometry.wheel_diameter_m", 0.065);
    declare_parameter<double>("geometry.track_width_m", 0.395);
    declare_parameter<std::vector<double>>(
      "odometry.pose_covariance_diagonal",
      std::vector<double>{2.5e-3, 2.5e-3, 7.6e-3});
    declare_parameter<std::vector<double>>(
      "odometry.twist_covariance_diagonal",
      std::vector<double>{1.0e-4, 4.0e-4, 2.5e-3});
    declare_parameter<bool>("publish_tf", false);
  }

  ~BaseDriverNode() override
  {
    stopWorker();
  }

private:
  CallbackReturn on_configure(const rclcpp_lifecycle::State &) override
  {
    try {
      SerialConfig serial_config;
      serial_config.device = get_parameter("transport.device").as_string();
      serial_config.baud_rate = checkedUnsignedParameter("transport.baud_rate", 115200, 115200);
      serial_config.read_timeout = std::chrono::milliseconds(
        checkedUnsignedParameter("transport.read_timeout_ms", 1, 50));
      serial_config.write_timeout = std::chrono::milliseconds(
        checkedUnsignedParameter("transport.write_timeout_ms", 1, 5000));
      serial_config.assert_dtr = get_parameter("transport.assert_dtr").as_bool();
      if (serial_config.device.empty()) {
        throw std::invalid_argument(
                "transport.device is required; use a stable /dev/serial/by-id path when available");
      }

      reconnect_period_ = std::chrono::milliseconds(
        checkedUnsignedParameter("transport.reconnect_period_ms", 50, 60000));
      keepalive_period_ = std::chrono::milliseconds(
        checkedUnsignedParameter("protocol.keepalive_period_ms", 100, 1000));
      reply_timeout_ = std::chrono::milliseconds(
        checkedUnsignedParameter("protocol.reply_timeout_ms", 50, 5000));
      report_period_ = std::chrono::milliseconds(
        checkedUnsignedParameter("protocol.report_period_ms", 200, 60000));

      VelocityCommandConfig velocity_command_config;
      velocity_command_config.send_period = std::chrono::milliseconds(
        checkedUnsignedParameter("command.send_period_ms", 10, 50));
      velocity_command_config.timeout = std::chrono::milliseconds(
        checkedUnsignedParameter("command.timeout_ms", 20, 249));
      status_timeout_ = std::chrono::milliseconds(
        checkedUnsignedParameter("command.status_timeout_ms", 200, 1000));
      fault_clear_timeout_ = std::chrono::milliseconds(
        checkedUnsignedParameter("command.fault_clear_timeout_ms", 500, 5000));
      require_calibrated_imu_ =
        get_parameter("command.require_calibrated_imu").as_bool();
      imu_calibration_timeout_ = std::chrono::milliseconds(
        checkedUnsignedParameter("imu.calibration_timeout_ms", 6000, 15000));
      imu_stream_ = static_cast<protocol_v1::ImuStream>(
        checkedUnsignedParameter("imu.stream_mode", 0, 2));
      const auto capture_path = get_parameter("imu.raw_capture_path").as_string();
      if (!capture_path.empty()) {
        if (std::filesystem::exists(capture_path)) {
          throw std::invalid_argument("imu.raw_capture_path must be a new file");
        }
        raw_capture_.open(capture_path);
        if (!raw_capture_) {
          throw std::invalid_argument("cannot open imu.raw_capture_path");
        }
        raw_capture_ << std::setprecision(17);
      }
      const auto wheel_capture_path = get_parameter("wheel.raw_capture_path").as_string();
      if (!wheel_capture_path.empty()) {
        if (std::filesystem::exists(wheel_capture_path)) {
          throw std::invalid_argument("wheel.raw_capture_path must be a new file");
        }
        wheel_capture_.open(wheel_capture_path);
        if (!wheel_capture_) {
          throw std::invalid_argument("cannot open wheel.raw_capture_path");
        }
      }
      velocity_command_config.max_linear_x_m_s =
        get_parameter("command.max_linear_x_m_s").as_double();
      velocity_command_config.max_angular_z_rad_s =
        get_parameter("command.max_angular_z_rad_s").as_double();
      if (serial_config.read_timeout > velocity_command_config.send_period) {
        throw std::invalid_argument(
                "transport.read_timeout_ms must not exceed command.send_period_ms");
      }
      auto velocity_command_gate =
        std::make_unique<VelocityCommandGate>(velocity_command_config);

      RosMessageConfig ros_message_config;
      ros_message_config.counts_per_wheel_revolution =
        get_parameter("wheels.counts_per_revolution").as_double();
      if (!std::isfinite(ros_message_config.counts_per_wheel_revolution) ||
        ros_message_config.counts_per_wheel_revolution <= 0.0)
      {
        throw std::invalid_argument("wheels.counts_per_revolution must be finite and positive");
      }
      const auto joint_names = get_parameter("wheels.joint_names").as_string_array();
      if (joint_names.size() != ros_message_config.wheel_joint_names.size()) {
        throw std::invalid_argument("wheels.joint_names must contain LF, LR, RF, RR names");
      }
      const std::set<std::string> unique_joint_names(joint_names.begin(), joint_names.end());
      if (unique_joint_names.size() != joint_names.size() ||
        unique_joint_names.find("") != unique_joint_names.end())
      {
        throw std::invalid_argument("wheels.joint_names must be nonempty and unique");
      }
      std::copy(
        joint_names.begin(), joint_names.end(), ros_message_config.wheel_joint_names.begin());
      ros_message_config.imu_frame_id = get_parameter("frames.imu").as_string();
      ros_message_config.imu_angular_velocity_covariance_diagonal =
        checkedCovarianceDiagonalParameter("imu.angular_velocity_covariance_diagonal");
      ros_message_config.imu_linear_acceleration_covariance_diagonal =
        checkedCovarianceDiagonalParameter("imu.linear_acceleration_covariance_diagonal");
      ros_message_config.battery_frame_id = get_parameter("frames.battery").as_string();
      ros_message_config.battery_location = get_parameter("battery.location").as_string();
      if (ros_message_config.imu_frame_id.empty() || ros_message_config.battery_frame_id.empty()) {
        throw std::invalid_argument("frames.imu and frames.battery must be nonempty");
      }

      OdometryConfig odometry_config;
      odometry_config.counts_per_wheel_revolution =
        ros_message_config.counts_per_wheel_revolution;
      odometry_config.wheel_diameter_m =
        get_parameter("geometry.wheel_diameter_m").as_double();
      odometry_config.track_width_m = get_parameter("geometry.track_width_m").as_double();
      odometry_config.pose_covariance_diagonal =
        checkedCovarianceDiagonalParameter("odometry.pose_covariance_diagonal");
      odometry_config.twist_covariance_diagonal =
        checkedCovarianceDiagonalParameter("odometry.twist_covariance_diagonal");
      odometry_config.odom_frame_id = get_parameter("frames.odom").as_string();
      odometry_config.base_footprint_frame_id =
        get_parameter("frames.base_footprint").as_string();
      // Construction validates all geometry and frame invariants.
      static_cast<void>(WheelOdometry(odometry_config));
      publish_tf_ = get_parameter("publish_tf").as_bool();

      // Construct once during configure so invalid transport settings fail here.
      static_cast<void>(SerialTransport(serial_config));
      serial_config_ = std::move(serial_config);
      ros_message_config_ = std::move(ros_message_config);
      odometry_config_ = std::move(odometry_config);
      velocity_command_gate_ = std::move(velocity_command_gate);
      joint_state_publisher_ = create_publisher<sensor_msgs::msg::JointState>(
        "joint_states", rclcpp::QoS(10).reliable());
      imu_publisher_ = create_publisher<sensor_msgs::msg::Imu>(
        "imu/data_raw", rclcpp::SensorDataQoS());
      battery_publisher_ = create_publisher<sensor_msgs::msg::BatteryState>(
        "battery_state", rclcpp::QoS(10).reliable());
      diagnostics_publisher_ = create_publisher<diagnostic_msgs::msg::DiagnosticArray>(
        "diagnostics", rclcpp::QoS(10).reliable());
      odometry_publisher_ = create_publisher<nav_msgs::msg::Odometry>(
        "odom", rclcpp::QoS(10).reliable());
      if (publish_tf_) {
        tf_broadcaster_ = std::make_unique<tf2_ros::TransformBroadcaster>(*this);
      }
      RCLCPP_INFO(
        get_logger(), "configured Stage R4 safety-control driver for %s",
        serial_config_->device.c_str());
      return CallbackReturn::SUCCESS;
    } catch (const std::exception & error) {
      RCLCPP_ERROR(get_logger(), "configuration rejected: %s", error.what());
      serial_config_.reset();
      ros_message_config_.reset();
      odometry_config_.reset();
      velocity_command_gate_.reset();
      resetPublishers();
      return CallbackReturn::FAILURE;
    }
  }

  CallbackReturn on_activate(const rclcpp_lifecycle::State &) override
  {
    if (!serial_config_ || !ros_message_config_ || !odometry_config_ ||
      !velocity_command_gate_ || !publishersReady())
    {
      RCLCPP_ERROR(get_logger(), "cannot activate before successful configuration");
      return CallbackReturn::FAILURE;
    }
    if (worker_running_.load()) {
      RCLCPP_ERROR(get_logger(), "driver worker is already active");
      return CallbackReturn::FAILURE;
    }
    velocity_command_gate_->beginSession();
    fault_clear_service_ = create_service<std_srvs::srv::Trigger>(
      "~/clear_fault",
      [this](
        const std_srvs::srv::Trigger::Request::SharedPtr request,
        std_srvs::srv::Trigger::Response::SharedPtr response)
      {
        handleClearFault(request, response);
      });
    imu_calibration_service_ = create_service<std_srvs::srv::Trigger>(
      "~/calibrate_imu",
      [this](
        const std_srvs::srv::Trigger::Request::SharedPtr request,
        std_srvs::srv::Trigger::Response::SharedPtr response)
      {
        handleImuCalibration(request, response);
      });
    cmd_vel_subscription_ = create_subscription<geometry_msgs::msg::Twist>(
      "cmd_vel", rclcpp::QoS(1).reliable(),
      [this](geometry_msgs::msg::Twist::ConstSharedPtr message) {
        receiveVelocityCommand(*message);
      });
    activatePublishers();
    worker_running_.store(true);
    worker_ = std::thread(&BaseDriverNode::workerMain, this);
    RCLCPP_INFO(
      get_logger(),
      "Stage R4 activated: /cmd_vel remains inhibited until a synchronized, safe IDLE "
      "session is established");
    return CallbackReturn::SUCCESS;
  }

  CallbackReturn on_deactivate(const rclcpp_lifecycle::State &) override
  {
    cmd_vel_subscription_.reset();
    fault_clear_service_.reset();
    imu_calibration_service_.reset();
    stopWorker();
    publishConnectionState(false, false, "driver inactive");
    deactivatePublishers();
    RCLCPP_INFO(get_logger(), "Stage R4 deactivated; safety STOP attempted and DTR closed");
    return CallbackReturn::SUCCESS;
  }

  CallbackReturn on_cleanup(const rclcpp_lifecycle::State &) override
  {
    stopWorker();
    deactivatePublishers();
    serial_config_.reset();
    ros_message_config_.reset();
    odometry_config_.reset();
    velocity_command_gate_.reset();
    raw_capture_.close();
    wheel_capture_.close();
    cmd_vel_subscription_.reset();
    fault_clear_service_.reset();
    imu_calibration_service_.reset();
    resetPublishers();
    return CallbackReturn::SUCCESS;
  }

  CallbackReturn on_shutdown(const rclcpp_lifecycle::State &) override
  {
    cmd_vel_subscription_.reset();
    fault_clear_service_.reset();
    imu_calibration_service_.reset();
    stopWorker();
    deactivatePublishers();
    return CallbackReturn::SUCCESS;
  }

  std::uint32_t checkedUnsignedParameter(
    const std::string & name,
    std::int64_t minimum,
    std::int64_t maximum) const
  {
    const auto value = get_parameter(name).as_int();
    if (value < minimum || value > maximum) {
      throw std::invalid_argument(
              name + " must be in " + std::to_string(minimum) + ".." +
              std::to_string(maximum));
    }
    return static_cast<std::uint32_t>(value);
  }

  std::array<double, 3> checkedCovarianceDiagonalParameter(
    const std::string & name) const
  {
    const auto values = get_parameter(name).as_double_array();
    if (values.size() != 3U || !std::all_of(
        values.begin(), values.end(),
        [](double value) {return std::isfinite(value) && value > 0.0;}))
    {
      throw std::invalid_argument(name + " must contain three finite positive variances");
    }
    return {values[0], values[1], values[2]};
  }

  static std::uint16_t initialSequence()
  {
    const auto ticks = std::chrono::steady_clock::now().time_since_epoch().count();
    return static_cast<std::uint16_t>(static_cast<std::uint64_t>(ticks) & 0xFFFFU);
  }

  void receiveVelocityCommand(const geometry_msgs::msg::Twist & message)
  {
    if (!velocity_command_gate_) {
      return;
    }
    const std::array<double, 6> components{
      message.linear.x, message.linear.y, message.linear.z,
      message.angular.x, message.angular.y, message.angular.z};
    if (!std::all_of(
        components.begin(), components.end(),
        [](double value) {return std::isfinite(value);}))
    {
      static_cast<void>(velocity_command_gate_->submit(
        std::numeric_limits<double>::quiet_NaN(), 0.0,
        VelocityCommandGate::Clock::now()));
      RCLCPP_ERROR_THROTTLE(
        get_logger(), *get_clock(), 1000,
        "rejected non-finite /cmd_vel and requested safety STOP");
      return;
    }

    const auto result = velocity_command_gate_->submit(
      message.linear.x, message.angular.z, VelocityCommandGate::Clock::now());
    if (result == VelocitySubmitResult::kNotReady) {
      RCLCPP_WARN_THROTTLE(
        get_logger(), *get_clock(), 2000,
        "ignoring /cmd_vel: motion gate is not ready; check preceding safety errors. "
        "A latched safety stop requires an explicit session restart");
    }
    if (message.linear.y != 0.0 || message.linear.z != 0.0 ||
      message.angular.x != 0.0 || message.angular.y != 0.0)
    {
      RCLCPP_WARN_THROTTLE(
        get_logger(), *get_clock(), 2000,
        "ignoring unsupported /cmd_vel components; only linear.x and angular.z are used");
    }
  }

  void handleClearFault(
    const std_srvs::srv::Trigger::Request::SharedPtr &,
    const std_srvs::srv::Trigger::Response::SharedPtr & response)
  {
    std::unique_lock<std::mutex> lock(fault_clear_mutex_);
    if (!worker_running_.load()) {
      response->success = false;
      response->message = "driver is not active";
      return;
    }
    bool expected = false;
    if (!exclusive_transaction_.compare_exchange_strong(expected, true)) {
      response->success = false;
      response->message = "another exclusive driver transaction is already active";
      return;
    }
    if (fault_clear_requested_ || fault_clear_in_progress_) {
      exclusive_transaction_.store(false);
      response->success = false;
      response->message = "another fault-clear transaction is already active";
      return;
    }
    if (!fault_clear_status_) {
      exclusive_transaction_.store(false);
      response->success = false;
      response->message = "no synchronized STATUS is available";
      return;
    }
    const auto eligibility = evaluateFaultClearEligibility(
      fault_clear_synchronized_, *fault_clear_status_);
    if (eligibility != FaultClearEligibility::kAllowed) {
      exclusive_transaction_.store(false);
      response->success = false;
      response->message = faultClearEligibilityMessage(eligibility);
      return;
    }

    fault_clear_requested_ = true;
    fault_clear_result_ready_ = false;
    fault_clear_result_message_.clear();
    wait_condition_.notify_all();
    const auto service_wait = fault_clear_timeout_ + std::chrono::milliseconds(250);
    const bool completed = fault_clear_condition_.wait_for(
      lock, service_wait,
      [this]() {return fault_clear_result_ready_ || !worker_running_.load();});
    if (!completed || !fault_clear_result_ready_) {
      response->success = false;
      response->message = "fault-clear service timed out; motion remains inhibited";
      return;
    }
    response->success = fault_clear_result_success_;
    response->message = fault_clear_result_message_;
    fault_clear_result_ready_ = false;
  }

  void handleImuCalibration(
    const std_srvs::srv::Trigger::Request::SharedPtr &,
    const std_srvs::srv::Trigger::Response::SharedPtr & response)
  {
    if (!worker_running_.load()) {
      response->success = false;
      response->message = "driver is not active";
      return;
    }
    bool expected = false;
    if (!exclusive_transaction_.compare_exchange_strong(expected, true)) {
      response->success = false;
      response->message = "another exclusive driver transaction is already active";
      return;
    }

    std::unique_lock<std::mutex> lock(imu_calibration_mutex_);
    if (imu_calibration_requested_ || imu_calibration_in_progress_) {
      exclusive_transaction_.store(false);
      response->success = false;
      response->message = "another IMU calibration transaction is already active";
      return;
    }
    const auto eligibility = evaluateImuCalibrationEligibility(
      imu_calibration_synchronized_, imu_calibration_status_, imu_calibration_imu_);
    if (eligibility != ImuCalibrationEligibility::kAllowed) {
      exclusive_transaction_.store(false);
      response->success = false;
      response->message = imuCalibrationEligibilityMessage(eligibility);
      return;
    }

    imu_calibration_requested_ = true;
    imu_calibration_result_ready_ = false;
    imu_calibration_result_message_.clear();
    wait_condition_.notify_all();
    const auto service_wait = imu_calibration_timeout_ + std::chrono::milliseconds(500);
    const bool completed = imu_calibration_condition_.wait_for(
      lock, service_wait,
      [this]() {return imu_calibration_result_ready_ || !worker_running_.load();});
    if (!completed || !imu_calibration_result_ready_) {
      response->success = false;
      response->message = "IMU calibration service timed out; motion remains inhibited";
      return;
    }
    response->success = imu_calibration_result_success_;
    response->message = imu_calibration_result_message_;
    imu_calibration_result_ready_ = false;
  }

  void workerMain()
  {
    std::uint16_t sequence = initialSequence();
    WheelOdometry odometry(*odometry_config_);
    while (worker_running_.load()) {
      updateFaultClearSnapshot(false, std::nullopt);
      updateImuCalibrationSnapshot(false, std::nullopt, std::nullopt);
      ReadOnlySession session;
      SerialTransport transport(*serial_config_);
      FaultClearTransaction fault_clear_transaction;
      ImuCalibrationTransaction imu_calibration_transaction;
      McuTimeMapper time_mapper;
      WheelJointStateMapper joint_state_mapper;
      odometry.beginNewSession();
      velocity_command_gate_->beginSession();
      std::optional<std::uint32_t> last_wheel_sample_time;
      std::optional<std::uint32_t> last_battery_sample_time;
      std::optional<std::uint32_t> last_imu_sample_time;
      // Declared after the mapping state so pending jobs are joined before
      // their captured references are destroyed on every exit path.
      std::unique_ptr<OutputWorkQueue> output_jobs;
      try {
        transport.open();
        output_jobs = std::make_unique<OutputWorkQueue>(128U);
        const auto synchronization_sequence = sequence++;
        const auto synchronization_frame = session.start(synchronization_sequence);
        writeFrame(transport, synchronization_frame);
        publishConnectionState(true, false, "waiting for matching GET_STATUS ACK");
        RCLCPP_INFO(
          get_logger(), "opened %s; waiting for matching GET_STATUS ACK",
          serial_config_->device.c_str());

        const auto handshake_started = std::chrono::steady_clock::now();
        const auto handshake_deadline = handshake_started + reply_timeout_;
        auto next_handshake_retry = handshake_started + std::chrono::milliseconds(200);
        auto next_keepalive = std::chrono::steady_clock::now() + keepalive_period_;
        auto next_report = std::chrono::steady_clock::now() + report_period_;
        auto previous_report_time = std::chrono::steady_clock::now();
        ReadOnlyCounters previous_counters;
        bool synchronization_reported = false;
        bool synchronization_stop_sent = false;
        bool command_session_ready = false;
        bool motion_inhibited = false;
        bool imu_stream_ready = imu_stream_ == protocol_v1::ImuStream::kLegacySi;
        std::optional<std::uint16_t> imu_stream_sequence;
        std::uint64_t observed_rejected_acks{};
        std::uint64_t observed_status_frames{};
        std::optional<std::chrono::steady_clock::time_point> last_status_reception;
        bool rebuild_after_transaction = false;
        bool output_failure_reported = false;

        while (worker_running_.load()) {
          std::array<std::uint8_t, 256> received{};
          const auto byte_count = transport.readSome(received.data(), received.size());
          if (byte_count != 0U) {
            const auto reception_time_ns = now().nanoseconds();
            const auto events = session.feed(received.data(), byte_count);
            for (const auto & event : events) {
              if (const auto * ack = std::get_if<AckEvent>(&event)) {
                fault_clear_transaction.observeAck(ack->sequence, ack->ack);
                imu_calibration_transaction.observeAck(ack->sequence, ack->ack);
                if (imu_stream_sequence && ack->sequence == *imu_stream_sequence &&
                  ack->ack.request_type == static_cast<std::uint8_t>(
                    protocol_v1::MessageType::kCmdSetImuStream))
                {
                  if (ack->ack.result != 0U) {
                    throw std::runtime_error(
                            "STM32 rejected requested IMU stream mode=" +
                            std::to_string(static_cast<unsigned>(imu_stream_)) +
                            " result=" + std::to_string(ack->ack.result));
                  }
                  imu_stream_ready = true;
                  RCLCPP_INFO(
                    get_logger(), "STM32 IMU stream mode %u accepted",
                    static_cast<unsigned>(imu_stream_));
                }
              } else if (const auto * imu = std::get_if<protocol_v1::ImuState>(&event)) {
                imu_calibration_transaction.observeImu(*imu);
              } else if (const auto * raw = std::get_if<protocol_v1::ImuRawV2>(&event)) {
                const auto state = protocol_v1::imuStateView(*raw);
                imu_calibration_transaction.observeImu(state);
              }
            }
            if (!events.empty() && output_jobs->failure() == OutputWorkQueue::Failure::kNone) {
              static_cast<void>(output_jobs->tryPush(
                [this, events, reception_time_ns, &time_mapper, &joint_state_mapper,
                &odometry, &last_wheel_sample_time, &last_battery_sample_time,
                &last_imu_sample_time]() {
                  publishTelemetryEvents(
                    events, time_mapper, joint_state_mapper, odometry, reception_time_ns,
                    last_wheel_sample_time, last_battery_sample_time, last_imu_sample_time);
                }, OutputWorkQueue::Clock::now(), OutputWorkQueue::JobKind::kTelemetry));
            }
          }

          const auto now = std::chrono::steady_clock::now();
          if (session.counters().status > observed_status_frames) {
            observed_status_frames = session.counters().status;
            last_status_reception = now;
          }
          if (!session.synchronized() && now >= next_handshake_retry) {
            writeFrame(transport, synchronization_frame);
            next_handshake_retry = now + std::chrono::milliseconds(200);
          }
          if (
            session.synchronized() && session.latestStatus() &&
            !synchronization_reported)
          {
            const auto & initial_status = session.latestStatus();
            const bool preserve_clearable_fault = initial_status &&
              evaluateFaultClearEligibility(true, *initial_status) ==
              FaultClearEligibility::kAllowed;
            if (preserve_clearable_fault) {
              RCLCPP_WARN(
                get_logger(),
                "USB CDC session synchronized in a stopped software FAULT; "
                "motion remains inhibited and STOP is withheld so explicit fault "
                "clear is possible");
            } else {
              writeFrame(transport, session.makeSafetyStop(sequence++));
              synchronization_stop_sent = true;
              RCLCPP_INFO(
                get_logger(),
                "USB CDC session synchronized; sent STOP and cleared all prior commands");
            }
            publishConnectionState(
              true, true, "USB CDC synchronized; motion awaiting a fresh cmd_vel");
            if (!imu_stream_sequence) {
              imu_stream_sequence = sequence++;
              writeFrame(transport, session.makeSetImuStream(*imu_stream_sequence, imu_stream_));
              RCLCPP_INFO(
                get_logger(), "requested STM32 IMU stream mode %u",
                static_cast<unsigned>(imu_stream_));
            }
            synchronization_reported = true;
          }
          if (!session.synchronized() && now >= handshake_deadline) {
            throw std::runtime_error("timed out waiting for matching GET_STATUS ACK");
          }

          if (const auto & status = session.latestStatus(); status && session.synchronized()) {
            updateFaultClearSnapshot(true, status);
            updateImuCalibrationSnapshot(true, status, session.latestImuState());
            fault_clear_transaction.observeStatus(*status);
            if (!statusAllowsMotion(*status) && !motion_inhibited) {
              const bool preserve_clearable_fault =
                evaluateFaultClearEligibility(true, *status) ==
                FaultClearEligibility::kAllowed;
              if (preserve_clearable_fault) {
                velocity_command_gate_->inhibitPreservingFault();
              } else {
                velocity_command_gate_->inhibit();
              }
              motion_inhibited = true;
              command_session_ready = false;
              RCLCPP_ERROR(
                get_logger(),
                "unsafe STM32 runtime status; motion inhibited for this USB session: "
                "t=%" PRIu32 " state=%s(%u) fault=%s(%u) controller_fault=%s(%u) "
                "stop=%s(%u) flags=0x%04X unsafe_flags=0x%04X missing_ready_flags=0x%04X "
                "requested=%" PRId16 "mm/s,%" PRId16 "mrad/s "
                "wheel_speed=[%" PRId16 ",%" PRId16 ",%" PRId16 ",%" PRId16 "]mm/s. "
                "Returning to IDLE does not release the host safety latch",
                status->uptime_ms,
                runtimeStateName(status->runtime_state), status->runtime_state,
                runtimeFaultName(status->runtime_fault), status->runtime_fault,
                controllerFaultName(status->controller_fault), status->controller_fault,
                stopReasonName(status->last_stop_reason), status->last_stop_reason,
                status->flags, static_cast<unsigned>(status->flags & 0x008EU),
                static_cast<unsigned>(0x0150U & ~status->flags),
                status->requested_linear_x_mm_s, status->requested_angular_z_mrad_s,
                status->wheel_speed_mm_s[0], status->wheel_speed_mm_s[1],
                status->wheel_speed_mm_s[2], status->wheel_speed_mm_s[3]);
            }
            if (
              !motion_inhibited && synchronization_stop_sent &&
              !command_session_ready && statusIsStopped(*status) &&
              imu_stream_ready &&
              (!require_calibrated_imu_ ||
              imuIsReadyWithCalibratedBias(session.latestImuState())))
            {
              velocity_command_gate_->markSessionReady();
              command_session_ready = true;
              RCLCPP_INFO(
                get_logger(),
                "motion gate ready; only a new cmd_vel received after this point can move");
            }
            if (
              require_calibrated_imu_ && command_session_ready &&
              !imuIsReadyWithCalibratedBias(session.latestImuState()))
            {
              velocity_command_gate_->inhibit();
              motion_inhibited = true;
              command_session_ready = false;
              RCLCPP_ERROR(
                get_logger(),
                "calibrated IMU became unavailable; motion inhibited for this USB session");
            }
          }

          if (takeImuCalibrationRequest()) {
            const auto eligibility = evaluateImuCalibrationEligibility(
              session.synchronized(), session.latestStatus(), session.latestImuState());
            if (eligibility != ImuCalibrationEligibility::kAllowed) {
              finishImuCalibration(false, imuCalibrationEligibilityMessage(eligibility));
              rebuild_after_transaction = true;
              break;
            } else {
              velocity_command_gate_->inhibit();
              motion_inhibited = true;
              command_session_ready = false;
              // Consume the pending gate STOP, then send one explicit STOP before
              // calibration. A later queued STOP would cancel firmware calibration.
              static_cast<void>(velocity_command_gate_->poll(now));
              writeFrame(transport, session.makeSafetyStop(sequence++));
              const auto calibration_sequence = sequence++;
              if (!imu_calibration_transaction.start(
                  calibration_sequence, now, imu_calibration_timeout_))
              {
                finishImuCalibration(false, "could not start IMU calibration transaction");
                rebuild_after_transaction = true;
                break;
              } else {
                writeFrame(transport, imu_calibration_transaction.commandFrame());
                RCLCPP_WARN(
                  get_logger(),
                  "sent CMD_CALIBRATE_IMU while stopped; /cmd_vel is inhibited");
              }
            }
          }

          imu_calibration_transaction.poll(now);
          if (imu_calibration_transaction.terminal()) {
            finishImuCalibration(
              imu_calibration_transaction.succeeded(),
              imu_calibration_transaction.message());
            imu_calibration_transaction = ImuCalibrationTransaction{};
            rebuild_after_transaction = true;
            break;
          }

          if (takeFaultClearRequest()) {
            const auto & status = session.latestStatus();
            const auto eligibility = status ?
              evaluateFaultClearEligibility(session.synchronized(), *status) :
              FaultClearEligibility::kNotSynchronized;
            if (eligibility != FaultClearEligibility::kAllowed) {
              finishFaultClear(false, faultClearEligibilityMessage(eligibility));
            } else {
              velocity_command_gate_->inhibitPreservingFault();
              motion_inhibited = true;
              command_session_ready = false;
              const auto clear_sequence = sequence++;
              if (!fault_clear_transaction.start(
                  clear_sequence, now, fault_clear_timeout_))
              {
                finishFaultClear(false, "could not start fault-clear transaction");
              } else {
                writeFrame(transport, fault_clear_transaction.commandFrame());
                RCLCPP_WARN(
                  get_logger(),
                  "sent restricted CMD_CLEAR_FAULT for state=%s(%u), fault=%s(%u); "
                  "motion is inhibited",
                  runtimeStateName(status->runtime_state), status->runtime_state,
                  runtimeFaultName(status->runtime_fault), status->runtime_fault);
              }
            }
          }

          fault_clear_transaction.poll(now);
          if (fault_clear_transaction.terminal()) {
            const bool succeeded = fault_clear_transaction.succeeded();
            const auto result_message = fault_clear_transaction.message();
            finishFaultClear(succeeded, result_message);
            fault_clear_transaction = FaultClearTransaction{};
            if (succeeded) {
              rebuild_after_transaction = true;
              break;
            }
          }

          if (session.counters().rejected_ack > observed_rejected_acks) {
            if (command_session_ready && !motion_inhibited) {
              velocity_command_gate_->inhibit();
              motion_inhibited = true;
              command_session_ready = false;
              RCLCPP_ERROR(
                get_logger(), "STM32 rejected a command; motion inhibited for this USB session");
            }
            observed_rejected_acks = session.counters().rejected_ack;
          }

          if (command_session_ready && last_status_reception &&
            now - *last_status_reception >= status_timeout_)
          {
            velocity_command_gate_->inhibit();
            motion_inhibited = true;
            command_session_ready = false;
            RCLCPP_ERROR(
              get_logger(),
              "STATUS telemetry timeout; motion inhibited for this USB session");
          }

          // A stalled/failed output path must also fail closed. Reuse the
          // existing status timeout as its age bound; never auto-rearm it.
          const auto output_failure = output_jobs->checkDeadline(now, status_timeout_);
          const bool new_output_failure =
            output_failure != OutputWorkQueue::Failure::kNone && !output_failure_reported;
          if (new_output_failure) {
            velocity_command_gate_->inhibit();
            motion_inhibited = true;
            command_session_ready = false;
            output_failure_reported = true;
          }
          // Bounded atomic observation only; do not alter the deadline or the
          // STOP path. A racing worker may make this diagnostic unavailable.
          const auto output_snapshot = new_output_failure ?
            output_jobs->snapshot(now) : OutputWorkQueue::Snapshot{};
          const auto observed_telemetry_stage = new_output_failure ?
            telemetry_stage_.read() : TelemetryStageTracker::Stage::kIdle;

          const auto action = velocity_command_gate_->poll(now);
          if (action.type == VelocityActionType::kVelocity) {
            writeFrame(
              transport,
              protocol_v1::encodeVelocityCommand(
                sequence++, action.linear_x_mm_s, action.angular_z_mrad_s));
          } else if (action.type == VelocityActionType::kStop) {
            writeFrame(transport, session.makeSafetyStop(sequence++));
            RCLCPP_WARN(
              get_logger(),
              "motion gate issued STOP (zero command, timeout, invalid input, or inhibit)");
          }
          if (new_output_failure) {
            // The serial STOP above precedes potentially blocking ROS logging.
            RCLCPP_ERROR(
              get_logger(),
              "ROS output failed or exceeded the STATUS age bound (reason=%u); "
              "motion inhibited for this USB session",
              static_cast<unsigned>(output_failure));
            RCLCPP_ERROR(
              get_logger(),
              "ROS output observation: available=%u kind=%u queue_wait_ms=%.3f "
              "running_ms=%.3f worker_cpu_available=%u worker_cpu_ms=%.3f "
              "pending_approx=%zu telemetry_stage=%u "
              "(observation, not root cause)",
              output_snapshot.available ? 1U : 0U, static_cast<unsigned>(output_snapshot.kind),
              output_snapshot.queue_wait_ms, output_snapshot.running_ms,
              output_snapshot.worker_cpu_available ? 1U : 0U, output_snapshot.worker_cpu_ms,
              output_snapshot.pending,
              static_cast<unsigned>(observed_telemetry_stage));
          }

          if (now >= next_keepalive) {
            writeFrame(transport, session.makeKeepalive(sequence++));
            next_keepalive = now + keepalive_period_;
          }
          if (now >= next_report) {
            if (output_jobs->failure() == OutputWorkQueue::Failure::kNone) {
              static_cast<void>(output_jobs->tryPush(
                [this, snapshot = session, previous = previous_counters,
                previous_time = previous_report_time, now]() {
                  reportSession(snapshot, previous, previous_time, now);
                }, OutputWorkQueue::Clock::now(), OutputWorkQueue::JobKind::kSessionReport));
            }
            previous_counters = session.counters();
            previous_report_time = now;
            next_report = now + report_period_;
          }
        }

        bestEffortStop(transport, session, sequence++);
        transport.close();
        output_jobs->stop();
        updateFaultClearSnapshot(false, std::nullopt);
        updateImuCalibrationSnapshot(false, std::nullopt, std::nullopt);
        if (rebuild_after_transaction && worker_running_.load()) {
          RCLCPP_INFO(
            get_logger(),
            "exclusive transaction completed; rebuilding USB session and requiring a fresh "
            "cmd_vel");
        }
      } catch (const std::exception & error) {
        velocity_command_gate_->inhibit();
        updateFaultClearSnapshot(false, std::nullopt);
        updateImuCalibrationSnapshot(false, std::nullopt, std::nullopt);
        finishFaultClear(false, std::string("fault-clear aborted: ") + error.what());
        finishImuCalibration(false, std::string("IMU calibration aborted: ") + error.what());
        if (transport.isOpen()) {
          bestEffortStop(transport, session, sequence++);
          transport.close();
        }
        if (output_jobs) {output_jobs->stop();}
        velocity_command_gate_->beginSession();
        if (!worker_running_.load()) {
          return;
        }
        publishConnectionState(false, false, error.what());
        RCLCPP_WARN(
          get_logger(), "USB CDC session lost: %s; retrying in %" PRId64 " ms",
          error.what(), static_cast<std::int64_t>(reconnect_period_.count()));
        std::unique_lock<std::mutex> lock(wait_mutex_);
        wait_condition_.wait_for(
          lock, reconnect_period_, [this]() {
            return !worker_running_.load();
          });
      }
    }
    updateFaultClearSnapshot(false, std::nullopt);
    updateImuCalibrationSnapshot(false, std::nullopt, std::nullopt);
    finishFaultClear(false, "driver deactivated before fault clear completed");
    finishImuCalibration(false, "driver deactivated before IMU calibration completed");
  }

  void publishTelemetryEvents(
    const std::vector<TelemetryEvent> & events,
    McuTimeMapper & time_mapper,
    WheelJointStateMapper & joint_state_mapper,
    WheelOdometry & odometry,
    std::int64_t reception_time_ns,
    std::optional<std::uint32_t> & last_wheel_sample_time,
    std::optional<std::uint32_t> & last_battery_sample_time,
    std::optional<std::uint32_t> & last_imu_sample_time)
  {
    TelemetryStageTracker::Scope telemetry_scope(telemetry_stage_);
    for (const auto & event : events) {
      telemetry_stage_.set(TelemetryStageTracker::Stage::kEvent);
      if (std::holds_alternative<AckEvent>(event)) {
        continue;
      }
      if (const auto * status = std::get_if<protocol_v1::Status>(&event)) {
        telemetry_stage_.set(TelemetryStageTracker::Stage::kStatus);
        static_cast<void>(time_mapper.toRosNanoseconds(status->uptime_ms, reception_time_ns));
        continue;
      }
      if (const auto * wheel = std::get_if<protocol_v1::WheelState>(&event)) {
        telemetry_stage_.set(TelemetryStageTracker::Stage::kWheel);
        if (last_wheel_sample_time && *last_wheel_sample_time != wheel->sample_time_ms) {
          const auto delta = static_cast<std::uint32_t>(
            wheel->sample_time_ms - *last_wheel_sample_time);
          if (delta > 0x80000000U) {
            RCLCPP_WARN(
              get_logger(),
              "MCU wheel timestamp regressed; rebuilding time, joint, and odometry baselines");
            time_mapper.reset();
            joint_state_mapper.reset();
            odometry.beginNewSession();
          }
        }
        if (last_wheel_sample_time && *last_wheel_sample_time == wheel->sample_time_ms) {
          telemetry_stage_.set(TelemetryStageTracker::Stage::kWheelCapture);
          captureWheelSample(*wheel, reception_time_ns, 0, false);
          continue;
        }
        last_wheel_sample_time = wheel->sample_time_ms;
        const auto stamp_ns =
          time_mapper.toRosNanoseconds(wheel->sample_time_ms, reception_time_ns);
        const auto stamp = static_cast<builtin_interfaces::msg::Time>(rclcpp::Time(
            stamp_ns));
        telemetry_stage_.set(TelemetryStageTracker::Stage::kWheelCapture);
        captureWheelSample(*wheel, reception_time_ns, stamp_ns, true);
        telemetry_stage_.set(TelemetryStageTracker::Stage::kJointPrepare);
        const auto joint_message =
          joint_state_mapper.makeMessage(*wheel, stamp, *ros_message_config_);
        telemetry_stage_.set(TelemetryStageTracker::Stage::kJointPublish);
        joint_state_publisher_->publish(joint_message);
        telemetry_stage_.set(TelemetryStageTracker::Stage::kOdometry);
        odometry.update(*wheel);
        telemetry_stage_.set(TelemetryStageTracker::Stage::kOdometryPublish);
        odometry_publisher_->publish(
          makeOdometryMessage(odometry.state(), stamp, *odometry_config_));
        if (publish_tf_ && tf_broadcaster_) {
          telemetry_stage_.set(TelemetryStageTracker::Stage::kTfPublish);
          tf_broadcaster_->sendTransform(
            makeOdometryTransform(odometry.state(), stamp, *odometry_config_));
        }
        continue;
      }
      if (const auto * battery = std::get_if<protocol_v1::BatteryState>(&event)) {
        telemetry_stage_.set(TelemetryStageTracker::Stage::kBattery);
        if (last_battery_sample_time && *last_battery_sample_time == battery->sample_time_ms) {
          continue;
        }
        last_battery_sample_time = battery->sample_time_ms;
        const auto stamp = static_cast<builtin_interfaces::msg::Time>(rclcpp::Time(
            time_mapper.toRosNanoseconds(battery->sample_time_ms, reception_time_ns)));
        telemetry_stage_.set(TelemetryStageTracker::Stage::kBatteryPublish);
        battery_publisher_->publish(makeBatteryMessage(*battery, stamp, *ros_message_config_));
        continue;
      }
      if (const auto * raw = std::get_if<protocol_v1::ImuRawV2>(&event)) {
        telemetry_stage_.set(TelemetryStageTracker::Stage::kImu);
        if (raw_capture_.is_open()) {
          telemetry_stage_.set(TelemetryStageTracker::Stage::kRawCapture);
          const builtin_interfaces::msg::Time capture_stamp;
          const auto message = makeImuMessage(*raw, capture_stamp, *ros_message_config_);
          const bool duplicate = last_imu_sample_time &&
            *last_imu_sample_time == raw->sample_time_ms;
          const bool published = !duplicate &&
            (raw->flags & protocol_v1::kImuFlagValid) != 0U;
          const auto stamp_ns = published ?
            time_mapper.toRosNanoseconds(raw->sample_time_ms, reception_time_ns) : 0;
          raw_capture_ << "{\"reception_ns\":" << reception_time_ns <<
            ",\"stamp_ns\":" << stamp_ns <<
            ",\"sample_time_ms\":" << raw->sample_time_ms <<
            ",\"sample_count\":" << raw->sample_count <<
            ",\"gyro_raw\":[" << raw->angular_velocity_raw[0] << "," <<
            raw->angular_velocity_raw[1] << "," << raw->angular_velocity_raw[2] <<
            "],\"bias_milli_raw\":[" << raw->gyro_bias_milli_raw[0] << "," <<
            raw->gyro_bias_milli_raw[1] << "," << raw->gyro_bias_milli_raw[2] <<
            "],\"accel_raw\":[" << raw->linear_acceleration_raw[0] << "," <<
            raw->linear_acceleration_raw[1] << "," << raw->linear_acceleration_raw[2] <<
            "],\"angular_velocity_rad_s\":[" << message.angular_velocity.x << "," <<
            message.angular_velocity.y << "," << message.angular_velocity.z <<
            "],\"temperature_millidegrees_c\":" << raw->temperature_millidegrees_c <<
            ",\"gyro_sensitivity_x10\":" << raw->gyro_sensitivity_x10 <<
            ",\"accel_sensitivity\":" << raw->accel_sensitivity <<
            ",\"state\":" << static_cast<unsigned>(raw->state) <<
            ",\"flags\":" << static_cast<unsigned>(raw->flags) <<
            ",\"format\":" << static_cast<unsigned>(raw->format) <<
            ",\"read_errors\":" << raw->read_errors <<
            ",\"consecutive_errors\":" << raw->consecutive_errors <<
            ",\"published\":" <<
            (published ? "true" : "false") << "}\n";
          if (!raw_capture_) {
            throw std::runtime_error("RAW v2 evidence capture write failed");
          }
        }
        telemetry_stage_.set(TelemetryStageTracker::Stage::kImu);
        if (last_imu_sample_time && *last_imu_sample_time == raw->sample_time_ms) {
          continue;
        }
        last_imu_sample_time = raw->sample_time_ms;
        if ((raw->flags & protocol_v1::kImuFlagValid) == 0U) {
          continue;
        }
        const auto stamp = static_cast<builtin_interfaces::msg::Time>(rclcpp::Time(
            time_mapper.toRosNanoseconds(raw->sample_time_ms, reception_time_ns)));
        telemetry_stage_.set(TelemetryStageTracker::Stage::kImuPrepare);
        const auto imu_message = makeImuMessage(*raw, stamp, *ros_message_config_);
        telemetry_stage_.set(TelemetryStageTracker::Stage::kImuPublish);
        imu_publisher_->publish(imu_message);
        continue;
      }
      telemetry_stage_.set(TelemetryStageTracker::Stage::kImu);
      const auto * imu = std::get_if<protocol_v1::ImuState>(&event);
      if (imu == nullptr ||
        (last_imu_sample_time && *last_imu_sample_time == imu->sample_time_ms))
      {
        continue;
      }
      last_imu_sample_time = imu->sample_time_ms;
      if ((imu->flags & 0x01U) == 0U) {
        continue;
      }
      const auto stamp = static_cast<builtin_interfaces::msg::Time>(rclcpp::Time(
          time_mapper.toRosNanoseconds(imu->sample_time_ms, reception_time_ns)));
      telemetry_stage_.set(TelemetryStageTracker::Stage::kImuPrepare);
      const auto imu_message = makeImuMessage(*imu, stamp, *ros_message_config_);
      telemetry_stage_.set(TelemetryStageTracker::Stage::kImuPublish);
      imu_publisher_->publish(imu_message);
    }
  }

  static void writeFrame(SerialTransport & transport, const std::vector<std::uint8_t> & frame)
  {
    transport.writeAll(frame.data(), frame.size());
  }

  void bestEffortStop(
    SerialTransport & transport,
    const ReadOnlySession & session,
    std::uint16_t sequence) noexcept
  {
    try {
      writeFrame(transport, session.makeSafetyStop(sequence));
    } catch (const std::exception & error) {
      RCLCPP_WARN(get_logger(), "best-effort safety STOP could not be sent: %s", error.what());
    }
  }

  void reportSession(
    const ReadOnlySession & session,
    const ReadOnlyCounters & previous,
    std::chrono::steady_clock::time_point previous_time,
    std::chrono::steady_clock::time_point now)
  {
    const auto seconds = std::chrono::duration<double>(now - previous_time).count();
    const auto & current = session.counters();
    const auto & parser = session.parserStatistics();
    const std::array<double, 4> receive_hz{
      static_cast<double>(current.status - previous.status) / seconds,
      static_cast<double>(current.wheel_state - previous.wheel_state) / seconds,
      static_cast<double>(current.battery_state - previous.battery_state) / seconds,
      static_cast<double>(
        (current.imu_state + current.imu_raw_v2) -
        (previous.imu_state + previous.imu_raw_v2)) / seconds};
    RCLCPP_INFO(
      get_logger(),
      "R4 RX Hz status=%.1f wheel=%.1f battery=%.1f imu=%.1f; "
      "parser valid=%" PRIu64 " crc=%" PRIu64 " version=%" PRIu64 " "
      "length=%" PRIu64 " rejected_ack=%" PRIu64 " malformed=%" PRIu64
      " unexpected=%" PRIu64 " "
      "timestamp duplicate=%" PRIu64 " regression=%" PRIu64 " raw_v2=%" PRIu64,
      receive_hz[0], receive_hz[1], receive_hz[2], receive_hz[3],
      parser.valid_frames,
      parser.crc_errors,
      parser.version_errors,
      parser.length_errors,
      current.rejected_ack,
      current.malformed_known_messages,
      current.unexpected_messages,
      current.timestamp_duplicates,
      current.timestamp_regressions,
      current.imu_raw_v2);

    if (const auto & status = session.latestStatus()) {
      RCLCPP_INFO(
        get_logger(),
        "R4 STATUS t=%" PRIu32 " state=%s(%u) fault=%s(%u) "
        "controller_fault=%s(%u) stop=%s(%u) flags=0x%04X "
        "requested=%" PRId16 "mm/s,%" PRId16 "mrad/s "
        "mcu_frames=%" PRIu32 " crc=%" PRIu32 " rx_overflow=%" PRIu32
        " tx_drop=%" PRIu32,
        status->uptime_ms,
        runtimeStateName(status->runtime_state), status->runtime_state,
        runtimeFaultName(status->runtime_fault), status->runtime_fault,
        controllerFaultName(status->controller_fault), status->controller_fault,
        stopReasonName(status->last_stop_reason), status->last_stop_reason, status->flags,
        status->requested_linear_x_mm_s, status->requested_angular_z_mrad_s,
        status->valid_protocol_frames, status->crc_errors,
        status->rx_overflow_packets, status->dropped_tx_frames);
    }
    if (const auto & wheel = session.latestWheelState()) {
      RCLCPP_INFO(
        get_logger(),
        "R4 WHEEL t=%" PRIu32 " count=[%" PRId64 ",%" PRId64 ",%" PRId64
        ",%" PRId64 "] cps=[%" PRId32 ",%" PRId32 ",%" PRId32 ",%" PRId32 "]",
        wheel->sample_time_ms,
        wheel->accumulated_count[0], wheel->accumulated_count[1],
        wheel->accumulated_count[2], wheel->accumulated_count[3],
        wheel->filtered_counts_per_second[0], wheel->filtered_counts_per_second[1],
        wheel->filtered_counts_per_second[2], wheel->filtered_counts_per_second[3]);
    }
    if (const auto & battery = session.latestBatteryState()) {
      RCLCPP_INFO(
        get_logger(),
        "R4 BATTERY t=%" PRIu32 " motor_bus=%umV state=%u flags=0x%02X errors=%" PRIu32,
        battery->sample_time_ms, battery->motor_bus_mv, battery->state,
        battery->flags, battery->adc_errors);
    }
    if (const auto & imu = session.latestImuState()) {
      RCLCPP_INFO(
        get_logger(),
        "R4 IMU t=%" PRIu32 " sample=%" PRIu32 " state=%u flags=0x%02X errors=%" PRIu32,
        imu->sample_time_ms, imu->sample_count, imu->state, imu->flags,
        imu->read_errors);
    }
    if (const auto & raw = session.latestImuRawV2()) {
      RCLCPP_INFO(
        get_logger(),
        "R4 IMU_RAW_V2 t=%" PRIu32 " sample=%" PRIu32
        " gyro_raw=[%" PRId16 ",%" PRId16 ",%" PRId16 "]"
        " bias_milli_raw=[%" PRId32 ",%" PRId32 ",%" PRId32 "]"
        " gyro_scale_x10=%u format=%u flags=0x%02X",
        raw->sample_time_ms, raw->sample_count,
        raw->angular_velocity_raw[0], raw->angular_velocity_raw[1],
        raw->angular_velocity_raw[2], raw->gyro_bias_milli_raw[0],
        raw->gyro_bias_milli_raw[1], raw->gyro_bias_milli_raw[2],
        raw->gyro_sensitivity_x10, raw->format, raw->flags);
    }
    publishSessionDiagnostics(session, receive_hz);
  }

  bool publishersReady() const noexcept
  {
    return joint_state_publisher_ && imu_publisher_ && battery_publisher_ &&
           diagnostics_publisher_ && odometry_publisher_;
  }

  void activatePublishers()
  {
    joint_state_publisher_->on_activate();
    imu_publisher_->on_activate();
    battery_publisher_->on_activate();
    diagnostics_publisher_->on_activate();
    odometry_publisher_->on_activate();
    publishers_active_ = true;
  }

  void deactivatePublishers() noexcept
  {
    if (!publishers_active_) {
      return;
    }
    joint_state_publisher_->on_deactivate();
    imu_publisher_->on_deactivate();
    battery_publisher_->on_deactivate();
    diagnostics_publisher_->on_deactivate();
    odometry_publisher_->on_deactivate();
    publishers_active_ = false;
  }

  void resetPublishers() noexcept
  {
    publishers_active_ = false;
    joint_state_publisher_.reset();
    imu_publisher_.reset();
    battery_publisher_.reset();
    diagnostics_publisher_.reset();
    odometry_publisher_.reset();
    tf_broadcaster_.reset();
  }

  void captureWheelSample(
    const protocol_v1::WheelState & wheel,
    std::int64_t reception_time_ns,
    std::int64_t stamp_ns,
    bool published)
  {
    if (!wheel_capture_.is_open()) {
      return;
    }
    // Output worker only: preserve the decoded 0x82 integers before any joint
    // or odometry conversion. This is not a second integration or publisher.
    wheel_capture_ << "{\"reception_ns\":" << reception_time_ns <<
      ",\"stamp_ns\":" << stamp_ns <<
      ",\"sample_time_ms\":" << wheel.sample_time_ms <<
      ",\"counts\":[" << wheel.accumulated_count[0] << "," <<
      wheel.accumulated_count[1] << "," << wheel.accumulated_count[2] << "," <<
      wheel.accumulated_count[3] << "],\"filtered_cps\":[" <<
      wheel.filtered_counts_per_second[0] << "," <<
      wheel.filtered_counts_per_second[1] << "," <<
      wheel.filtered_counts_per_second[2] << "," <<
      wheel.filtered_counts_per_second[3] << "],\"published\":" <<
      (published ? "true" : "false") << "}\n";
    if (!wheel_capture_) {
      throw std::runtime_error("wheel evidence capture write failed");
    }
  }

  void publishConnectionState(
    bool connected,
    bool synchronized,
    const std::string & message)
  {
    if (!publishers_active_ || !diagnostics_publisher_) {
      return;
    }
    DiagnosticSnapshot snapshot;
    snapshot.connected = connected;
    snapshot.synchronized = synchronized;
    snapshot.connection_message = message;
    snapshot.hardware_id = serial_config_ ? serial_config_->device : "rosdemo_base";
    diagnostics_publisher_->publish(
      makeDiagnosticArray(
        snapshot, static_cast<builtin_interfaces::msg::Time>(now())));
  }

  void publishSessionDiagnostics(
    const ReadOnlySession & session,
    const std::array<double, 4> & receive_hz)
  {
    if (!publishers_active_ || !diagnostics_publisher_) {
      return;
    }
    DiagnosticSnapshot snapshot;
    snapshot.connected = true;
    snapshot.synchronized = session.synchronized();
    snapshot.hardware_id = serial_config_->device;
    snapshot.receive_hz = receive_hz;
    snapshot.counters = session.counters();
    snapshot.parser_statistics = session.parserStatistics();
    snapshot.status = session.latestStatus();
    snapshot.wheel_state = session.latestWheelState();
    snapshot.battery_state = session.latestBatteryState();
    snapshot.imu_state = session.latestImuState();
    snapshot.imu_raw_v2 = session.latestImuRawV2();
    diagnostics_publisher_->publish(
      makeDiagnosticArray(
        snapshot, static_cast<builtin_interfaces::msg::Time>(now())));
  }

  void stopWorker() noexcept
  {
    if (velocity_command_gate_) {
      velocity_command_gate_->inhibit();
    }
    worker_running_.store(false);
    wait_condition_.notify_all();
    fault_clear_condition_.notify_all();
    imu_calibration_condition_.notify_all();
    if (worker_.joinable()) {
      worker_.join();
    }
    if (raw_capture_.is_open()) {
      raw_capture_.flush();
    }
    if (wheel_capture_.is_open()) {
      wheel_capture_.flush();
    }
  }

  void updateFaultClearSnapshot(
    bool synchronized,
    const std::optional<protocol_v1::Status> & status)
  {
    std::lock_guard<std::mutex> lock(fault_clear_mutex_);
    fault_clear_synchronized_ = synchronized;
    fault_clear_status_ = status;
  }

  bool takeFaultClearRequest()
  {
    std::lock_guard<std::mutex> lock(fault_clear_mutex_);
    if (!fault_clear_requested_ || fault_clear_in_progress_) {
      return false;
    }
    fault_clear_requested_ = false;
    fault_clear_in_progress_ = true;
    return true;
  }

  void finishFaultClear(bool success, const std::string & message)
  {
    std::lock_guard<std::mutex> lock(fault_clear_mutex_);
    if (!fault_clear_requested_ && !fault_clear_in_progress_) {
      return;
    }
    fault_clear_requested_ = false;
    fault_clear_in_progress_ = false;
    fault_clear_result_success_ = success;
    fault_clear_result_message_ = message;
    fault_clear_result_ready_ = true;
    exclusive_transaction_.store(false);
    fault_clear_condition_.notify_all();
  }

  void updateImuCalibrationSnapshot(
    bool synchronized,
    const std::optional<protocol_v1::Status> & status,
    const std::optional<protocol_v1::ImuState> & imu)
  {
    std::lock_guard<std::mutex> lock(imu_calibration_mutex_);
    imu_calibration_synchronized_ = synchronized;
    imu_calibration_status_ = status;
    imu_calibration_imu_ = imu;
  }

  bool takeImuCalibrationRequest()
  {
    std::lock_guard<std::mutex> lock(imu_calibration_mutex_);
    if (!imu_calibration_requested_ || imu_calibration_in_progress_) {
      return false;
    }
    imu_calibration_requested_ = false;
    imu_calibration_in_progress_ = true;
    return true;
  }

  void finishImuCalibration(bool success, const std::string & message)
  {
    std::lock_guard<std::mutex> lock(imu_calibration_mutex_);
    if (!imu_calibration_requested_ && !imu_calibration_in_progress_) {
      return;
    }
    imu_calibration_requested_ = false;
    imu_calibration_in_progress_ = false;
    imu_calibration_result_success_ = success;
    imu_calibration_result_message_ = message;
    imu_calibration_result_ready_ = true;
    exclusive_transaction_.store(false);
    imu_calibration_condition_.notify_all();
  }

  std::optional<SerialConfig> serial_config_;
  std::ofstream raw_capture_;
  std::ofstream wheel_capture_;
  std::optional<RosMessageConfig> ros_message_config_;
  std::optional<OdometryConfig> odometry_config_;
  std::unique_ptr<VelocityCommandGate> velocity_command_gate_;
  std::chrono::milliseconds reconnect_period_{1000};
  std::chrono::milliseconds keepalive_period_{800};
  std::chrono::milliseconds reply_timeout_{500};
  std::chrono::milliseconds report_period_{1000};
  std::chrono::milliseconds status_timeout_{300};
  TelemetryStageTracker telemetry_stage_;
  std::chrono::milliseconds fault_clear_timeout_{1500};
  std::chrono::milliseconds imu_calibration_timeout_{8000};
  protocol_v1::ImuStream imu_stream_{protocol_v1::ImuStream::kRawV2};
  std::atomic<bool> worker_running_{false};
  std::atomic<bool> exclusive_transaction_{false};
  std::thread worker_;
  std::mutex wait_mutex_;
  std::condition_variable wait_condition_;
  std::mutex fault_clear_mutex_;
  std::condition_variable fault_clear_condition_;
  std::optional<protocol_v1::Status> fault_clear_status_;
  bool fault_clear_synchronized_{};
  bool fault_clear_requested_{};
  bool fault_clear_in_progress_{};
  bool fault_clear_result_ready_{};
  bool fault_clear_result_success_{};
  std::string fault_clear_result_message_;
  std::mutex imu_calibration_mutex_;
  std::condition_variable imu_calibration_condition_;
  std::optional<protocol_v1::Status> imu_calibration_status_;
  std::optional<protocol_v1::ImuState> imu_calibration_imu_;
  bool imu_calibration_synchronized_{};
  bool imu_calibration_requested_{};
  bool imu_calibration_in_progress_{};
  bool imu_calibration_result_ready_{};
  bool imu_calibration_result_success_{};
  std::string imu_calibration_result_message_;
  rclcpp::Subscription<geometry_msgs::msg::Twist>::SharedPtr cmd_vel_subscription_;
  rclcpp::Service<std_srvs::srv::Trigger>::SharedPtr fault_clear_service_;
  rclcpp::Service<std_srvs::srv::Trigger>::SharedPtr imu_calibration_service_;
  rclcpp_lifecycle::LifecyclePublisher<sensor_msgs::msg::JointState>::SharedPtr
    joint_state_publisher_;
  rclcpp_lifecycle::LifecyclePublisher<sensor_msgs::msg::Imu>::SharedPtr imu_publisher_;
  rclcpp_lifecycle::LifecyclePublisher<sensor_msgs::msg::BatteryState>::SharedPtr
    battery_publisher_;
  rclcpp_lifecycle::LifecyclePublisher<diagnostic_msgs::msg::DiagnosticArray>::SharedPtr
    diagnostics_publisher_;
  rclcpp_lifecycle::LifecyclePublisher<nav_msgs::msg::Odometry>::SharedPtr
    odometry_publisher_;
  std::unique_ptr<tf2_ros::TransformBroadcaster> tf_broadcaster_;
  bool publish_tf_{};
  bool require_calibrated_imu_{};
  bool publishers_active_{};
};

}  // namespace rosdemo_base

int main(int argc, char * argv[])
{
  rclcpp::init(argc, argv);
  auto node = std::make_shared<rosdemo_base::BaseDriverNode>(rclcpp::NodeOptions{});
  rclcpp::spin(node->get_node_base_interface());
  rclcpp::shutdown();
  return 0;
}
