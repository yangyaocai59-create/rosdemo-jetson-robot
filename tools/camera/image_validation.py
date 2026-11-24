"""Validate image layout and source time before buffering or decoding."""
def image_error(message, encoding, now_ns=None, max_age_s=1.0):
    frame_id = getattr(message.header, 'frame_id', None)
    if not isinstance(frame_id, str) or not frame_id.strip() or len(frame_id) > 256:
        return 'frame_id'
    if message.encoding != encoding:
        return 'encoding'
    width, height, step = message.width, message.height, message.step
    channels = {'rgb8': 3, '16UC1': 2}[encoding]
    if not all(isinstance(v, int) and not isinstance(v, bool) for v in (width, height, step)):
        return 'dimensions'
    if not 0 < width <= 4096 or not 0 < height <= 4096 or step < width * channels:
        return 'dimensions'
    if encoding == '16UC1' and step % 2:
        return 'depth_stride'
    if height * step > 64 * 1024 * 1024 or len(message.data) != height * step:
        return 'data_length'
    if now_ns is not None:
        sec, nanosec = message.header.stamp.sec, message.header.stamp.nanosec
        if (type(sec) is not int or type(nanosec) is not int or
                sec < 0 or not 0 <= nanosec < 1_000_000_000):
            return 'source_time'
        stamp = sec * 1_000_000_000 + nanosec
        if stamp <= 0 or not 0 <= now_ns - stamp <= max_age_s * 1e9:
            return 'source_age'
    return None
