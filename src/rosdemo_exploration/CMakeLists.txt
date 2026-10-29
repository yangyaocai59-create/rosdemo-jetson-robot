cmake_minimum_required(VERSION 3.8)
project(rosdemo_exploration)
find_package(ament_cmake REQUIRED)
install(PROGRAMS scripts/exploration_session.py DESTINATION lib/${PROJECT_NAME})
install(DIRECTORY launch config rviz DESTINATION share/${PROJECT_NAME}
  PATTERN "__pycache__" EXCLUDE PATTERN "*.pyc" EXCLUDE)
install(FILES README.md UPSTREAM.md DESTINATION share/${PROJECT_NAME})
ament_package()
