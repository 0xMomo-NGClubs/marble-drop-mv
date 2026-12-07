#!/usr/bin/env python3
"""开源 CTC 强制逐字对齐（可选，基于 torchaudio MMS_FA + pypinyin）。

    python3 ctc_align.py <工程目录> --lines work/ctc_input.json --out work/ctc_aligned.json

复用 vocals.py 在 --separate 时已经建好的隔离 venv（已含 torch + torchaudio，只需额外装纯 Python 的 pypinyin）。
相比纯起音吸附或收费软件 EdgeSpeak，即使只有逐行 LRC（没有酷狗/网易云逐字歌词）、或是冷门歌/翻唱/剪辑版，
也能在分离后的干净人声 work/vocals.wav 上直接做 ±10 ms 级逐字强制对齐 + 元音起音吸附。
"""
import argparse
import json
import os
import re
import subprocess
import sys
import wave
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import vocals as voc_mod

VOWELS = set('aeiou')
SOFT_FRICATIVE_INITIALS = {'h', 's', 'x', 'f', 'c', 'z', 'r'}
STRIP_PUNCT = re.compile(r"[^\w\u3400-\u9fff\u3040-\u30ff\uac00-\ud7af]+")


def ensure_runtime():
    try:
        import numpy  # noqa: F401
        import torch  # noqa: F401
        import torchaudio  # noqa: F401
        import pypinyin  # noqa: F401
        return True
    except ImportError:
        return False


def load_wav_mono(path: Path) -> tuple:
    import numpy as np

    with wave.open(str(path), 'rb') as wf:
        sr = wf.getframerate()
        ch = wf.getnchannels()
        sw = wf.getsampwidth()
        raw = wf.readframes(wf.getnframes())
    if sw == 2:
        data = np.frombuffer(raw, dtype='<i2').astype(np.float32) / 32768.0
    else:
        raw_f = subprocess.run(
            ['ffmpeg', '-v', 'error', '-i', str(path), '-ac', '1', '-ar', '44100', '-f', 'f32le', '-'],
            capture_output=True, check=True,
        ).stdout
        return np.frombuffer(raw_f, dtype=np.float32).copy(), 44100
    if ch > 1:
        data = data.reshape(-1, ch).mean(axis=1)
    return data, sr


def normalize_env(env):
    import numpy as np

    p99 = float(np.percentile(env, 99.2)) if len(env) else 0.0
    if p99 <= 1e-9:
        return np.zeros_like(env, dtype=np.float32)
    return np.clip(env / p99, 0.0, 1.5).astype(np.float32)


def compute_vocal_envelopes(vocals_mono, sr: int, hop: int = 128, nfft: int = 1024):
    """纯 numpy 高分辨率（~2.9 ms）人声谱通量与 RMS 差分包络，用于元音起音吸附。"""
    import numpy as np

    pad = nfft // 2
    x = np.concatenate([np.zeros(pad, dtype=np.float32), vocals_mono, np.zeros(nfft, dtype=np.float32)])
    n = max(1, 1 + (len(x) - nfft) // hop)
    win = np.hanning(nfft).astype(np.float32)

    rms = np.empty(n, dtype=np.float32)
    flux = np.zeros(n, dtype=np.float32)
    prev_mag = None

    for a in range(0, n, 2048):
        b = min(n, a + 2048)
        idx = np.arange(a, b)[:, None] * hop + np.arange(nfft)[None, :]
        fr = x[idx] * win
        rms[a:b] = np.sqrt(np.mean(fr * fr, axis=1) + 1e-12)
        mag = np.log1p(200.0 * np.abs(np.fft.rfft(fr, axis=1))).astype(np.float32)
        if prev_mag is not None:
            diff0 = np.maximum(mag[0] - prev_mag, 0.0).mean()
            flux[a] = diff0
        if b - a > 1:
            flux[a + 1:b] = np.maximum(mag[1:] - mag[:-1], 0.0).mean(axis=1)
        prev_mag = mag[-1]

    v_flux = normalize_env(flux)
    v_rms_diff = normalize_env(np.maximum(0.0, np.diff(rms, prepend=rms[0])))
    times = (np.arange(n, dtype=np.float64) * hop) / float(sr)
    return v_flux, v_rms_diff, times


def unit_to_mms_token(unit_text: str, valid_chars: set) -> str:
    from pypinyin import Style, lazy_pinyin

    clean = STRIP_PUNCT.sub('', unit_text).strip()
    if not clean:
        return 'a'
    # ASCII / Latin word directly lowercased
    ascii_letters = ''.join(ch for ch in clean.lower() if ch in valid_chars)
    if ascii_letters and not re.search(r'[\u3400-\u9fff]', clean):
        return ascii_letters
    # Chinese character(s) -> pinyin romanization
    py_list = lazy_pinyin(clean, style=Style.NORMAL, errors='default')
    raw = ''.join(py_list).lower().replace('ü', 'u').replace('v', 'u')
    tok = ''.join(ch for ch in raw if ch in valid_chars)
    return tok if tok else 'a'


def align_line(
    vocals_mono,
    sr: int,
    units: list,
    win_start: float,
    win_end: float,
    bundle,
    model,
    tokenizer,
    aligner,
    valid_chars: set,
    v_flux,
    v_rms_diff,
    v_times,
    device: str,
) -> list:
    import numpy as np
    import torch
    import torchaudio

    if not units:
        return []

    dur = len(vocals_mono) / float(sr)
    s0 = max(0.0, float(win_start) - 0.45)
    s1 = min(dur, float(win_end) + 0.55)
    if s1 - s0 < 0.2:
        return []

    i0, i1 = int(round(s0 * sr)), int(round(s1 * sr))
    seg = vocals_mono[i0:i1]
    if len(seg) < int(0.18 * sr):
        return []

    wav_t = torch.from_numpy(seg.astype(np.float32)).unsqueeze(0)
    if sr != bundle.sample_rate:
        wav_t = torchaudio.functional.resample(wav_t, orig_freq=sr, new_freq=bundle.sample_rate)
    n_16k = wav_t.shape[1]

    transcript = [unit_to_mms_token(u['c'], valid_chars) for u in units]
    tokens = tokenizer(transcript)

    with torch.inference_mode():
        emission, _ = model(wav_t.to(device))
    em_cpu = emission[0].cpu()
    if em_cpu.shape[0] < len(transcript):
        return []
    token_spans = aligner(em_cpu, tokens)
    ratio = n_16k / float(em_cpu.shape[0]) / float(bundle.sample_rate)

    out = []
    for u, py_tok, spans in zip(units, transcript, token_spans):
        if not spans:
            out.append(None)
            continue
        c_start = s0 + spans[0].start * ratio
        c_end = s0 + spans[-1].end * ratio

        anchor_t = c_start
        if len(spans) > 1 and py_tok and py_tok[0] in SOFT_FRICATIVE_INITIALS:
            for idx_l, letter in enumerate(py_tok):
                if letter in VOWELS and idx_l < len(spans):
                    vowel_t = s0 + spans[idx_l].start * ratio
                    anchor_t = 0.35 * c_start + 0.65 * vowel_t
                    break

        snap_lo = max(s0, anchor_t - 0.035)
        snap_hi = min(s1, min(c_end + 0.015, anchor_t + 0.040))
        lo_i = int(np.searchsorted(v_times, snap_lo, side='left'))
        hi_i = int(np.searchsorted(v_times, snap_hi, side='right'))
        if hi_i > lo_i:
            sub_t = v_times[lo_i:hi_i]
            combined = 0.65 * v_flux[lo_i:hi_i] + 0.35 * v_rms_diff[lo_i:hi_i]
            dist_pen = np.exp(-0.5 * ((sub_t - anchor_t) / 0.028) ** 2)
            best_rel = int(np.argmax(combined * (0.45 + 0.55 * dist_pen)))
            t_hit = float(sub_t[best_rel])
            v_str = float(np.clip(v_flux[lo_i + best_rel], 0.1, 1.0))
        else:
            t_hit = float(anchor_t)
            v_str = 0.5

        score = float(np.mean([sp.score for sp in spans]))
        out.append({
            'c': u['c'],
            'pinyin': py_tok,
            't': round(t_hit, 4),
            'ctc_start': round(c_start, 4),
            'ctc_end': round(c_end, 4),
            'v': round(v_str, 3),
            'score': round(score, 3),
        })
    return out


def main():
    ap = argparse.ArgumentParser(description='开源 torchaudio MMS_FA 逐字强制对齐')
    ap.add_argument('project', help='工程目录')
    ap.add_argument('--lines', required=True, help='输入行与窗口 JSON')
    ap.add_argument('--out', required=True, help='输出对齐结果 JSON')
    a = ap.parse_args()

    proj = Path(a.project).resolve()
    if not ensure_runtime():
        if Path(sys.prefix).resolve() != voc_mod.VENV.resolve():
            py = voc_mod.ensure_venv(extra_pkgs=['pypinyin>=0.52.0'])
            sys.exit(subprocess.run([str(py), __file__, str(proj), '--lines', str(a.lines), '--out', str(a.out)]).returncode)
        sys.exit('缺少 torch / torchaudio / pypinyin，请先用 --separate 安装隔离环境')

    import numpy as np
    import torch
    import torchaudio

    voc_path = proj / 'work' / 'vocals.wav'
    if not voc_path.exists():
        sys.exit(f'找不到干净人声 {voc_path}，请先运行 vocals.py')

    lines_in = json.loads(Path(a.lines).read_text(encoding='utf-8'))
    vocals_mono, sr = load_wav_mono(voc_path)
    v_flux, v_rms_diff, v_times = compute_vocal_envelopes(vocals_mono, sr)

    device = 'cpu'
    if not os.environ.get('BALL_CPU'):
        if torch.cuda.is_available():
            device = 'cuda'
        elif hasattr(torch.backends, 'mps') and torch.backends.mps.is_available():
            # MMS_FA wav2vec2 convs run fast and cleanly on CPU or MPS; prefer CPU if MPS fails
            device = 'mps'

    print(f'加载开源强制对齐模型 torchaudio MMS_FA（{device}）…', flush=True)
    bundle = torchaudio.pipelines.MMS_FA
    model = bundle.get_model(with_star=False)
    model.eval()
    try:
        model = model.to(device)
        # Quick smoke test on tiny dummy tensor for MPS compatibility
        if device == 'mps':
            with torch.inference_mode():
                model(torch.zeros(1, 3200, device=device))
    except Exception as e:
        print(f'  MMS_FA {device} 不可用（{type(e).__name__}），回退到 CPU…', flush=True)
        device = 'cpu'
        model = model.to('cpu')

    tokenizer = bundle.get_tokenizer()
    aligner = bundle.get_aligner()
    valid_chars = {k for k in bundle.get_dict().keys() if len(k) == 1 and k.isalpha()}

    aligned_lines = []
    ok_chars = 0
    total_chars = 0
    scores = []
    for ln in lines_in:
        units = ln.get('units', [])
        total_chars += len(units)
        try:
            res = align_line(
                vocals_mono, sr, units,
                ln['win_start'], ln['win_end'],
                bundle, model, tokenizer, aligner, valid_chars,
                v_flux, v_rms_diff, v_times, device,
            )
        except Exception as e:
            print(f'  警告：CTC 对齐单句失败（{ln.get("text", "")[:12]}）：{type(e).__name__}: {e}')
            res = []
        for item in res:
            if item is not None:
                ok_chars += 1
                scores.append(item['score'])
        aligned_lines.append({
            'index': ln['index'],
            'text': ln['text'],
            'units': res,
        })

    avg_score = float(np.mean(scores)) if scores else 0.0
    out_data = {
        'engine': 'torchaudio.MMS_FA',
        'total_chars': total_chars,
        'aligned_chars': ok_chars,
        'avg_score': round(avg_score, 3),
        'lines': aligned_lines,
    }
    Path(a.out).write_text(json.dumps(out_data, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'CTC 强制对齐完成：{ok_chars}/{total_chars} 字（平均置信度 {avg_score:.2f}）→ {a.out}', flush=True)


if __name__ == '__main__':
    main()
