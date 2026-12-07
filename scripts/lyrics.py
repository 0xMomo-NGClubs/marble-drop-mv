#!/usr/bin/env python3
"""真实歌词 + 人声时间线（通用版：不用任何语音识别 / 对齐模型）。

    python3 lyrics.py <工程目录> [--song 歌名] [--artist 歌手] [--lrc 文件.lrc] [--id lrclib的id]
                      [--text-source lrclib|kg|ne] [--separate] [--no-word] [--no-version] [--refetch]

做五件事：
  1. 找歌词（lyric_sources.py，做法参考 LDDC）：酷狗 KRC（一首歌拿好几份）、网易云 YRC 的逐字歌词 + lrclib 的逐行 LRC 同时搜，
     按歌名 / 歌手 / 时长打分挑歌；也可以用 --lrc 直接给（必须带时间轴）。繁体自动转成简体。
     搜到的全部候选存 work/lyric_sources.json，墙上显示的那一份存 work/lyrics.lrc（以后重跑直接用它，可以手改错字）。
  2. 人声信号。两档：
       · 默认（不装任何模型）：从整首歌里用信号处理粗略提出“像人声的部分”（左右声道一样的中置声 + 去掉敲击声），够用来找起音；
       · --separate（或者 work/vocals.wav 已经在）：用 Demucs 分离出干净人声（第一次要下载约 500 MB），人声卡点更准、
         还能认出剪辑版 / 变速版。
  3. 版本对齐（version_align.py）：拿「歌词说什么时候在唱」和「音频里人声什么时候响、什么时候起音」对一对，
     认出整体偏移、变速；有干净人声时还能认出少了一段。
  4. 逐字歌词定节奏：每一份逐字歌词（KRC / YRC）逐句微调偏移，让它的字落在人声起音上；几份取中位数。
     没有逐字歌词时，按这一句里的人声起音给每个字分配位置（准头差一截）。
  5. 人声起音：把每个字吸附到最近的起音上；同一句歌词唱了几遍的互相校对。

输出：
  work/lyrics.json  { song, artist, source, word_source, version, mode, lines:[{t0,t1,text,units:[{c,t,t1,snap}]}], onsets:[[t,强度,有字]…], windows:[[t0,t1]…] }
                    —— 画面上逐句显示歌词；有人声的地方小球踩 onsets（人声起音）而不是鼓点
  work/lyrics.md    每小节一行：时间 | 低中高频能量 | 这一小节唱的词，分段用；开头写着版本对齐的结论
"""
import argparse, difflib, json, re, subprocess, sys
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lyric_sources as ls
import version_align as va
from hanzi import to_simplified

SR, HOP, NFFT = 22050, 221, 1024
FPS = SR / HOP


def tokenize(text):
    """显示单位：汉字 / 假名一个字一个单位，拉丁字母按单词；标点并到前一个单位，空格保留为间隔。"""
    units = []
    for m in re.finditer(r"[\u3400-\u9fff\u3040-\u30ff\uac00-\ud7af]|[A-Za-z0-9À-ÿ']+|\s+|.", text):
        s = m.group(0)
        if s.isspace():
            if units:
                units[-1]['gap'] = True
        elif re.match(r"[\u3400-\u9fff\u3040-\u30ff\uac00-\ud7af]|[A-Za-z0-9À-ÿ']", s):
            units.append({'c': s})
        elif units:
            units[-1]['c'] += s
    return units


# ------------------------------------------------------------------ 音频

def load(path, sr=SR):
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(path), '-ac', '1', '-ar', str(sr), '-f', 'f32le', '-'], capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32).astype(np.float64)


def mel_bank(nb, fmin, fmax):
    mel = lambda f: 2595 * np.log10(1 + f / 700)
    imel = lambda m: 700 * (10 ** (m / 2595) - 1)
    e = imel(np.linspace(mel(fmin), mel(fmax), nb + 2))
    fr = np.linspace(0, SR / 2, NFFT // 2 + 1)
    fb = np.zeros((nb, len(fr)), dtype=np.float32)
    for i in range(nb):
        l, c, r = e[i:i + 3]
        fb[i] = np.clip(np.minimum((fr - l) / (c - l), (r - fr) / (r - c)), 0, None)
    return fb


def _frames(x):
    x = np.concatenate([np.zeros(NFFT // 2), x, np.zeros(NFFT)])
    n = 1 + (len(x) - NFFT) // HOP
    win = np.hanning(NFFT)
    for a in range(0, n, 4096):
        b = min(n, a + 4096)
        yield a, b, x[np.arange(a, b)[:, None] * HOP + np.arange(NFFT)[None, :]] * win


def clean_frames(x):
    """干净人声（单声道）→ (每帧 48 个 mel 频带的对数谱, 每帧响度)。只看 90–2800 Hz 的元音能量。"""
    fb = mel_bank(48, 90, 2800)
    ref = max(np.percentile(np.abs(x), 99.9) * 60, 1e-6)
    Ls, rms = [], []
    for a, b, fr in _frames(x):
        rms.append(np.sqrt((fr ** 2).mean(1)))
        Ls.append(np.log1p(300 * (np.abs(np.fft.rfft(fr, axis=1)).astype(np.float32) @ fb.T) / ref))
    return np.concatenate(Ls), np.concatenate(rms)


def mix_frames(path, bar=0.0):
    """没有分离人声时，从整首歌里粗略提出“像人声的部分”（bar = 一小节多少秒）：
      · 人声几乎都在正中间（左右声道一样），吉他、合成器、混响多半左右不一样 → 只留左右一致的成分；
      · 伴奏是一小节一小节重复的，人声不重复 → 每一帧减掉“前后各 4 小节同一个位置”的中位数（REPET 的做法）。
    留下来的还混着一些不重复的中置乐器，但元音起音在里面是最显眼的。实测能找回八成左右的人声起音，
    同时混进不少伴奏的起音——所以这一档只够“在逐字歌词给的位置附近找起音”，不够用来判断剪辑版。返回值和 clean_frames 一样。"""
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(path), '-ac', '2', '-ar', str(SR), '-f', 'f32le', '-'], capture_output=True, check=True).stdout
    st = np.frombuffer(raw, dtype=np.float32).reshape(-1, 2).astype(np.float64)
    L, R = st[:, 0], st[:, 1]
    fb = mel_bank(48, 90, 2800)
    ref = max(np.percentile(np.abs((L + R) / 2), 99.9) * 60, 1e-6)
    Ms = []
    for (a, b, fl), (_, _, fr) in zip(_frames(L), _frames(R)):
        Fl, Fr = np.fft.rfft(fl, axis=1), np.fft.rfft(fr, axis=1)
        sim = np.clip(2 * (Fl * np.conj(Fr)).real / (np.abs(Fl) ** 2 + np.abs(Fr) ** 2 + 1e-12), 0, 1)
        Ms.append((np.abs(Fl + Fr) / 2 * sim ** 2).astype(np.float32) @ fb.T)
    M = np.concatenate(Ms)
    n = len(M)
    if bar > 0 and n > 10 * bar * FPS:
        stack = []
        for m in (-4, -3, -2, -1, 1, 2, 3, 4):
            idx = np.round(np.arange(n) + m * bar * FPS).astype(int)
            ok = (idx >= 0) & (idx < n)
            stack.append(np.where(ok[:, None], M[np.clip(idx, 0, n - 1)], np.nan))
        bg = np.nanmedian(np.stack(stack), axis=0)
        M = M - np.minimum(np.where(np.isnan(bg), 0, bg), M)
    return np.log1p(300 * M / ref), np.sqrt((M ** 2).mean(1)) / 20


def flux_onsets(L, rms, loose=False):
    """起音：superflux（和前两帧“沿频率取最大”后的谱相比，颤音不会被当成起音）。
    用合成的谐波音标定过，检测时刻比真实起音早不到 3 ms。返回 [(t, 强度 0~1+)] 和每帧响度(dB)。"""
    n = len(L)
    flux = np.zeros(n)
    prev = L[:-2]
    mx = np.maximum(np.maximum(np.roll(prev, 1, axis=1), prev), np.roll(prev, -1, axis=1))
    flux[2:] = np.maximum(L[2:] - mx, 0).sum(1)
    f = flux / (np.percentile(flux, 99.5) + 1e-9)
    db = 20 * np.log10(rms / (np.percentile(rms, 99) + 1e-9) + 1e-6)
    w, m = int(0.05 * FPS), int(0.5 * FPS)
    avg = np.convolve(f, np.ones(2 * m + 1) / (2 * m + 1), mode='same')
    out = []
    for i in range(w, len(f) - w):
        if f[i] != f[i - w:i + w + 1].max():
            continue
        ok = (f[i] > avg[i] * 1.05 + 0.015 and db[min(len(db) - 1, i + 3)] > -42) if loose else (f[i] > avg[i] * 1.25 + 0.05 and db[min(len(db) - 1, i + 3)] > -38)
        if ok:
            out.append((i / FPS, float(f[i])))
    return out, db


def refine(units, cands, s=None, apply=True):
    """一句里每个字的“元音起点”（听感上这个字落下来的那一刻）。
    s[i]（默认 units[i]['s']）是这个字开口的大致时刻（含声母），元音起点在它之后 0–0.2 s：在这个窗口里找人声起音，
    字的顺序不能乱、一个起音只给一个字（动态规划）。找不到起音的字先空着，由调用方按典型延迟估。
    返回总分：每个字找到的起音越强、离“开口后 0.05 s”越近，分越高——同一句的几种时间估计，哪种和真实的人声起音更合得来，就看这个分。
    apply=False 只算分，不改 units。"""
    s = [u['s'] for u in units] if s is None else s
    cands = [c for c in cands if s[0] - 0.1 <= c[0] <= s[-1] + 0.3] if units else []
    n, m = len(units), len(cands)
    if not n:
        return 0.0
    best = np.zeros((n + 1, m + 1))
    back = np.zeros((n + 1, m + 1), dtype=np.int8)       # 1 = 字 i 用起音 j，2 = 字 i 没找到，3 = 跳过起音 j
    for i in range(1, n + 1):
        best[i, 0] = best[i - 1, 0]
        back[i, 0] = 2
        si = s[i - 1]
        for j in range(1, m + 1):
            t, v = cands[j - 1]
            opt, bk = best[i, j - 1], 3
            if best[i - 1, j] > opt:
                opt, bk = best[i - 1, j], 2
            lag = t - si
            if -0.05 <= lag <= 0.22 and v >= 0.08:
                g = 0.3 + min(v, 1.0) - 0.5 * ((lag - 0.05) / 0.11) ** 2
                if g > 0 and best[i - 1, j - 1] + g > opt:
                    opt, bk = best[i - 1, j - 1] + g, 1
            best[i, j], back[i, j] = opt, bk
    i, j = n, m
    while apply and i > 0:
        bk = back[i, j]
        if bk == 1:
            units[i - 1]['t'] = cands[j - 1][0]
            units[i - 1]['v'] = cands[j - 1][1]
            i -= 1; j -= 1
        elif bk == 2:
            i -= 1
        else:
            j -= 1
    return float(best[n, m])


def consensus(lines, cands, bt):
    """同一句歌词唱了好几遍（副歌）时，每个字相对拍点的位置应该一样。哪一遍和别的对不上（差 60 ms 以上），
    就按“起音最强的那一遍”的位置，到这一遍里重新找起音；找不到就先空着（后面按格点估）。返回改了几个字。"""
    bt = np.asarray(bt)
    beat = float(np.median(np.diff(bt)))
    ct = np.array([c[0] for c in cands])
    groups = {}
    for ln in lines:
        groups.setdefault(''.join(u['c'] for u in ln['units']), []).append(ln)
    fixed = 0
    for key, grp in groups.items():
        if len(grp) < 2 or len(grp[0]['units']) < 4:
            continue
        # 每一遍的基准拍点：以第一遍为准，其余的平移整数拍
        ref = grp[0]
        s0 = np.array([u['s'] for u in ref['units']])
        i0 = int(np.argmin(np.abs(bt - s0[0])))
        bases = []
        for ln in grp:
            sv = np.array([u['s'] for u in ln['units']])
            if abs((sv[-1] - sv[0]) - (s0[-1] - s0[0])) > 0.6:      # 节奏明显不同的版本（比如尾声的快嘴）不参与
                bases.append(None)
                continue
            bases.append(bt[min(len(bt) - 1, max(0, i0 + int(round(float(np.median(sv - s0)) / beat))))])
        for k in range(len(ref['units'])):
            obs = [(ln['units'][k]['t'] - b, ln['units'][k].get('v', 0), ln) for ln, b in zip(grp, bases) if b is not None and 't' in ln['units'][k]]
            if not obs:
                continue
            best = max(obs, key=lambda o: o[1])[0]
            for ln, b in zip(grp, bases):
                if b is None:
                    continue
                u = ln['units'][k]
                if 't' in u and abs((u['t'] - b) - best) <= 0.06:
                    continue
                want = b + best
                j = int(np.argmin(np.abs(ct - want))) if len(ct) else -1
                lo = ln['units'][k - 1].get('t', -1e9) if k else -1e9
                hi = ln['units'][k + 1].get('t', 1e9) if k + 1 < len(ln['units']) else 1e9
                if j >= 0 and abs(ct[j] - want) <= 0.05 and lo + 0.05 < ct[j] < hi - 0.05:
                    u['t'], u['v'] = float(ct[j]), float(cands[j][1])
                    fixed += 1
                elif 't' not in u and lo + 0.05 < want < hi - 0.05:
                    u['t'], u['v'], u['est'] = float(want), 0.0, True
                    fixed += 1
    return fixed


def consistency(lines, bt):
    """自检：同一句歌词唱了两遍（副歌），每个字相对拍点的位置应该一样。bt = 全曲拍点。
    返回 (对比的字数, 差 < 60 ms 的比例, 中位差 ms)。"""
    bt = np.asarray(bt)
    beat = float(np.median(np.diff(bt)))
    seen, diffs = {}, []
    for ln in lines:
        key = ''.join(u['c'] for u in ln['units'])
        t = np.array([u['t'] for u in ln['units']])
        for o in seen.get(key, []):
            if len(o) == len(t) and len(t) >= 4 and abs((t[-1] - t[0]) - (o[-1] - o[0])) < 0.6:
                io = int(np.argmin(np.abs(bt - o[0])))
                it = min(len(bt) - 1, max(0, io + int(round(float(np.median(t - o)) / beat))))
                diffs += list((t - bt[it]) - (o - bt[io]))
        seen.setdefault(key, []).append(t)
    if not diffs:
        return 0, 0.0, 0.0
    d = np.abs(np.array(diffs))
    return len(d), float((d < 0.06).mean()), float(np.median(d) * 1000)


def env_curve(cands, n):
    """起音 → 一条平滑的曲线（每个起音一个 ±50 ms 的鼓包），用来给一整句试偏移。"""
    imp = np.zeros(n)
    for t, v in cands:
        i = int(round(t * FPS))
        if 0 <= i < n:
            imp[i] = max(imp[i], min(1.0, v) + 0.2)
    k = np.exp(-0.5 * (np.arange(-20, 21) / (0.05 * FPS)) ** 2)
    return np.convolve(imp, k, 'same')


def line_shift(s, env, center=0.0, half=0.45, pull=0.5):
    """一句逐字歌词整体挪多少（center ± half 秒），它的字才最贴着人声起音（元音起点大约在字开口后 0.05 s）。
    pull：离 center 越远扣分越多（一句里字和字的间隔差不多时，整句错开一个字也能对上一大半，要靠这个拉住）。
    返回 (偏移, 每个字的平均得分)。"""
    s = np.asarray(s)
    best = (-1e9, center)
    for d in np.arange(center - half, center + half + 1e-9, 0.01):
        ii = np.round((s + d + 0.05) * FPS).astype(int)
        ok = (ii >= 0) & (ii < len(env))
        sc = float(env[ii[ok]].sum()) / len(s) - pull * abs(d - center)
        if sc > best[0]:
            best = (sc, float(d))
    return best[1], best[0] + pull * abs(best[1] - center)


def spread(n, cands, t0, t1):
    """没有逐字歌词的一句：时间窗 [t0, t1] 里有 m 个人声起音、这一句有 n 个字，按顺序给每个字挑一个起音（动态规划：
    起音越强越好，离“平均分布的位置”越近越好）。返回每个字开口的大致时刻（没挑到起音的按前后的字内插）。"""
    c = [(t, v) for t, v in cands if t0 - 0.25 <= t <= t1 + 0.05 and v >= 0.08]
    if n == 1 or len(c) < 2:
        a = c[0][0] - 0.05 if c else t0
        return [a + (t1 - a) * k / n for k in range(n)]
    a, b = c[0][0], min(c[-1][0], c[0][0] + 0.7 * n)
    x = [a + (b - a) * k / (n - 1) for k in range(n)]
    sig = max(0.12, 0.6 * (b - a) / (n - 1))
    m = len(c)
    best = np.zeros((n + 1, m + 1))
    back = np.zeros((n + 1, m + 1), dtype=np.int8)
    for i in range(1, n + 1):
        best[i, 0], back[i, 0] = best[i - 1, 0], 2
        for j in range(1, m + 1):
            opt, bk = best[i, j - 1], 3
            if best[i - 1, j] > opt:
                opt, bk = best[i - 1, j], 2
            g = 0.3 + min(c[j - 1][1], 1.0) - 0.5 * ((c[j - 1][0] - x[i - 1]) / sig) ** 2
            if g > 0 and best[i - 1, j - 1] + g > opt:
                opt, bk = best[i - 1, j - 1] + g, 1
            best[i, j], back[i, j] = opt, bk
    got = [None] * n
    i, j = n, m
    while i > 0:
        bk = back[i, j]
        if bk == 1:
            got[i - 1] = c[j - 1][0] - 0.05
            i -= 1; j -= 1
        elif bk == 2:
            i -= 1
        else:
            j -= 1
    known = [(k, g) for k, g in enumerate(got) if g is not None]
    for k in range(n):
        if got[k] is None:
            lo = max((q for q in known if q[0] < k), default=None, key=lambda q: q[0])
            hi = min((q for q in known if q[0] > k), default=None, key=lambda q: q[0])
            if lo and hi:
                got[k] = lo[1] + (hi[1] - lo[1]) * (k - lo[0]) / (hi[0] - lo[0])
            else:
                got[k] = x[k] - 0.05
    for k in range(1, n):
        got[k] = max(got[k], got[k - 1] + 0.05)
    return got


# ------------------------------------------------------------------ 主流程

def src_lines(c, keep_traditional=False):
    """候选歌词 → 版本对齐用的行：{ t, e, text, toks: [(比对单位, 这个字在歌词时间轴上的时间 或 None)] }。比对单位一律用简体。"""
    wt = [ls.word_tokens(l) if c['kind'] == 'word' else [] for l in c['lines']]
    strs = [l['text'] for l in c['lines']] + [tok for w in wt for _, _, tok in w]
    simp = to_simplified('\n'.join(strs)).split('\n')
    simp = simp if len(simp) == len(strs) else strs
    out, pos = [], len(c['lines'])
    for n, l in enumerate(c['lines']):
        if c['kind'] == 'word':
            toks = []
            for a, _, _ in wt[n]:
                k = va.keys_of(simp[pos])
                pos += 1
                if k:
                    toks.append((k[0], a))
        else:
            toks = [(k, None) for k in va.keys_of(simp[n])]
        out.append({'t': l['t'], 'e': l['e'], 'text': l['text'] if keep_traditional else simp[n], 'toks': toks})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('project')
    ap.add_argument('--song', default='')
    ap.add_argument('--artist', default='')
    ap.add_argument('--lrc', default='', help='自己给一份带时间轴的歌词（LRC）')
    ap.add_argument('--id', default='', help='指定 lrclib 的歌词 id')
    ap.add_argument('--text-source', default='', choices=['', 'lrclib', 'kg', 'ne'], help='墙上的歌词用哪个来源')
    ap.add_argument('--separate', action='store_true', help='用 Demucs 分离人声（第一次下载约 500 MB），人声卡点更准')
    ap.add_argument('--align', default='onset', choices=['onset', 'ctc'], help='人声逐字对齐：onset = 起音吸附（默认）；ctc = 开源 torchaudio MMS_FA 强制对齐（自动启用 --separate）')
    ap.add_argument('--no-word', action='store_true', help='不用逐字歌词')
    ap.add_argument('--no-version', action='store_true', help='不做版本对齐，照歌词自带的时间')
    ap.add_argument('--keep-traditional', action='store_true')
    ap.add_argument('--refetch', action='store_true', help='忽略已有的 work/lyrics.lrc 和 work/lyric_sources.json 重新搜')
    a = ap.parse_args()
    proj = Path(a.project).resolve()
    plan_path = proj / 'plan.json'
    plan = json.loads(plan_path.read_text())
    song, artist = a.song or plan.get('title', ''), a.artist or plan.get('artist', '')
    beats = json.loads((proj / 'work/beats.json').read_text())
    dur = beats['duration']
    audio = proj / plan['audio']
    work = proj / 'work'

    # 1. 歌词候选
    raw_path, cache = work / 'lyrics.lrc', work / 'lyric_sources.json'
    fresh = a.refetch or a.id or a.text_source
    pinned = None       # 墙上显示的歌词已经定了（用户给的文件，或者上次存下来的 work/lyrics.lrc）
    if a.lrc:
        pinned = (Path(a.lrc).expanduser().read_text(), f'文件 {Path(a.lrc).name}')
    elif raw_path.exists() and not fresh:
        pinned = (raw_path.read_text(), '已有的 work/lyrics.lrc')
    cands = []
    if cache.exists() and not a.refetch and not a.id:
        c = json.loads(cache.read_text())
        if c.get('song') == song and c.get('artist') == artist:
            cands = [x for x in c['cands'] if x['src'] in ls.SOURCES]
            print('歌词候选（上次搜到的，--refetch 重新搜）：' + '、'.join(f'{x["ref"]}（{ {"word": "逐字", "line": "逐行", "text": "纯文本"}[x["kind"]] }）' for x in cands))
    if not cands and song:
        print(f'搜歌词：{song} — {artist or "?"}')
        try:
            cands = ls.fetch_all(song, artist, dur, lrclib_id=a.id or None)
        except Exception as e:
            print(f'  搜歌词出错（{type(e).__name__}: {e}）')
        if cands:
            cache.write_text(json.dumps({'song': song, 'artist': artist, 'cands': cands}, ensure_ascii=False))
    if not pinned and not cands:
        sys.exit('先告诉我歌名和歌手：--song 歌名 --artist 歌手（或写进 plan.json 的 title / artist）' if not song else
                 '三个来源都没搜到歌词。可以：换个写法再搜（--song / --artist），或把带时间轴的歌词存成 .lrc 用 --lrc 给我；'
                 '纯音乐 / 不要歌词就跳过这一步（全部踩拍点）')

    # 2. 人声信号：有干净人声就用，没有就从整首歌里粗提
    voc = work / 'vocals.wav'
    want_separate = a.separate or a.align == 'ctc'
    if want_separate and not voc.exists():
        r = subprocess.run([sys.executable, str(HERE / 'vocals.py'), str(proj)])
        if r.returncode or not voc.exists():
            print('人声分离没装成功（看上面的报错），先用不分离的默认模式继续')
    clean = voc.exists()
    if clean:
        print('人声信号：干净人声 work/vocals.wav')
        mel, rms = clean_frames(load(voc))
    else:
        print('人声信号：从整首歌里粗提（没有做人声分离）')
        mel, rms = mix_frames(audio, 240 / beats['bpm'])
    onset_cands, db = flux_onsets(mel, rms, loose=True)
    sig = va.signal(onset_cands, db, FPS, clean, None if clean else rms)
    env = env_curve(onset_cands, len(db))

    def voiced_end(t0, t1):
        """从 t0 起人声连着响到哪（中间停不到 0.6 s 的算连着），最多到 t1。"""
        i, j = max(0, int(t0 * FPS)), min(len(db), int(t1 * FPS))
        v = db[i:j] > -30
        last, quiet = i, 0
        for k in range(len(v)):
            if v[k]:
                last, quiet = i + k, 0
            else:
                quiet += 1
                if quiet > 0.6 * FPS and last > i + 0.3 * FPS:
                    break
        return max(t0 + 0.5, last / FPS)

    # 3. 版本对齐：每份歌词都换算到这份音频的时间上
    if pinned:
        parsed = ls.parse_lrc(pinned[0])
        if not any(t for _, t in parsed):
            sys.exit('歌词是空的（可能是纯音乐）：跳过这一步即可，全部踩拍点')
        if not any(t is not None for t, _ in parsed):
            sys.exit('这份歌词没有时间轴。通用版不带语音识别，没法给纯文本歌词定位：请换一份带时间轴的 LRC（形如 [01:23.45]歌词），'
                     '或者去掉 --lrc 让我自己搜')
        disp = {'src': 'file', 'ref': pinned[1], 'kind': 'line', 'lines': ls.drop_credits(ls.lrc_lines(parsed, dur), song, artist)}
        pool = [disp] + ([] if a.no_word else [c for c in cands if c['kind'] == 'word'])
    else:
        disp = None
        pool = [c for c in cands if c['kind'] != 'text']
    for c in pool:
        c['L'] = src_lines(c, a.keep_traditional)
    # 逐字歌词各自和音频对；只有逐行时间的歌词（墙上常用的那份）跟着最合得来的那份逐字歌词走，没有逐字歌词才自己对
    for c in pool:
        if c['kind'] == 'word':
            c['res'] = va.remap(c['L'], None if a.no_version else sig, dur, c.get('dur'))
    anchors = [c for c in pool if c['kind'] == 'word' and c['res']['ok']]
    # 哪一份逐字歌词最可信：换算过来的歌曲时长和这份音频对得上的优先，其次看它的字贴不贴着起音
    fits_dur = lambda c: not c.get('dur') or abs(dur - (c['res']['alpha'] * c['dur'] + (max(c['res']['blocks'], key=lambda b: b['n'])['D'] if c['res']['blocks'] else 0))) <= 3
    anchor = max(anchors, key=lambda c: (fits_dur(c), c['res']['q'])) if anchors else None
    for c in pool:
        if c['kind'] != 'word':
            c['res'] = (anchor and va.transfer(c['L'], anchor['L'], anchor['res'])) or va.remap(c['L'], None if a.no_version else sig, dur, c.get('dur'))
    if disp is None:
        # 墙上显示哪一份：lrclib（断句带空格）→ 酷狗 → 网易云；和这份音频明显对不上的往后排
        order = sorted(pool, key=lambda c: (c['src'] != a.text_source, ['lrclib', 'kg', 'ne'].index(c['src'])))
        usable = [c for c in order if c['res']['insts']]
        if not usable:
            sys.exit('搜到的歌词都没有时间轴；请用 --lrc 提供带时间轴的歌词')
        best_f = max(c['res']['f'] for c in usable)
        disp = usable[0] if a.text_source and usable[0]['src'] == a.text_source else next(c for c in usable if c['res']['f'] >= best_f - 0.08)
        if disp is not usable[0]:
            print(f'  {usable[0]["ref"]} 的歌词和这份音频对不上（对上 {usable[0]["res"]["f"]:.0%}），改用 {disp["ref"]}（{disp["res"]["f"]:.0%}）')
        mmss = lambda t: f'[{int(t // 60):02d}:{t % 60:05.2f}]'
        raw_path.write_text('\n'.join(mmss(l['t']) + l['text'] for l in disp['lines']) + '\n')
    else:
        raw_path.write_text(pinned[0])
    source, L, res = disp['ref'], disp['L'], disp['res']
    if not res['insts']:
        sys.exit('歌词没有时间轴；请用 --lrc 提供带时间轴的歌词')
    n_lines = len(res['insts'])
    print(f'歌词来源：{source}；{n_lines} 句')
    version = {'ok': bool(res['ok']), 'text': va.describe(res, L) if not a.no_version else '没做版本对齐（--no-version），照歌词自带的时间', 'alpha': res['alpha'], 'blocks': res['blocks'],
               'dropped': [L[i]['text'] for i in res['dropped']], 'repeated': [], 'match': res['f']}
    # 时长对不上的提醒：通用版只认得出整体偏移和变速，认不出“中间少了一段 / 多唱一遍”
    ref_c = anchor or (disp if disp.get('dur') else None)
    if ref_c and ref_c.get('dur') and res['ok']:
        D0 = max(ref_c['res']['blocks'], key=lambda b: b['n'])['D'] if ref_c['res']['blocks'] else 0.0
        gap = dur - (ref_c['res']['alpha'] * ref_c['dur'] + D0)
        if abs(gap) > 5:
            how = '长' if gap > 0 else '短'
            version['warn'] = (f'这份音频比歌词对应的那个版本{how} {abs(gap):.0f} 秒（已经换算过速度和偏移），多半是剪辑版 / 现场版：通用版认不出中间少了一段或多唱了一遍，'
                               f'墙上的歌词从对不上的地方起会错位。请和用户确认音频版本，或用 --lrc 给一份和这份音频对应的歌词' if clean else
                               f'这份音频比歌词对应的那个版本{how} {abs(gap):.0f} 秒，可能是前奏长短不一样，也可能是剪辑版。不做人声分离认不准这种偏移，歌词和人声卡点多半是错位的：'
                               f'先装人声分离再跑一次（python3 lyrics.py <工程目录> --separate，约 500 MB），还对不上就用 --lrc 给一份和这份音频对应的歌词')
            version['text'] += '；⚠ ' + version['warn']
    if res['ok'] and 'warn' not in version and (len(res['dropped']) >= 3 or res.get('note')):
        version['warn'] = (f'{len(res["dropped"])} 句歌词的位置上没有人声（已经不显示）。' if res['dropped'] else '') + '歌词和音频可能不是同一个版本（剪辑版 / 现场版），请抽查墙上的歌词有没有错位，或用 --lrc 给一份和这份音频对应的歌词'
        version['text'] += '；⚠ ' + version['warn']
    if res['ok'] and not clean and 'warn' not in version and (abs(res['alpha'] - 1) >= 0.002 or any(abs(b['D']) > 0.6 for b in res['blocks'])):
        version['text'] += '（没做人声分离，这个结论是粗提信号估的：抽查几句歌词的时间，不对就加 --separate 再跑一次）'
    print(f'版本对齐：{version["text"]}' + (f'（{res["f"]:.0%} 的句子位置上有人声）' if res['ok'] and clean else ''))
    for t in version['dropped']:
        print(f'  这份音频里没唱、不显示：{t}')

    # 4. 每一句先按句子时长给每个字估一个大致位置（只用来和逐字歌词按字对上）
    lines = []
    for n, p in enumerate(res['insts']):
        text, t0 = L[p['i']]['text'], max(0.0, p['t0'])
        nxt = res['insts'][n + 1]['t0'] if n + 1 < n_lines else dur
        nxt = max(t0 + 0.5, min(dur, nxt, t0 + 15))
        units = tokenize(text)
        if not units:
            continue
        own = p['k'] if len(p['k']) == len(units) and all(x is not None for x in p['k']) else None
        span = max(0.5, min(nxt, p['t1'], t0 + 0.45 * len(units) + 1) - t0)
        for k, u in enumerate(units):
            u['a'] = own[k] if own else t0 + span * k / len(units)
        keys = [k for k, _ in L[p['i']]['toks']]
        for k, u in enumerate(units):
            u['key'] = keys[k] if len(keys) == len(units) else (va.keys_of(to_simplified(u['c'])) or [u['c']])[0]
        lines.append({'lrc': round(t0, 2), 'next': round(nxt, 2), 'end': min(nxt, p['t1']), 'text': text, 'units': units})

    # 逐字歌词（KRC / YRC）：每一份都换算到这份音频上、和这一句按字对上；整句的偏移靠人声起音来校：
    #    各家的逐字歌词是不同的人敲的，句子里的节奏型准，但整句常常整体偏几十到两三百毫秒，哪一份都有敲错的句子。
    #    所以每句先挪到最贴着起音的位置，再对每个字取几份歌词的中位数：多数说了算。
    allu = [u for ln in lines for u in ln['units']]
    ukeys = [u['key'] for u in allu]
    first = np.cumsum([0] + [len(ln['units']) for ln in lines])
    words = []
    for c in ([] if a.no_word else [c for c in pool if c['kind'] == 'word']):
        ks = sorted((kt, key) for p in c['res']['insts'] for kt, (key, _) in zip(p['k'], c['L'][p['i']]['toks']) if kt is not None)
        got = {}
        for blk in difflib.SequenceMatcher(None, ukeys, [k for _, k in ks], autojunk=False).get_matching_blocks():
            for q in range(blk.size):
                if abs(ks[blk.b + q][0] - allu[blk.a + q]['a']) < 2.0:
                    got[blk.a + q] = ks[blk.b + q][0]
        per = []        # 每句：(这句对上的字的下标, 时间)
        for n, ln in enumerate(lines):
            kk = [k for k in range(len(ln['units'])) if first[n] + k in got]
            per.append((kk, [got[first[n] + k] for k in kk]) if len(kk) >= max(2, 0.5 * len(ln['units'])) else None)
        # 先定这份歌词的典型偏移：全曲的字一起挪，挪到最贴着起音的位置（几百个字一起投票，混着伴奏的信号也定得出来）。
        # 有干净人声时，每句再在典型偏移附近单独找一次（拉住，不让整句错开一个字）；没有干净人声时单句的信号不可靠，全曲用同一个偏移
        every = [t for x in per if x for t in x[1]]
        typical = line_shift(every, env, 0.0, 0.3, 0.1)[0] if len(every) >= 20 else 0.0
        c['k'], n_ok = [], 0
        for n, ln in enumerate(lines):
            if per[n] is None:
                c['k'].append(None)
                continue
            kk, ts = per[n]
            d, sc = line_shift(ts, env, typical, 0.3 if clean else 0.0, 0.6)
            n_ok += len(kk) if sc >= 0.35 else 0
            v = [None] * len(ln['units'])
            for k, t in zip(kk, ts):
                v[k] = t + d
            c['k'].append(v)
        if got:
            c['fit'] = n_ok / max(1, len(allu))
            c['typ'] = typical
            words.append(c)
    # 只留和这份音频合得来的：速度比和最合得来的那一份一致、对得上的字数不比它少太多。
    # （搜歌词时为了应付版本不一致，现场版之类也拿回来了；它们换算过来字也能对上一部分，但节奏是另一场演出的，不能拿来投票）
    if words:
        top = max(words, key=lambda c: c['fit'])
        for c in words:
            c['use'] = abs(c['res']['alpha'] - top['res']['alpha']) <= 0.01 and c['fit'] >= 0.8 * top['fit']
            print(f'  {c["ref"]}：{va.describe(c["res"], c["L"])}；{round(c["fit"] * len(allu))} 个字的节奏贴着人声起音（典型偏移 {c["typ"] * 1000:+.0f} ms）'
                  + ('' if c['use'] else '  ← 和这份音频不是一个版本，不用'))
        words = [c for c in words if c['use']]
    word_source = '、'.join(c['ref'] for c in words)
    n_k = n_multi = n_spread = 0
    for n, ln in enumerate(lines):
        us = ln['units']
        vecs = []       # 这一句有几份互相独立的逐字时间（互相抄的、内容一样的只算一份）
        for c in words:
            v = c['k'][n]
            if v is not None and not any(all(x is None or y is None or abs(x - y) < 0.03 for x, y in zip(v, w)) for w in vecs):
                vecs.append(v)
        have = [k for k in range(len(us)) if any(v[k] is not None for v in vecs)]
        if len(have) < 0.5 * len(us):
            # 这一句没有逐字歌词：按这一句时间窗里的人声起音给每个字分配位置
            t0 = ln['lrc']
            est = spread(len(us), onset_cands, t0, min(ln['next'] - 0.05, voiced_end(t0, min(ln['next'], t0 + 0.7 * len(us) + 2))))
            for u, s in zip(us, est):
                u['s'] = s
            n_spread += 1
        else:
            for k, u in enumerate(us):
                vals = [v[k] for v in vecs if v[k] is not None]
                u['s'] = float(np.median(vals)) if vals else None
                n_k += bool(vals)
                n_multi += len(vals) > 1
            known = [(k, u['s']) for k, u in enumerate(us) if u['s'] is not None]
            for k, u in enumerate(us):      # 个别没对上的字：按前后的字内插
                if u['s'] is None:
                    lo = [q for q in known if q[0] < k]
                    hi = [q for q in known if q[0] > k]
                    if lo and hi:
                        u['s'] = lo[-1][1] + (hi[0][1] - lo[-1][1]) * (k - lo[-1][0]) / (hi[0][0] - lo[-1][0])
                    else:
                        u['s'] = lo[-1][1] + 0.3 * (k - lo[-1][0]) if lo else hi[0][1] - 0.3 * (hi[0][0] - k)
        for k in range(1, len(us)):     # 中位数是逐字取的，保证顺序不乱
            us[k]['s'] = max(us[k]['s'], us[k - 1]['s'] + 0.01)
        for k, u in enumerate(us):
            u['e'] = us[k + 1]['s'] if k + 1 < len(us) else max(u['s'] + 0.3, min(ln['end'], u['s'] + 2.0))
    if n_spread:
        print(f'  {n_spread} 句没有逐字歌词，按句子里的人声起音分配每个字的位置（准头差一截）')
    # 6. 人声起音 / CTC 强制对齐
    cands = onset_cands
    align_mode = 'onset'
    ctc_meta = None
    if a.align == 'ctc' and clean:
        ctc_in = []
        for idx_ln, ln in enumerate(lines):
            us = ln['units']
            w0 = max(0.0, min(ln['lrc'], us[0]['s']) - 0.08)
            w1 = min(dur, max(ln['end'], us[-1]['e']) + 0.12)
            # 防止窗口侵入下一句太多导致对齐串句
            if idx_ln + 1 < len(lines):
                nxt_start = min(lines[idx_ln + 1]['lrc'], lines[idx_ln + 1]['units'][0]['s'])
                w1 = min(w1, max(w0 + 0.4, nxt_start + 0.15))
            ctc_in.append({
                'index': idx_ln,
                'text': ln['text'],
                'win_start': round(w0, 3),
                'win_end': round(w1, 3),
                'units': [{'c': u['c']} for u in us],
            })
        ctc_in_path = work / 'ctc_input.json'
        ctc_out_path = work / 'ctc_aligned.json'
        ctc_in_path.write_text(json.dumps(ctc_in, ensure_ascii=False, indent=1), encoding='utf-8')
        r_ctc = subprocess.run([
            sys.executable, str(HERE / 'ctc_align.py'), str(proj),
            '--lines', str(ctc_in_path), '--out', str(ctc_out_path),
        ])
        if r_ctc.returncode == 0 and ctc_out_path.exists():
            ctc_data = json.loads(ctc_out_path.read_text(encoding='utf-8'))
            by_idx = {item['index']: item['units'] for item in ctc_data.get('lines', [])}
            aligned_lines_ok = 0
            for idx_ln, ln in enumerate(lines):
                us = ln['units']
                res_u = by_idx.get(idx_ln, [])
                if len(res_u) == len(us) and sum(x is not None for x in res_u) >= max(1, int(0.5 * len(us))):
                    known = [(k, x['t']) for k, x in enumerate(res_u) if x is not None]
                    for k, u in enumerate(us):
                        item = res_u[k]
                        if item is not None:
                            u['t'] = float(item['t'])
                            u['v'] = float(max(0.35, item.get('v', 0.55)))
                            u['ctc'] = True
                            u['ctc_score'] = float(item.get('score', 0.0))
                        else:
                            lo = [q for q in known if q[0] < k]
                            hi = [q for q in known if q[0] > k]
                            if lo and hi:
                                u['t'] = lo[-1][1] + (hi[0][1] - lo[-1][1]) * (k - lo[-1][0]) / (hi[0][0] - lo[-1][0])
                            elif lo:
                                u['t'] = lo[-1][1] + 0.22 * (k - lo[-1][0])
                            else:
                                u['t'] = hi[0][1] - 0.22 * (hi[0][0] - k)
                            u['v'] = 0.35
                            u['est'] = True
                    aligned_lines_ok += 1
                else:
                    refine(us, cands)
            align_mode = 'ctc'
            ctc_meta = {
                'engine': ctc_data.get('engine', 'torchaudio.MMS_FA'),
                'aligned_chars': ctc_data.get('aligned_chars', 0),
                'total_chars': ctc_data.get('total_chars', 0),
                'avg_score': ctc_data.get('avg_score', 0.0),
                'aligned_lines': aligned_lines_ok,
            }
        else:
            print('  CTC 强制对齐失败，回退到默认起音吸附模式')
            for ln in lines:
                refine(ln['units'], cands)
    else:
        for ln in lines:
            refine(ln['units'], cands)
    n_fix = 0 if align_mode == 'ctc' else consensus(lines, cands, beats['beats'])
    lags = [u['t'] - u['s'] for u in allu if 't' in u]
    lag = float(np.median(lags)) if lags else 0.05
    g16 = np.array([g['t'] for g in beats['grid']])
    for ln in lines:
        us = ln['units']
        for u in us:
            u['snap'] = ('t' in u and not u.get('est')) or bool(u.get('ctc'))
            if u.get('est') and 't' in u:       # 照着另一遍或 CTC 邻字的位置估的
                u['grid'] = True
            elif not u['snap']:      # 没找到起音（连着唱、被盖住）：按典型延迟估，离十六分音符格点近就落到格点上
                t = u['s'] + lag
                g = g16[int(np.argmin(np.abs(g16 - t)))]
                u['grid'] = bool(abs(g - t) < 0.045)
                u['t'] = float(g) - 0.012 if u['grid'] else t
                u['v'] = 0.0
        last = -1e9
        for u in us:
            if u['t'] <= last + 0.05:
                u['t'] = last + 0.05
            last = u['t']
        for k, u in enumerate(us):
            u['t1'] = us[k + 1]['t'] if k + 1 < len(us) else min(max(u['e'], u['t'] + 0.25), ln['next'] - 0.02, u['t'] + 2.5)
        ln['t0'], ln['t1'] = us[0]['t'], max(us[-1]['t1'], us[-1]['t'] + 0.2)
    lines.sort(key=lambda l: l['t0'])
    # 有人声的时间窗：每一句从第一个字前 0.3 s 到最后一个字结束
    windows = []
    for ln in lines:
        w = [ln['t0'] - 0.3, ln['t1'] + 0.15]
        if windows and w[0] <= windows[-1][1] + 0.6:
            windows[-1][1] = max(windows[-1][1], w[1])
        else:
            windows.append(w)
    n_units = sum(len(l['units']) for l in lines)
    n_snap = sum(1 for l in lines for u in l['units'] if u.get('snap'))
    out = {
        'song': song, 'artist': artist, 'source': source, 'word_source': word_source, 'version': version,
        'mode': 'clean' if clean else 'mix', 'align': align_mode, **({'ctc': ctc_meta} if ctc_meta else {}),
        'lines': [{'t0': round(l['t0'], 3), 't1': round(l['t1'], 3), 'text': l['text'],
                   'units': [{'c': u['c'], 't': round(u['t'], 3), 't1': round(u['t1'], 3), 'snap': bool(u.get('snap')), **({'gap': True} if u.get('gap') else {})} for u in l['units']]} for l in lines],
        # 人声卡点：每个字一个 [元音起点, 强度, 1]。找到了人声起音的都算；没找到的只有估出来正好落在十六分音符格点上才算
        # （不在格点上的多半估错了，宁可不碰）
        'onsets': [[round(u['t'], 3), round(max(0.3, min(1.0, u.get('v', 0) + 0.3)), 3), 1] for l in lines for u in l['units'] if u['snap'] or u.get('grid')],
        'windows': [[round(w[0], 3), round(w[1], 3)] for w in windows],
    }
    (work / 'lyrics.json').write_text(json.dumps(out, ensure_ascii=False))
    if song and not plan.get('title'):
        plan['title'] = song
    if artist and plan.get('artist') != artist:
        plan['artist'] = artist
        plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=1))

    # 每小节的能量 + 歌词
    x = load(audio)
    b = beats['beats']
    first = next((i for i, t in enumerate(b) if t >= beats.get('first', 0) - 0.03), 0)
    rows = []
    for n, i in enumerate(range(first, len(b) - 4, 4)):
        seg = x[int(b[i] * SR):int(b[i + 4] * SR)]
        if len(seg) < 512:
            break
        S = np.abs(np.fft.rfft(seg * np.hanning(len(seg)))) ** 2
        f = np.fft.rfftfreq(len(seg), 1 / SR)
        band = lambda lo, hi: 10 * np.log10(S[(f >= lo) & (f < hi)].sum() + 1e-9)
        rows.append([n, b[i], b[i + 4], band(30, 150), band(1000, 4000), band(4000, 11000)])
    ref = np.max([r[3:] for r in rows], axis=0)
    allu = [u for l in out['lines'] for u in l['units']]
    md = [f'# {song} — {artist} · 小节 / 能量 / 歌词（{beats["bpm"]:.1f} BPM，一小节 = 4 拍 ≈ {240 / beats["bpm"]:.2f} s）', '',
          f'- 歌词来源：{source}；{len(lines)} 句 {n_units} 个字，其中 {n_snap} 个找到了人声起音。逐字歌词：{word_source or "没有"}。',
          f'- 版本对齐（歌词时间 → 这份音频）：{version["text"]}。' + (''.join(f'\n  - 没唱、不显示：{t}' for t in version['dropped'])),
          '- 低 / 中 / 高 = 30–150 Hz / 1–4 kHz / 4–11 kHz 相对全曲最响小节的 dB；低频从 -20 以下跳到 -5 左右 = 鼓和贝斯进来。',
          '- plan.json 的段落起点写「小节起点 - 0.03」，尽量让一句歌词完整落在一段里。', '',
          '| 小节 | 起点(s) | 低 | 中 | 高 | 这一小节唱的词 |', '|---|---|---|---|---|---|']
    for n, t0, t1, lo, mid, hi in rows:
        md.append(f'| {n} | {t0:.2f} | {lo - ref[0]:.0f} | {mid - ref[1]:.0f} | {hi - ref[2]:.0f} | {"".join(u["c"] for u in allu if t0 <= u["t"] < t1)} |')
    md += ['', '## 每一句的时间', ''] + [f'- {l["t0"]:.2f} – {l["t1"]:.2f}  {l["text"]}' for l in out['lines']]
    (work / 'lyrics.md').write_text('\n'.join(md) + '\n')
    nc, ok60, med = consistency(lines, beats['beats'])
    print(f'{len(lines)} 句、{n_units} 个字：{n_snap} 个（{n_snap / max(1, n_units):.0%}）找到了人声起音，其余按典型延迟 {lag * 1000:.0f} ms 估；'
          + (f'{len(words)} 份逐字歌词：{n_k} 个字参考了逐字歌词的节奏' + (f'（{n_multi} 个字有两份以上，取中位数）' if n_multi else '') if n_k else '没有用上逐字歌词'))
    if n_fix:
        print(f'副歌互相校对：{n_fix} 个字照着另一遍的位置重新找了起音')
    if nc:
        print(f'自检（重复的歌词两遍的节奏应该一样）：对比 {nc} 个字，{ok60:.0%} 相差不到 60 ms，中位差 {med:.0f} ms' + ('' if ok60 >= 0.75 else '  ← 偏低，人声卡点可能不准'))
    print(f'→ {work / "lyrics.json"}\n→ {work / "lyrics.md"}')
    if not clean:
        print('提示：现在是不装模型的默认模式（人声是从整首歌里粗提的）。想让人声卡点更准、并且认得出剪辑版 / 变速版，'
              '可以装人声分离模型 Demucs（约 500 MB，自动下载安装）：python3 lyrics.py <工程目录> --separate')


if __name__ == '__main__':
    main()
