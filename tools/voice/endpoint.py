"""Bounded, explicit audio capture. No background recording or task dispatch."""
import os, selectors, subprocess, tempfile, time
from pathlib import Path

class SpeechEndpoint:
    def __init__(self, config, base):
        import sherpa_onnx
        c = sherpa_onnx.VadModelConfig()
        c.silero_vad.model = str(Path(base) / config['vad_model'])
        c.silero_vad.threshold = .5
        c.silero_vad.min_silence_duration = config['end_silence_s']
        c.silero_vad.min_speech_duration = .20
        c.silero_vad.max_speech_duration = config['duration_s'] + 1
        c.sample_rate = config['sample_rate']; c.num_threads = 1
        self.vad = sherpa_onnx.VoiceActivityDetector(c, buffer_size_in_seconds=15)
        self.detected = False

    def accept(self, samples):
        self.vad.accept_waveform(samples)
        self.detected |= self.vad.is_speech_detected() or not self.vad.empty()
        return not self.vad.empty()


def capture(config, endpoint, mono, spawn=subprocess.Popen):
    """Read exact VAD frames; cap audio and wall time, always reap own recorder."""
    rate = config['sample_rate']; channels = config['channels']
    frame_bytes = 512 * channels * 2
    limit = rate * channels * 2 * config['duration_s']
    command = ['arecord', '-q', '-D', config['device'], '-t', 'raw', '-f', 'S16_LE',
               '-r', str(rate), '-c', str(channels), '-d', str(config['duration_s']),
               '--buffer-time=100000', '--period-time=20000']
    proc = None; audio = bytearray(); pending = bytearray(); reason = 'max_duration'
    with tempfile.TemporaryFile() as errors, selectors.DefaultSelector() as selector:
        try:
            proc = spawn(command, stdout=subprocess.PIPE, stderr=errors, stdin=subprocess.DEVNULL, bufsize=0)
            selector.register(proc.stdout, selectors.EVENT_READ)
            deadline = time.monotonic() + config['duration_s'] + 3
            ended = False
            while len(audio) < limit and not ended:
                if time.monotonic() > deadline:
                    raise RuntimeError('录音数据超时，请检查USB麦克风')
                if not selector.select(.1):
                    continue
                chunk = os.read(proc.stdout.fileno(), min(8192, limit-len(audio)))
                if not chunk:
                    if len(audio) < limit:
                        errors.seek(0)
                        raise RuntimeError('录音意外结束：'+errors.read(1000).decode(errors='replace'))
                    break
                audio.extend(chunk); pending.extend(chunk)
                while len(pending) >= frame_bytes:
                    frame = bytes(pending[:frame_bytes]); del pending[:frame_bytes]
                    if endpoint.accept(mono(frame, channels, config['channel'])):
                        reason = 'speech_end'; ended = True; break
        finally:
            if proc:
                if proc.poll() is None:
                    proc.terminate()
                    try: proc.wait(timeout=1)
                    except subprocess.TimeoutExpired: proc.kill(); proc.wait(timeout=1)
                if proc.stdout: proc.stdout.close()
    if len(audio) % (channels*2): raise RuntimeError('录音PCM帧不完整')
    if not endpoint.detected: reason = 'no_speech'
    return bytes(audio), {'reason': reason, 'speech_detected': endpoint.detected,
                          'recorded_s': len(audio)/(rate*channels*2)}
