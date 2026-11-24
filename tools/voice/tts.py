#!/usr/bin/env python3
"""Generate Chinese PCM locally. No robot control, microphone or network access."""
import argparse
import json
import math
import os
from pathlib import Path
import wave

ROOT = Path(__file__).resolve().parents[2]
CONFIG = Path(__file__).with_name('tts_config.json')

def load_config():
    config = json.loads(CONFIG.read_text())
    if type(config.get('num_threads')) is not int or config['num_threads'] not in (1, 2):
        raise ValueError('TTS CPU threads must be 1 or 2')
    if not isinstance(config.get('device'), str) or len(config['device']) > 128:
        raise ValueError('Invalid ALSA device')
    for key, lower, upper in [('speed', 0.7, 1.4), ('echo_cooldown_s', 0, 3)]:
        v = config.get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not lower <= v <= upper:
            raise ValueError('Invalid TTS setting: ' + key)
    model = (ROOT / config['model_dir']).resolve()
    if not model.is_relative_to(ROOT / 'models' / 'tts'):
        raise ValueError('TTS model must be under models/tts')
    config['model_path'] = model
    return config

def synthesize(text, output, config=None):
    if not isinstance(text, str) or not text.strip() or len(text) > 120:
        raise ValueError('Speech text must contain 1–120 characters')
    import numpy as np
    import sherpa_onnx as sherpa
    c = config or load_config()
    d = c['model_path']
    vits = sherpa.OfflineTtsVitsModelConfig(model=str(d/'zh_CN-xiao_ya-medium.onnx'), lexicon=str(d/'lexicon.txt'), tokens=str(d/'tokens.txt'))
    options = sherpa.OfflineTtsConfig(model=sherpa.OfflineTtsModelConfig(vits=vits, num_threads=c['num_threads'], provider='cpu'), rule_fsts=','.join(str(d/x) for x in ('phone.fst','date.fst','number.fst')))
    if not options.validate():
        raise RuntimeError('TTS model or dependencies unavailable')
    audio = sherpa.OfflineTts(options).generate(text=text, sid=0, speed=c['speed'])
    samples = np.asarray(audio.samples, dtype=np.float32)
    if not len(samples) or not np.isfinite(samples).all() or len(samples) > audio.sample_rate * 60:
        raise RuntimeError('Invalid TTS audio')
    pcm = (np.clip(samples, -1, 1) * 32767).astype('<i2')
    with wave.open(str(output), 'wb') as wav:
        wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(audio.sample_rate); wav.writeframes(pcm.tobytes())
    return {'sample_rate': audio.sample_rate, 'duration_s': len(samples)/audio.sample_rate}

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--text', required=True); p.add_argument('--wav', required=True, type=Path)
    args = p.parse_args()
    print(json.dumps(synthesize(args.text, args.wav), ensure_ascii=False))

if __name__ == '__main__':
    main()
