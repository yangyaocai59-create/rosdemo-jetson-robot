cmake_minimum_required(VERSION 3.8)
project(rosdemo_localization)

find_package(ament_cmake REQUIRED)

install(DIRECTORY config launch docs systemd DESTINATION share/${PROJECT_NAME}
  PATTERN "__pycache__" EXCLUDE PATTERN "*.pyc" EXCLUDE)
install(FILES README.md DESTINATION share/${PROJECT_NAME})

if(BUILD_TESTING)
  find_package(ament_lint_auto REQUIRED)
  ament_lint_auto_find_test_dependencies()
endif()

ament_package()
