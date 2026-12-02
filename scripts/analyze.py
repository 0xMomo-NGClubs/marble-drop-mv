#!/usr/bin/env python3
"""音频 → 节拍 / 起音点 / 能量曲线（只依赖 numpy + ffmpeg）。

    python3 analyze.py <音频> -o work/beats.json [--bpm 137] [--plot work/beats.png]

输出 JSON：
  duration  时长（秒）
  bpm       估计的速度
  beats     每一拍的时间（动态规划跟拍，已对齐到起音峰）
  grid      拍 + 半拍(+四分之一拍) 网格点：{t, level(0=拍 1=半拍 2=四分之一拍), s(起音强度 0~1), lo(低频强度), bar}
  energy    每 0.5 秒的响度（0~1），用来看段落强弱
  onsets    所有明显起音峰 [{t, s}]
"""
import argparse, json, subprocess, sys
import numpy as np

SR = 22050
HOP = 221          # ≈10 ms
NFFT = 2048
LATENCY = 0.0265   # 谱通量峰比真实起音早这么多（scripts 里用合成敲击声标定：偏差 < 3 ms）


def load(path):
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', path, '-ac', '1', '-ar', str(SR), '-f', 'f32le', '-'],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32).astype(np.float64)


def stft_mag(x):
    n = 1 + (len(x) - NFFT) // HOP
    win = np.hanning(NFFT)
    out = np.empty((n, NFFT // 2 + 1), dtype=np.float32)
    for a in range(0, n, 4096):
        b = min(n, a + 4096)
        idx = np.arange(a, b)[:, None] * HOP + np.arange(NFFT)[None, :]
        out[a:b] = np.abs(np.fft.rfft(x[idx] * win, axis=1))
    return out


def mel_bank(nb=40, fmin=30.0, fmax=SR / 2):
    mel = lambda f: 2595 * np.log10(1 + f / 700)
    imel = lambda m: 700 * (10 ** (m / 2595) - 1)
    edges = imel(np.linspace(mel(fmin), mel(fmax), nb + 2))
    freqs = np.linspace(0, SR / 2, NFFT // 2 + 1)
    fb = np.zeros((nb, len(freqs)), dtype=np.float32)
    for i in range(nb):
        l, c, r = edges[i:i + 3]
        fb[i] = np.clip(np.minimum((freqs - l) / (c - l), (r - freqs) / (r - c)), 0, None)
    return fb, edges[1:-1]


def smooth(v, n):
    if n <= 1:
        return v
    k = np.hanning(n + 2)[1:-1]
    return np.convolve(v, k / k.sum(), mode='same')


def flux(M, lag=2):
    d = M[lag:] - M[:-lag]
    f = np.maximum(d, 0).mean(axis=1)
    return np.concatenate([np.zeros(lag), f])


def local_norm(env, fps, win=4.0):
    """除以滑动平均，让安静段落里的起音也显眼。"""
    n = int(win * fps) | 1
    k = np.ones(n) / n
    mean = np.convolve(env, k, mode='same')
    return env / (mean + 0.15 * env.mean() + 1e-9)


def estimate_tempo(env, fps, lo=60, hi=200, prior=120.0):
    e = env - env.mean()
    n = len(e)
    ac = np.fft.irfft(np.abs(np.fft.rfft(e, 2 * n)) ** 2)[:n]
    ac /= ac[0] + 1e-9
    best, cands = None, []
    for bpm in np.arange(lo, hi, 0.05):
        lag = 60 * fps / bpm
        # 自相关在 1、2、3、4 倍周期处取线性插值的和（梳状）
        s = 0.0
        for m, w in ((1, 1.0), (2, 0.8), (3, 0.5), (4, 0.6)):
            p = lag * m
            i = int(p)
            if i + 1 >= n:
                break
            s += w * (ac[i] * (1 - (p - i)) + ac[i + 1] * (p - i))
        s *= np.exp(-0.5 * (np.log2(bpm / prior) / 0.9) ** 2)
        cands.append((s, bpm))
        if best is None or s > best[0]:
            best = (s, bpm)
    return best[1]


def track_beats(env, fps, bpm, tight=100.0):
    """Ellis 2007 动态规划跟拍。"""
    period = 60 * fps / bpm
    n = len(env)
    score = env.copy()
    back = -np.ones(n, dtype=np.int64)
    lo, hi = int(round(period * 0.5)), int(round(period * 2))
    offs = np.arange(-hi, -lo + 1)
    pen = -tight * (np.log(-offs / period)) ** 2
    for i in range(hi, n):
        cand = score[i + offs] + pen
        j = int(np.argmax(cand))
        if cand[j] > 0:
            score[i] = env[i] + cand[j]
            back[i] = i + offs[j]
    # 末尾：最后两个周期里分数最高的
    tail = int(n - 2 * period)
    i = tail + int(np.argmax(score[tail:]))
    beats = []
    while i >= 0:
        beats.append(i)
        i = back[i]
    return np.array(beats[::-1])


def regularize(bt, dur):
    """局部线性拟合（±8 拍）让拍点平滑，再向两头外推铺满全曲。"""
    n = len(bt)
    idx = np.arange(n)
    out = np.empty(n)
    for i in range(n):
        a, b = max(0, i - 8), min(n, i + 9)
        p = np.polyfit(idx[a:b], bt[a:b], 1)
        out[i] = np.polyval(p, i)
    per0 = np.median(np.diff(out[:16]))
    per1 = np.median(np.diff(out[-16:]))
    head = []
    t = out[0] - per0
    while t > 0.02:
        head.append(t); t -= per0
    tail = []
    t = out[-1] + per1
    while t < dur - 0.02:
        tail.append(t); t += per1
    return np.concatenate([head[::-1], out, tail])


def peak_near(env, fps, t, half):
    i0 = int(round(t * fps))
    a, b = max(0, int(round((t - half) * fps))), min(len(env), int(round((t + half) * fps)) + 1)
    if b <= a:
        return 0.0, t
    j = a + int(np.argmax(env[a:b]))
    return float(env[j]), j / fps


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('audio')
    ap.add_argument('-o', '--out', default='beats.json')
    ap.add_argument('--bpm', type=float, default=0, help='已知速度就填，省得估错成一半 / 两倍')
    ap.add_argument('--prior', type=float, default=120, help='速度先验中心（默认 120）')
    ap.add_argument('--plot', default='')
    a = ap.parse_args()

    x = load(a.audio)
    dur = len(x) / SR
    # 前面垫半个窗，让第 i 帧的中心正好在 i*HOP；LATENCY 是用合成的敲击声标定出来的检测延迟
    x0 = x
    x = np.concatenate([np.zeros(NFFT // 2), x, np.zeros(NFFT)])
    fps = SR / HOP
    S = stft_mag(x)
    fb, centers = mel_bank()
    M = np.log1p(100 * (S @ fb.T))
    env_all = flux(M)
    env_lo = flux(M[:, centers < 180])
    env_hi = flux(M[:, centers > 3000])
    env = smooth(env_all, 3)
    envn = local_norm(env, fps)
    envn = envn / (np.percentile(envn, 99.5) + 1e-9)

    bpm = a.bpm or estimate_tempo(smooth(env_all, 5), fps, prior=a.prior)
    bi = track_beats(envn / (envn.std() + 1e-9), fps, bpm)
    beats = regularize(bi / fps, dur - LATENCY)     # 这里还是“检测时间”，输出时统一加 LATENCY
    bpm_real = 60 / np.median(np.diff(beats))

    lo_n = env_lo / (np.percentile(env_lo, 99.5) + 1e-9)
    hi_n = env_hi / (np.percentile(env_hi, 99.5) + 1e-9)

    # 响度曲线
    fr = 0.5
    hop_e = int(SR * fr)
    rms = np.array([np.sqrt(np.mean(x0[i:i + hop_e] ** 2)) for i in range(0, len(x0) - hop_e, hop_e)])
    db = 20 * np.log10(rms + 1e-6)
    en = np.clip((db - (db.max() - 36)) / 36, 0, 1)

    # 小节相位：按 4 拍一组，低频能量最大的那一相当作第 1 拍
    lo_at = np.array([peak_near(lo_n, fps, t, 0.05)[0] for t in beats])
    phase = int(np.argmax([lo_at[p::4].sum() for p in range(4)]))

    # 每 50 ms 的响度（相对全曲最响处的 dB），用来判断开头 / 结尾是不是静音
    hop_l = int(SR * 0.05)
    lrms = np.array([np.sqrt(np.mean(x0[i:i + hop_l] ** 2)) for i in range(0, len(x0) - hop_l, hop_l)])
    ldb = 20 * np.log10(lrms / (np.percentile(lrms, 99) + 1e-9) + 1e-6)
    loud = lambda t: float(ldb[min(len(ldb) - 1, max(0, int(t / 0.05)))])

    grid = []
    for i in range(len(beats)):
        t0 = beats[i]
        t1 = beats[i + 1] if i + 1 < len(beats) else t0 + (beats[i] - beats[i - 1])
        for q in range(4):
            t = t0 + (t1 - t0) * q / 4
            if t + LATENCY >= dur - 0.02:
                continue
            level = 0 if q == 0 else (1 if q == 2 else 2)
            half = 0.045 if level < 2 else 0.035
            s, tp = peak_near(envn, fps, t, half)
            grid.append({
                't': round(t + LATENCY, 4), 'tp': round(tp + LATENCY, 4), 'level': level,
                's': round(min(1.0, s), 3),
                'lo': round(min(1.0, peak_near(lo_n, fps, t, half)[0]), 3),
                'hi': round(min(1.0, peak_near(hi_n, fps, t, half)[0]), 3),
                'db': round(max(loud(t + LATENCY), loud(t + LATENCY + 0.05)), 1),
                'beat': i, 'bar': (i - phase) // 4, 'pos': (i - phase) % 4,
            })
    # 静音里的网格点不算起音（局部归一化会把底噪放大）
    for g in grid:
        if g['db'] < -42:
            g['s'] = g['lo'] = g['hi'] = 0.0
    audible = [g for g in grid if g['level'] < 2 and g['db'] > -36 and g['s'] >= 0.2]
    first = audible[0]['t'] if audible else 0.0
    last = audible[-1]['t'] if audible else dur

    # 独立起音峰
    w = 4
    onsets = []
    for i in range(w, len(envn) - w):
        if envn[i] > 0.12 and envn[i] == envn[i - w:i + w + 1].max():
            onsets.append({'t': round(i / fps + LATENCY, 3), 's': round(min(1.0, float(envn[i])), 3)})

    out = {
        'audio': a.audio, 'duration': round(dur, 3), 'bpm': round(float(bpm_real), 3), 'bpm_est': round(float(bpm), 2),
        'first': first, 'last': last,
        'beats': [round(float(t) + LATENCY, 4) for t in beats], 'grid': grid, 'onsets': onsets,
        'energy': {'step': fr, 'v': [round(float(v), 3) for v in en]},
    }
    with open(a.out, 'w') as f:
        json.dump(out, f, ensure_ascii=False)
    off = np.array([g['tp'] - g['t'] for g in grid if g['level'] == 0 and g['s'] > 0.3])
    print(f'duration {dur:.2f}s  bpm {bpm_real:.2f} (est {bpm:.2f})  beats {len(beats)}  grid {len(grid)}  onsets {len(onsets)}')
    print(f'第一个可听见的拍点 {first:.2f}s，最后一个 {last:.2f}s')
    print(f'拍点与起音峰的偏差：均值 {off.mean() * 1000:+.1f} ms，标准差 {off.std() * 1000:.1f} ms（{len(off)} 个强拍）')
    print('能量（每 10 秒）：' + ' '.join(f'{np.mean(en[i:i + 20]):.2f}' for i in range(0, len(en), 20)))


if __name__ == '__main__':
    main()
