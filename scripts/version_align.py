#!/usr/bin/env python3
"""版本对齐（纯算法，不用任何语音模型）：网上搜到的歌词（时间轴是按它那个版本的音频做的）→ 这份音频里实际唱的位置。

用户手里的音频和歌词不一定是同一个版本：前奏长短不一样（整体偏移）、加速 / 降速版（时间按比例缩放）、
剪辑版（少一段）。歌词自带的时间只当“相对位置”用，绝对位置看这份音频里**人声什么时候在响、音节什么时候起音**：

  1. 粗找速度比和偏移：歌词说「这几段时间有人在唱」，音频里「这几段时间有人声」，两条曲线对一对（互相关），
     每个速度比（0.66–1.5）都试一遍，留最合得来的几个。
  2. 细找：歌词里每个字（只有逐行时间的歌词就是每句的开头）应该落在一个人声起音上，按这个再对一遍。
  3. 每一句在算出来的位置附近（±0.6 s）找最合得来的小偏移，再对全曲做一次稳健回归，把速度比和偏移定准。
  4. 某一句的位置上压根没有人声 → 这份音频里没唱，不显示。

认得出来的：整体偏移、变速（两样一起也行）。实测《晴天》：前面加 7.3 秒、1.08 倍速、0.92 倍速 + 延后 3 秒都认得出，
换算后 93% 以上的字和原版差不到 60 ms。
认不出来的：剪辑版（中间少了一段）、现场版（多唱一遍）。试过按 16 秒一段去找各自的偏移——同一首歌里各段的节奏型太像，
光看起音分不出“这一段挪到哪了”（58 个窗里只有十来个的最高分落在真位置上），所以不做；lyrics.py 会在时长对不上时提醒，
这种情况请用户提供和音频同一个版本的 LRC。
没有干净人声（没做人声分离）时，起音里混着伴奏，伴奏又是按拍子重复的：
  · 变速认得出（速度比不对的话全曲的字都对不上起音，差别很大）——实测 1.08 倍速认出来了，81% 的字差不到 60 ms；
  · 整体偏移认不准（挪对了和挪错几拍，得分只差百分之几）——实测前面加 7.3 秒没认出来。所以这一档要明显比“原样不动”好才会去挪，
    认不出来时 lyrics.py 会按时长差提醒用户装人声分离（--separate）再跑一次。
"""
import re
import numpy as np

TOK = re.compile(r"[\u3400-\u9fff\u3040-\u30ff\uac00-\ud7af]|[A-Za-z0-9À-ÿ']+")


def keys_of(text):
    """文字 → 比对用的单位：汉字 / 假名一个字一个，拉丁字母按单词（小写、去掉撇号）。"""
    return [t.lower().replace("'", '') or t for t in TOK.findall(text)]


def signal(onsets, db, fps, clean=True, rms=None):
    """人声起音 [(t, 强度)] + 每帧响度 db → 对齐用的曲线：E 起音包络（每个起音一个 ±30 ms 的小鼓包）、V 有没有人声。
    没有干净人声时 V 不可信（粗提出来的信号里一直有东西在响），另给一条 A：粗提信号的响度平滑 1 秒再标准化——
    前奏、间奏里它明显低一截，和「歌词说在唱」的相关系数实测有 0.55–0.7，够用来定“整体挪了几秒”。"""
    n = len(db)
    imp = np.zeros(n)
    for t, v in onsets:
        i = int(round(t * fps))
        if 0 <= i < n:
            imp[i] = max(imp[i], min(1.0, v) + 0.2)
    k = np.exp(-0.5 * (np.arange(-12, 13) / (0.03 * fps)) ** 2)
    out = {'E': np.convolve(imp, k, 'same'), 'V': (np.asarray(db) > -30).astype(float), 'fps': fps, 'n': n, 'clean': clean}
    if rms is not None:
        w = int(fps)
        xs = np.convolve(rms, np.ones(w) / w, 'same')
        A = np.clip(20 * np.log10(xs / (np.percentile(xs, 95) + 1e-12) + 1e-6), -25, 0)
        out['A'] = (A - A.mean()) / (A.std() + 1e-9)
    return out


def _xcorr(a, b, M):
    """c[lag] = Σ a[n]·b[n+lag]；lag ≥ 0 在下标 lag，lag < 0 在下标 M+lag。"""
    return np.fft.irfft(np.conj(np.fft.rfft(a, M)) * np.fft.rfft(b, M), M)


def _span(l):
    """这一行在歌词时间轴上大概唱多久：逐字歌词的行尾是准的；逐行歌词的行尾 = 下一行开头，按字数封顶。"""
    e = l['e'] if l['e'] is not None else l['t'] + 4
    if not all(tau is not None for _, tau in l['toks']):
        e = min(e, l['t'] + 0.5 * len(l['toks']) + 1.5)
    return l['t'], max(e, l['t'] + 0.4)


def remap(lines, sig, dur, src_dur=None):
    """lines：[{ t, e, text, toks: [(单位, 这个字在歌词里的时间 或 None)] }]。sig：signal() 的结果。
    src_dur：这份歌词对应的那个版本的歌曲时长（搜歌词时平台给的，可以没有）——和这份音频的时长差得多，就多试两种最常见的情况：
    变速版（速度比 = 两个时长的比）、前面多 / 少一截（偏移 = 两个时长的差）。
    返回 { ok, alpha, blocks, insts, dropped, repeated, f, note }；insts 按音频时间排好，每个是
    { i: 第几行, t0, t1, how: 'env' | 'asis', k: [每个字换算到音频上的时间 或 None] }。f = 对得上的句子的比例。"""
    idx = [i for i, l in enumerate(lines) if l['toks']]
    timed = bool(idx) and all(lines[i]['t'] is not None for i in idx)
    word = timed and all(all(tau is not None for _, tau in lines[i]['toks']) for i in idx)

    def place(i, alpha, D, how='env'):
        l = lines[i]
        t, e = _span(l)
        return {'i': i, 't0': alpha * t + D, 't1': alpha * e + D, 'how': how, 'k': [alpha * tau + D if tau is not None else None for _, tau in l['toks']]}

    ident = lambda why: {'ok': False, 'alpha': 1.0, 'blocks': [], 'dropped': [], 'repeated': [], 'f': 0.0, 'q': 0.0, 'note': why,
                         'insts': [place(i, 1.0, 0.0, 'asis') for i in idx] if timed else []}
    if not timed:
        return ident('歌词没有时间轴')
    if sig is None or sig['V'].mean() < 0.02:
        return ident('没有可用的人声信号，照歌词自带的时间走')
    E, V, fps, n, clean = sig['E'], sig['V'], sig['fps'], sig['n'], sig['clean']
    spans = np.array([_span(lines[i]) for i in idx])
    pts = np.array([tau for i in idx for _, tau in lines[i]['toks']] if word else [lines[i]['t'] for i in idx])
    lyr_end = float(spans[:, 1].max())
    Vz = V - V.mean()
    kb = np.exp(-0.5 * (np.arange(-36, 37) / (0.12 * fps)) ** 2)
    Eb = np.convolve(E, kb / kb.sum(), 'same')      # 模糊一点的起音包络：速度比差一点点也还对得上

    def coarse(alpha):
        M = 1 << int(np.ceil(np.log2(n + alpha * lyr_end * fps + 8)))
        B = np.zeros(M)
        for t, e in spans:
            B[int(alpha * t * fps):int(alpha * e * fps) + 1] = 1
        c = _xcorr(B, Vz, M) / max(1.0, B.sum())
        j = int(np.argmax(c))
        return float(c[j]), (j if j < M / 2 else j - M) / fps

    def sharp(alpha, D):
        ii = np.round((alpha * pts + 0.05 + D) * fps).astype(int)
        ok = (ii >= 0) & (ii < n)
        return float(E[ii[ok]].sum()) / len(pts)

    def full(alpha):
        """这个速度比下，偏移在整条音频上随便挪，字落在起音上的平均强度最高能到多少。返回 (得分, 偏移)。"""
        M = 1 << int(np.ceil(np.log2(n + alpha * lyr_end * fps + 8)))
        P = np.zeros(M)
        np.add.at(P, np.clip(np.round((alpha * pts + 0.05) * fps).astype(int), 0, M - 1), 1)
        c = _xcorr(P, Eb, M) / len(pts)
        j = int(np.argmax(c))
        return float(c[j]), (j if j < M / 2 else j - M) / fps

    def near(a0, D0=None):
        """在一个猜测的速度比附近（±0.006）细找。"""
        return max((*full(a), float(a)) for a in ([1.0] if a0 == 1.0 else np.arange(a0 - 0.006, a0 + 0.0061, 0.0005)))

    hints = []
    if src_dur and abs(dur - src_dur) > 1.0:
        hints = [(dur / src_dur, 0.0), (1.0, dur - src_dur)]
    if clean:
        # 1. 粗找：每个速度比的「歌词说在唱 × 音频里有人声」重合度
        grid = np.round(np.arange(0.66, 1.5001, 0.004), 4)
        cs = [coarse(a) for a in grid]
        order = np.argsort([-c[0] for c in cs])
        tops = []
        for j in order:
            if all(abs(grid[j] - grid[k]) > 0.02 for k in tops):
                tops.append(j)
            if len(tops) == 3:
                break
        # 2. 细找：在每个候选附近按起音再对一遍
        cand = [near(float(grid[j])) for j in tops] + [near(a) for a, _ in hints]
        s1, D1 = full(1.0)
        best = max(cand)
        alpha, D = (1.0, D1) if s1 >= 0.9 * best[0] else (best[2], best[1])     # 原速优先：差不多好就认原速
        # 模糊的曲线上错开一拍也差不多好（一字一拍的歌，挪一拍还是落在别的字上）：用不模糊的起音曲线在 ±0.6 s 里再定一次
        D = max((sharp(alpha, D + x), D + x) for x in np.arange(-0.6, 0.601, 0.01))[1]
        D1 = max((sharp(1.0, D1 + x), D1 + x) for x in np.arange(-0.6, 0.601, 0.01))[1]
    else:
        # 没有干净人声：起音里混着伴奏，伴奏又是按拍子重复的——光看起音，错开一两拍也差不多好。
        # 所以把两样加起来打分：J = 字落在起音上的平均强度 + 0.4 ×「歌词说在唱」和粗提信号响度的相关系数（它管“大致在哪”，起音管“精确到哪”）
        A = sig.get('A')
        wbox = int(fps)

        def act_curve(alpha):
            M = 1 << int(np.ceil(np.log2(n + alpha * lyr_end * fps + 2 * wbox + 8)))
            B = np.zeros(M)
            for t, e in spans:
                B[int(alpha * t * fps):int(alpha * e * fps) + 1] = 1
            m = int(alpha * lyr_end * fps) + wbox
            B[:m] = np.convolve(B[:m], np.ones(wbox) / wbox, 'same')
            p = min(0.95, max(0.05, B[:m].sum() / n))       # 歌词时间轴以外的地方都算“没在唱”；A 的均值是 0，所以 B 不用减均值
            return _xcorr(B, A, M) / (n * np.sqrt(p * (1 - p))), M

        def scan(alpha, D0, half, step=0.01, curve=None):
            c, M = curve or act_curve(alpha)
            return max((sharp(alpha, D0 + x) + 0.4 * float(c[int(round((D0 + x) * fps)) % M]), D0 + x) for x in np.arange(-half, half + 1e-9, step))

        alpha, D = 1.0, 0.0
        if A is not None:
            grid = np.round(np.arange(0.66, 1.5001, 0.004), 4)
            cs = []
            for a in grid:
                c, M = act_curve(a)
                j = int(np.argmax(c))
                cs.append((float(c[j]), (j if j < M / 2 else j - M) / fps))
            tops = []
            for j in np.argsort([-c[0] for c in cs]):
                if all(abs(grid[j] - grid[k]) > 0.02 for k in tops):
                    tops.append(j)
                if len(tops) == 3:
                    break
            J0, D00 = scan(1.0, 0.0, 0.25)
            cand = []
            for a0, D0 in [(float(grid[j]), cs[j][1]) for j in tops] + hints + [(1.0, coarse_mix[1]) for coarse_mix in [cs[int(np.argmin(np.abs(grid - 1.0)))]]]:
                if abs(a0 - 1) < 0.006:
                    cand.append((*scan(1.0, D0, 3.0), 1.0))
                    continue
                best = max((*scan(a, D0, 1.5, 0.02), float(a)) for a in np.arange(a0 - 0.006, a0 + 0.0061, 0.0005))
                best = max((*scan(a, best[1], 0.3), float(a)) for a in np.arange(best[2] - 0.0006, best[2] + 0.00061, 0.0001))
                cand.append(best)
            best = max(cand)
            if best[0] >= J0 + 0.05:      # 要明显比“原样不动”好才挪
                alpha, D = best[2], best[1]
            else:
                D = D00

    def local(i, alpha, D, half=0.6):
        """这一句在 D 附近的小偏移：让它的字（逐行歌词只看句首）尽量落在起音上。返回 (偏移, 落在起音上的字的比例)。"""
        l = lines[i]
        taus = np.array([tau for _, tau in l['toks']] if word else [l['t']])
        base = alpha * taus + D + 0.05
        best = (-1.0, 0.0)
        for d in np.arange(-half, half + 1e-9, 1 / fps):
            ii = np.round((base + d) * fps).astype(int)
            ok = (ii >= 0) & (ii < n)
            s = float(E[ii[ok]].sum()) - 0.3 * abs(d) * len(taus)
            if s > best[0]:
                best = (s, float(d))
        ii = np.round((base + best[1]) * fps).astype(int)
        hit = np.mean([(E[max(0, j - 6):j + 12].max() if 0 <= j < n else 0) > 0.3 for j in ii])
        return best[1], float(hit)

    def voiced(a, b):
        i, j = max(0, int(a * fps)), min(n, int(b * fps))
        return float(V[i:j].mean()) if j > i else 0.0

    # 3. 逐句的小偏移 → 稳健回归把速度比和偏移定准
    if clean and abs(alpha - 1) >= 0.002:
        for _ in range(2):
            loc = [local(i, alpha, D) for i in idx]
            T = np.array([lines[i]['t'] for i in idx])
            R = alpha * T + D + np.array([d for d, _ in loc])
            keep = np.array([h >= 0.5 for _, h in loc])
            if keep.sum() < 8 or np.ptp(T[keep]) < 30:
                break
            a1, b1 = np.polyfit(T[keep], R[keep], 1)
            for _ in range(3):
                k2 = keep & (np.abs(R - a1 * T - b1) < 0.25)
                if k2.sum() < 8:
                    break
                a1, b1 = np.polyfit(T[k2], R[k2], 1)
            if abs(a1 - alpha) < 0.01:
                alpha, D = float(a1), float(b1)

    note = ''
    if clean and alpha != 1.0 and (abs(alpha - dur / src_dur) > 0.02 if src_dur else s1 >= 0.6 * best[0]):
        # 真的变速版，歌曲总时长也跟着按比例变。时长对不上的“变速”是搜索被带歪了（剪辑版 / 现场版：硬用一条直线去凑
        # 一段一段错开的歌词）——不认，退回原速。不知道原版时长时，要比原速好出一大截才认
        alpha, D = 1.0, D1
        note = '歌词和这份音频对不上（不是简单的变速或整体偏移）'
    if not clean:
        # 没有干净人声：只判断整体偏移 / 变速，不去丢句子、不分段
        if alpha == 1.0 and abs(D) <= (0.25 if word else 0.6):
            D = 0.0
        insts = [place(i, alpha, D) for i in idx]
        return {'ok': True, 'alpha': round(alpha, 5), 'blocks': blocks_of(insts, lines, alpha), 'insts': insts, 'dropped': [], 'repeated': [],
                'f': 1.0, 'q': round(sharp(alpha, D), 4), 'note': ''}

    # 4. 这一句的位置上压根没有人声 → 这份音频里没唱（歌词开头的「歌名 歌手」、被剪掉的尾巴），不显示
    assigned = {}
    n_fit = 0
    for j, i in enumerate(idx):
        t0, t1 = alpha * spans[j][0] + D, alpha * spans[j][1] + D
        v = voiced(t0 - 0.1, t1 + 0.1) if t1 > 0 and t0 < dur else 0.0
        if v >= 0.15:
            assigned[i] = D
        n_fit += v >= 0.35
    f = n_fit / len(idx)
    if len(assigned) < 0.3 * len(idx):
        return {**ident(f'歌词和这份音频只对上 {f:.0%}，没法判断版本，照歌词自带的时间走'), 'f': round(f, 3)}

    # 同一个版本（原速、偏移不到四分之一秒）：歌词自带的时间比包络估的准，不去动它
    # （只有逐行时间的歌词只能拿句首去对，偏移估不了那么细，放宽到 0.6 s）
    Ds = sorted(set(round(d, 3) for d in assigned.values()))
    if alpha == 1.0 and len(Ds) == 1 and abs(Ds[0]) <= (0.25 if word else 0.6):
        assigned = {i: 0.0 for i in assigned}
    insts = sorted((place(i, alpha, d) for i, d in assigned.items()), key=lambda p: p['t0'])
    q = float(np.mean([sharp(alpha, d) for d in set(assigned.values())]))
    return {'ok': True, 'alpha': round(alpha, 5), 'blocks': blocks_of(insts, lines, alpha), 'insts': insts, 'dropped': [i for i in idx if i not in assigned], 'repeated': [],
            'f': round(f, 3), 'q': round(q, 4), 'note': note}


def blocks_of(insts, lines, alpha):
    """按音频时间排好的句子 → 偏移一样（差不到 0.9 s）的连着的句子算一段。"""
    blocks = []
    for p in insts:
        d = p['t0'] - alpha * lines[p['i']]['t']
        if blocks and abs(blocks[-1]['D'] - d) < 0.9 and p['i'] > blocks[-1]['lines'][1]:
            b = blocks[-1]
            b['lines'][1] = p['i']; b['n'] += 1; b['span'][1] = round(p['t1'], 2); b['ds'].append(d)
        else:
            blocks.append({'lines': [p['i'], p['i']], 'n': 1, 'D': d, 'span': [round(p['t0'], 2), round(p['t1'], 2)], 'ds': [d]})
    for b in blocks:
        b['D'] = round(float(np.median(b.pop('ds'))), 3)
    return blocks


def transfer(lines, alines, ares):
    """把一份逐字歌词（alines，版本对齐的结果是 ares）在音频里的位置，搬到另一份只有逐行时间的歌词 lines 上。
    两份歌词是给同一首歌敲的，按字对得上：lines 的每一行取「它的字在逐字歌词里对应的那些字」在音频里的时间；
    对应的字在这份音频里没唱（ares 里丢掉了）的行也跟着丢掉。这样逐行歌词也能跟着认出变速、偏移、少一段。"""
    from difflib import SequenceMatcher
    placed = {(p['i'], k): kt for p in ares['insts'] for k, kt in enumerate(p['k'])}
    A = [(key, tau, i, k) for i, l in enumerate(alines) for k, (key, tau) in enumerate(l['toks'])]
    Dc = []
    for i, l in enumerate(lines):
        if l['t'] is None:
            continue
        t, e = _span(l)
        cd = min(0.45, max(0.15, (e - t) / max(1, len(l['toks']))))
        Dc += [(key, l['t'] + k * cd, i, k) for k, (key, _) in enumerate(l['toks'])]
    pairs = [(b.a + q, b.b + q) for b in SequenceMatcher(None, [d[0] for d in Dc], [a[0] for a in A], autojunk=False).get_matching_blocks() for q in range(b.size)]
    if len(pairs) < 0.3 * max(1, len(Dc)):
        return None
    off = float(np.median([A[y][1] - Dc[x][1] for x, y in pairs]))
    got = {}
    for x, y in pairs:
        if abs(A[y][1] - Dc[x][1] - off) < 2.0:
            got.setdefault(Dc[x][2], []).append((Dc[x][3], placed.get((A[y][2], A[y][3]))))
    alpha = ares['alpha']
    seen = {}
    for x, y in pairs:
        seen[Dc[x][2]] = seen.get(Dc[x][2], 0) + 1
    insts, dropped, fill = [], [], []
    for i, l in enumerate(lines):
        if not l['toks'] or l['t'] is None:
            continue
        m = [(k, t) for k, t in got.get(i, []) if t is not None]
        n = len(l['toks'])
        if len(m) < max(1, 0.34 * n):
            # 逐字歌词里有这一句、但在这份音频里没唱 → 丢掉；逐字歌词里压根没有这一句（比如它没收 La la la）→ 待会儿按前后句的偏移补
            (dropped if seen.get(i, 0) >= max(1, 0.34 * n) else fill).append(i)
            continue
        ks = [None] * n
        for k, t in m:
            ks[k] = t
        t0 = m[0][1] - 0.3 * alpha * m[0][0]
        insts.append({'i': i, 't0': t0, 't1': max(t0 + 0.4, m[-1][1] + 0.5 + 0.3 * alpha * (n - 1 - m[-1][0])), 'how': 'word', 'k': ks})
    off_of = {p['i']: p['t0'] - alpha * lines[p['i']]['t'] for p in insts}

    def nearby(i):
        ds = [off_of[j] for j in sorted(off_of, key=lambda j: abs(j - i))[:4] if j != i and abs(j - i) <= 6]
        return float(np.median(ds)) if ds else None

    for p in insts:      # 个别行按字对歪了（同一句歌词出现好几次）：偏移和前后几行都不一样，照前后行的来
        d = nearby(p['i'])
        if d is not None and abs(off_of[p['i']] - d) > 0.9:
            t, e = _span(lines[p['i']])
            p.update(t0=alpha * t + d, t1=alpha * e + d, how='fill', k=[None] * len(p['k']))
    for i in fill:
        d = nearby(i)
        if d is None:
            dropped.append(i)
            continue
        t, e = _span(lines[i])
        t0, t1 = alpha * t + d, alpha * e + d
        if any(min(t1, p['t1']) - max(t0, p['t0']) > 0.5 * (t1 - t0) for p in insts):
            dropped.append(i)
            continue
        insts.append({'i': i, 't0': t0, 't1': t1, 'how': 'fill', 'k': [None] * len(lines[i]['toks'])})
    insts.sort(key=lambda p: p['t0'])
    return {'ok': ares['ok'], 'alpha': alpha, 'blocks': blocks_of(insts, lines, alpha), 'insts': insts, 'dropped': dropped, 'repeated': [],
            'f': ares['f'], 'q': ares.get('q', 0), 'note': ares['note'], 'same': ares.get('same', False)}


def describe(res, lines):
    """给人看的一句话：这份歌词和音频是什么关系。"""
    if not res['ok']:
        return res['note']
    bs = res['blocks']
    out = []
    if abs(res['alpha'] - 1) >= 0.002:
        out.append(f'音频是歌词那个版本的 {1 / res["alpha"]:.3f} 倍速（时间 ×{res["alpha"]:.4f}）')
    main = max(bs, key=lambda b: b['n'])
    if len(bs) == 1:
        out.append('同一个版本（照歌词自带的时间）' if not out and abs(main['D']) < 0.26 else f'整体偏移 {main["D"]:+.2f} s')
    else:
        out.append(f'分 {len(bs)} 段对上（' + '、'.join(f'第 {b["lines"][0] + 1}–{b["lines"][1] + 1} 句 {b["D"]:+.1f} s' for b in bs[:6]) + ('…' if len(bs) > 6 else '') + '）')
    if res['dropped']:
        out.append(f'{len(res["dropped"])} 句这份音频里没唱（' + ' / '.join(lines[i]['text'][:10] for i in res['dropped'][:3]) + ('…' if len(res['dropped']) > 3 else '') + '）')
    if res.get('note'):
        out.append('⚠ ' + res['note'])
    return '；'.join(out)
