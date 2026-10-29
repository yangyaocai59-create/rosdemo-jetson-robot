cmake_minimum_required(VERSION 3.8)
project(rosdemo_depth_obstacles)
find_package(ament_cmake REQUIRED)
find_package(rclcpp REQUIRED)
find_package(nav2_costmap_2d REQUIRED)
add_executable(depth_costmap_preview scripts/costmap_preview_main.cpp)
ament_target_dependencies(depth_costmap_preview rclcpp nav2_costmap_2d)
install(TARGETS depth_costmap_preview DESTINATION lib/${PROJECT_NAME})
install(PROGRAMS scripts/depth_obstacles.py scripts/activate_preview.py
  DESTINATION lib/${PROJECT_NAME})
install(DIRECTORY config launch docs DESTINATION share/${PROJECT_NAME}
  PATTERN "__pycache__" EXCLUDE)
install(FILES README.md DESTINATION share/${PROJECT_NAME})
ament_package()
