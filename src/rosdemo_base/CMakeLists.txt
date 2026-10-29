cmake_minimum_required(VERSION 3.8)
project(rosdemo_base)

if(NOT CMAKE_CXX_STANDARD)
  set(CMAKE_CXX_STANDARD 17)
endif()
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

find_package(ament_cmake REQUIRED)
find_package(builtin_interfaces REQUIRED)
find_package(diagnostic_msgs REQUIRED)
find_package(geometry_msgs REQUIRED)
find_package(nav_msgs REQUIRED)
find_package(rclcpp REQUIRED)
find_package(rclcpp_lifecycle REQUIRED)
find_package(sensor_msgs REQUIRED)
find_package(std_srvs REQUIRED)
find_package(tf2_ros REQUIRED)
find_package(Threads REQUIRED)

add_library(output_work_queue src/output_work_queue.cpp)
target_include_directories(output_work_queue PUBLIC
  $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
  $<INSTALL_INTERFACE:include>)
target_link_libraries(output_work_queue PUBLIC Threads::Threads)
target_compile_options(output_work_queue PRIVATE -Wall -Wextra -Wpedantic -Wconversion -Wsign-conversion)

add_library(protocol_v1 src/protocol_v1.cpp)
add_library(${PROJECT_NAME}::protocol_v1 ALIAS protocol_v1)
target_include_directories(protocol_v1
  PUBLIC
    $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
    $<INSTALL_INTERFACE:include>)
target_compile_options(protocol_v1 PRIVATE -Wall -Wextra -Wpedantic -Wconversion -Wsign-conversion)

add_library(serial_transport src/serial_transport.cpp)
add_library(${PROJECT_NAME}::serial_transport ALIAS serial_transport)
target_include_directories(serial_transport
  PUBLIC
    $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
    $<INSTALL_INTERFACE:include>)
target_compile_options(serial_transport PRIVATE -Wall -Wextra -Wpedantic -Wconversion -Wsign-conversion)

add_library(read_only_session src/read_only_session.cpp)
add_library(${PROJECT_NAME}::read_only_session ALIAS read_only_session)
target_include_directories(read_only_session
  PUBLIC
    $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
    $<INSTALL_INTERFACE:include>)
target_link_libraries(read_only_session PUBLIC protocol_v1)
target_compile_options(read_only_session PRIVATE -Wall -Wextra -Wpedantic -Wconversion -Wsign-conversion)

add_library(ros_messages src/ros_messages.cpp)
add_library(${PROJECT_NAME}::ros_messages ALIAS ros_messages)
target_include_directories(ros_messages
  PUBLIC
    $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
    $<INSTALL_INTERFACE:include>)
target_link_libraries(ros_messages protocol_v1 read_only_session)
ament_target_dependencies(ros_messages builtin_interfaces diagnostic_msgs sensor_msgs)
target_compile_options(ros_messages PRIVATE -Wall -Wextra -Wpedantic -Wconversion -Wsign-conversion)

add_library(odometry src/odometry.cpp)
add_library(${PROJECT_NAME}::odometry ALIAS odometry)
target_include_directories(odometry
  PUBLIC
    $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
    $<INSTALL_INTERFACE:include>)
target_link_libraries(odometry protocol_v1)
ament_target_dependencies(odometry builtin_interfaces geometry_msgs nav_msgs)
target_compile_options(odometry PRIVATE -Wall -Wextra -Wpedantic -Wconversion -Wsign-conversion)

add_library(velocity_command src/velocity_command.cpp)
add_library(${PROJECT_NAME}::velocity_command ALIAS velocity_command)
target_include_directories(velocity_command
  PUBLIC
    $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
    $<INSTALL_INTERFACE:include>)
target_link_libraries(velocity_command protocol_v1)
target_compile_options(
  velocity_command PRIVATE -Wall -Wextra -Wpedantic -Wconversion -Wsign-conversion)

add_library(fault_recovery src/fault_recovery.cpp)
add_library(${PROJECT_NAME}::fault_recovery ALIAS fault_recovery)
target_include_directories(fault_recovery
  PUBLIC
    $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
    $<INSTALL_INTERFACE:include>)
target_link_libraries(fault_recovery PUBLIC protocol_v1 velocity_command)
target_compile_options(
  fault_recovery PRIVATE -Wall -Wextra -Wpedantic -Wconversion -Wsign-conversion)

add_library(imu_calibration src/imu_calibration.cpp)
add_library(${PROJECT_NAME}::imu_calibration ALIAS imu_calibration)
target_include_directories(imu_calibration
  PUBLIC
    $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
    $<INSTALL_INTERFACE:include>)
target_link_libraries(imu_calibration PUBLIC protocol_v1 velocity_command)
target_compile_options(
  imu_calibration PRIVATE -Wall -Wextra -Wpedantic -Wconversion -Wsign-conversion)

add_executable(rosdemo_base_driver src/base_driver_node.cpp)
target_link_libraries(
  rosdemo_base_driver
  protocol_v1 serial_transport read_only_session ros_messages odometry velocity_command
  fault_recovery imu_calibration output_work_queue)
ament_target_dependencies(
  rosdemo_base_driver
  diagnostic_msgs geometry_msgs nav_msgs rclcpp rclcpp_lifecycle sensor_msgs std_srvs tf2_ros)
target_compile_options(rosdemo_base_driver PRIVATE -Wall -Wextra -Wpedantic -Wconversion -Wsign-conversion)

install(
  TARGETS protocol_v1 serial_transport read_only_session ros_messages odometry velocity_command
    fault_recovery imu_calibration output_work_queue
  EXPORT export_${PROJECT_NAME}
  ARCHIVE DESTINATION lib
  LIBRARY DESTINATION lib
  RUNTIME DESTINATION bin)
install(TARGETS rosdemo_base_driver DESTINATION lib/${PROJECT_NAME})
install(
  PROGRAMS scripts/safe_keyboard_teleop.py
  DESTINATION lib/${PROJECT_NAME}
  RENAME rosdemo_safe_keyboard_teleop)
install(
  PROGRAMS scripts/pc_keyboard_teleop.py
  DESTINATION lib/${PROJECT_NAME}
  RENAME rosdemo_pc_keyboard_teleop)
install(DIRECTORY include/ DESTINATION include)
install(DIRECTORY docs/ DESTINATION share/${PROJECT_NAME}/docs)
install(DIRECTORY config/ DESTINATION share/${PROJECT_NAME}/config)
install(DIRECTORY launch/ DESTINATION share/${PROJECT_NAME}/launch
  PATTERN "__pycache__" EXCLUDE PATTERN "*.pyc" EXCLUDE)
install(DIRECTORY systemd/ DESTINATION share/${PROJECT_NAME}/systemd)
install(DIRECTORY urdf/ DESTINATION share/${PROJECT_NAME}/urdf)

if(BUILD_TESTING)
  find_package(ament_cmake_gtest REQUIRED)
  find_package(ament_cmake_pytest REQUIRED)
  ament_add_gtest(test_output_work_queue test/test_output_work_queue.cpp)
  target_link_libraries(test_output_work_queue output_work_queue)
  ament_add_pytest_test(test_safe_keyboard_teleop test/test_safe_keyboard_teleop.py)
  ament_add_pytest_test(test_pc_keyboard_teleop test/test_pc_keyboard_teleop.py)
  find_package(ament_lint_auto REQUIRED)
  ament_lint_auto_find_test_dependencies()

  ament_add_gtest(test_protocol_v1 test/test_protocol_v1.cpp)
  target_link_libraries(test_protocol_v1 protocol_v1)
  target_compile_options(test_protocol_v1 PRIVATE -Wall -Wextra -Wpedantic)

  ament_add_gtest(test_serial_transport test/test_serial_transport.cpp)
  target_link_libraries(test_serial_transport serial_transport util)
  target_compile_options(test_serial_transport PRIVATE -Wall -Wextra -Wpedantic)

  ament_add_gtest(test_read_only_session test/test_read_only_session.cpp)
  target_link_libraries(test_read_only_session read_only_session protocol_v1)
  target_compile_options(test_read_only_session PRIVATE -Wall -Wextra -Wpedantic)

  ament_add_gtest(test_ros_messages test/test_ros_messages.cpp)
  target_link_libraries(test_ros_messages ros_messages protocol_v1 read_only_session)
  ament_target_dependencies(test_ros_messages builtin_interfaces diagnostic_msgs sensor_msgs)
  target_compile_options(test_ros_messages PRIVATE -Wall -Wextra -Wpedantic)

  ament_add_gtest(test_odometry test/test_odometry.cpp)
  target_link_libraries(test_odometry odometry protocol_v1)
  ament_target_dependencies(test_odometry builtin_interfaces geometry_msgs nav_msgs)
  target_compile_options(test_odometry PRIVATE -Wall -Wextra -Wpedantic)

  ament_add_gtest(test_velocity_command test/test_velocity_command.cpp)
  target_link_libraries(test_velocity_command velocity_command protocol_v1)
  target_compile_options(test_velocity_command PRIVATE -Wall -Wextra -Wpedantic)

  ament_add_gtest(test_fault_recovery test/test_fault_recovery.cpp)
  target_link_libraries(test_fault_recovery fault_recovery protocol_v1 velocity_command)
  target_compile_options(test_fault_recovery PRIVATE -Wall -Wextra -Wpedantic)

  ament_add_gtest(test_imu_calibration test/test_imu_calibration.cpp)
  target_link_libraries(test_imu_calibration imu_calibration protocol_v1 velocity_command)
  target_compile_options(test_imu_calibration PRIVATE -Wall -Wextra -Wpedantic)
endif()

ament_export_targets(export_${PROJECT_NAME} HAS_LIBRARY_TARGET)
ament_export_include_directories(include)
ament_export_dependencies(
  Threads builtin_interfaces diagnostic_msgs geometry_msgs nav_msgs rclcpp rclcpp_lifecycle
  sensor_msgs std_srvs tf2_ros)
ament_package()
