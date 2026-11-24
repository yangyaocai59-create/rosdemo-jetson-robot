#!/usr/bin/env bash
# Source from both image producer and consumer. Navigation keeps its own profile.
vision_transport_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
case "${ROSDEMO_VISION_TRANSPORT:-udp}" in
  udp) vision_transport_profile="$vision_transport_dir/../../src/rosdemo_navigation/config/fastdds_udp.xml" ;;
  shm) vision_transport_profile="$vision_transport_dir/fastdds_vision_shm.xml" ;;
  *) echo 'ROSDEMO_VISION_TRANSPORT must be udp or shm' >&2; return 2 ;;
esac
unset FASTDDS_DEFAULT_PROFILES_FILE
export FASTRTPS_DEFAULT_PROFILES_FILE="$vision_transport_profile"
export RMW_FASTRTPS_PUBLICATION_MODE=ASYNCHRONOUS RMW_FASTRTPS_USE_QOS_FROM_XML=0
