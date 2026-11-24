# Observation of a Twist source, NOT a velocity command or motion authorization.
# Emitted by the trusted local metadata tap using rmw_message_info.
uint8 schema_version
string tap_instance_id
string source_session
string source_kind
uint8[24] publisher_gid
int64 source_timestamp_ns
uint64 source_sequence
geometry_msgs/Twist velocity
