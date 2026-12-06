#!/usr/bin/env python3
"""听觉卡点校验音轨（纯 numpy + ffmpeg，无额外依赖）：
把 work/level.json 里每一次小球碰撞时刻合成多音色节拍提示音，叠加在原曲上输出 work/click_check.wav。
渲染视频前听 10 秒即可靠耳朵验证人声/鼓点卡点有没有漂移。

    python3 click_track.py <工程目录> [--out work/click_check.wav] [--offset-ms 0]
"""
import argparse
import json
import subprocess
import sys
import wave
from pathlib import Path
import numpy as np

SR = 44100


def load_stereo(path: Path, sr: int = SR) -> np.ndarray:
    raw = subprocess.run(
        ['ffmpeg', '-v', 'error', '-i', str(path), '-ac', '2', '-ar', str(sr), '-f', 'f32le', '-'],
        capture_output=True, check=True,
    ).stdout
    return np.frombuffer(raw, dtype=np.float32).reshape(-1, 2).copy()


def synthesize_click_track(audio_path: Path, hits: list, out_wav: Path, offset_ms: float = 0.0) -> int:
    mix = load_stereo(audio_path, SR) * 0.72
    n_samples = mix.shape[0]
    click_dur = int(0.042 * SR)
    t_arr = np.arange(click_dur, dtype=np.float32) / float(SR)
    decay = np.exp(-t_arr * 95.0)
    attack = np.minimum(1.0, t_arr / 0.0008)

    # Precompute 3 crisp timbres: vocal char (1520 Hz), strong/downbeat (1920 Hz), normal beat (1140 Hz)
    def make_click(freq: float, amp: float) -> np.ndarray:
        return (amp * attack * decay * (
            np.sin(2.0 * np.pi * freq * t_arr) + 0.3 * np.sin(2.0 * np.pi * freq * 2.01 * t_arr)
        )).astype(np.float32)

    tone_vocal = make_click(1520.0, 0.50)
    tone_heavy = make_click(1920.0, 0.54)
    tone_beat = make_click(1140.0, 0.44)

    count = 0
    for h in hits:
        ts = float(h['t']) + offset_ms / 1000.0
        idx = int(round(ts * SR))
        if idx < 0 or idx >= n_samples:
            continue
        if h.get('vocal'):
            click = tone_vocal
        elif h.get('level', 1) == 0 or h.get('acc', 0.0) >= 0.65:
            click = tone_heavy
        else:
            click = tone_beat
        end_idx = min(n_samples, idx + click_dur)
        seg = click[:end_idx - idx]
        mix[idx:end_idx, 0] += seg
        mix[idx:end_idx, 1] += seg
        count += 1

    peak = float(np.max(np.abs(mix))) if n_samples else 0.0
    if peak > 0.98:
        mix = mix / peak * 0.98
    pcm = (np.clip(mix, -1.0, 1.0) * 32767.0).astype('<i2')
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_wav), 'wb') as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())
    return count


def main():
    ap = argparse.ArgumentParser(description='合成多音色听觉验拍音频 work/click_check.wav')
    ap.add_argument('project', help='工程目录')
    ap.add_argument('--out', default='', help='输出 WAV 路径（默认 work/click_check.wav）')
    ap.add_argument('--offset-ms', type=float, default=0.0, help='全局微调偏移（毫秒）')
    a = ap.parse_args()

    proj = Path(a.project).resolve()
    plan = json.loads((proj / 'plan.json').read_text(encoding='utf-8'))
    lv_path = proj / 'work' / 'level.json'
    if not lv_path.exists():
        sys.exit(f'找不到 {lv_path}，请先运行 build.mjs 生成关卡')
    lv = json.loads(lv_path.read_text(encoding='utf-8'))
    audio = proj / plan['audio']
    out = Path(a.out).resolve() if a.out else proj / 'work' / 'click_check.wav'
    n = synthesize_click_track(audio, lv.get('hits', []), out, offset_ms=a.offset_ms)
    print(f'听觉验拍音轨：{n} 次碰撞提示音（人声 1520Hz / 重拍 1920Hz / 常规拍 1140Hz）→ {out}')


if __name__ == '__main__':
    main()
