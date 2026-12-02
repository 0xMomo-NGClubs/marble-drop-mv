#!/usr/bin/env python3
"""把一张「N×N 网格的贴纸拼图」切成单张透明图。

拼图可以是任何图片模型出的：透明背景最好；纯色底（绿幕、白底）也行，会按四角的底色抠掉。
split(sheet, outdir, expect) 按从左到右、从上到下的格子顺序返回每个贴纸的文件和它所在的格子 [行, 列]。
"""
import math
from pathlib import Path
import numpy as np
from PIL import Image, ImageFilter


def to_rgba(im):
    """没有透明通道（接口回了实底图）时，按四角的底色抠掉。"""
    im = im.convert('RGBA')
    a = np.asarray(im).astype(np.float32)
    if (a[..., 3] < 200).mean() > 0.05:
        return im
    corners = np.concatenate([a[:8, :8, :3].reshape(-1, 3), a[:8, -8:, :3].reshape(-1, 3),
                              a[-8:, :8, :3].reshape(-1, 3), a[-8:, -8:, :3].reshape(-1, 3)])
    bg = np.median(corners, axis=0)
    dist = np.sqrt(((a[..., :3] - bg) ** 2).sum(-1))
    alpha = np.clip((dist - 60) / 60, 0, 1)
    if bg[1] > 180 and bg[0] < 120 and bg[2] < 120:   # 绿幕：去绿边
        g = a[..., 1]
        a[..., 1] = np.minimum(g, np.maximum(a[..., 0], a[..., 2]) + 12)
    a[..., 3] = alpha * 255
    return Image.fromarray(a.astype(np.uint8), 'RGBA')


def components(mask):
    """4 邻域连通域（纯 numpy / Python，mask 已缩小到几百像素见方）。"""
    h, w = mask.shape
    lab = np.zeros((h, w), dtype=np.int32)
    n = 0
    boxes = []
    for y0, x0 in zip(*np.nonzero(mask)):
        if lab[y0, x0]:
            continue
        n += 1
        stack = [(y0, x0)]
        lab[y0, x0] = n
        ya = yb = y0
        xa = xb = x0
        area = 0
        while stack:
            y, x = stack.pop()
            area += 1
            ya, yb, xa, xb = min(ya, y), max(yb, y), min(xa, x), max(xb, x)
            for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                yy, xx = y + dy, x + dx
                if 0 <= yy < h and 0 <= xx < w and mask[yy, xx] and not lab[yy, xx]:
                    lab[yy, xx] = n
                    stack.append((yy, xx))
        boxes.append([n, area, xa, ya, xb, yb])
    return lab, boxes


def split(sheet, outdir, expect, size=512):
    im = to_rgba(Image.open(sheet))
    W, H = im.size
    k = max(1, round(max(W, H) / 420))
    small = np.asarray(im.resize((W // k, H // k), Image.BILINEAR))[..., 3] > 48
    lab, boxes = components(small)
    g = int(round(math.sqrt(expect)))
    # 两个贴纸的白边粘在一起时会连成一块：跨了多个格子的连通域，沿最细的地方切开
    cw, ch = small.shape[1] / g, small.shape[0] / g
    nxt = len(boxes)
    for b in list(boxes):
        if b[1] < small.size * 0.004:
            continue
        for axis, cs in ((1, cw), (0, ch)):
            a0, a1 = (b[2], b[4]) if axis == 1 else (b[3], b[5])
            parts = int(round((a1 - a0 + 1) / cs)) if (a1 - a0 + 1) > 1.4 * cs else 1
            if parts < 2:
                continue
            m = lab == b[0]
            prof = m.sum(axis=0 if axis == 1 else 1)
            cuts = []
            for i in range(1, parts):
                c = a0 + (a1 - a0 + 1) * i / parts
                lo, hi = int(c - 0.22 * cs), int(c + 0.22 * cs)
                cuts.append(lo + int(np.argmin(prof[lo:hi + 1])))
            idx = np.arange(m.shape[axis])
            band = np.searchsorted(cuts, idx, side='right')
            for q in range(1, parts):
                nxt += 1
                sel = m & ((band == q)[None, :] if axis == 1 else (band == q)[:, None])
                lab[sel] = nxt
    if nxt != len(boxes):
        boxes = []
        for n in np.unique(lab):
            if n == 0:
                continue
            ys, xs = np.nonzero(lab == n)
            boxes.append([int(n), len(ys), xs.min(), ys.min(), xs.max(), ys.max()])
    big = [b for b in boxes if b[1] > small.size * 0.004]
    cell = {}
    # 每个大连通域按中心落在哪个网格里归组；小碎块并到最近的大块
    for b in big:
        cx, cy = (b[2] + b[4]) / 2 / small.shape[1], (b[3] + b[5]) / 2 / small.shape[0]
        key = (min(g - 1, int(cy * g)), min(g - 1, int(cx * g)))
        cell.setdefault(key, []).append(b)
    for b in boxes:
        if b in big or b[1] < 12 or not big:
            continue
        cx, cy = (b[2] + b[4]) / 2, (b[3] + b[5]) / 2
        near = min(big, key=lambda q: max(q[2] - cx, cx - q[4], 0) + max(q[3] - cy, cy - q[5], 0))
        if max(near[2] - cx, cx - near[4], 0) + max(near[3] - cy, cy - near[5], 0) < small.shape[0] * 0.03:
            for key, lst in cell.items():
                if near in lst:
                    lst.append(b)
    outdir.mkdir(parents=True, exist_ok=True)
    for f in outdir.glob('*.png'):
        f.unlink()
    full = np.asarray(im)
    files = []
    for key in sorted(cell):
        ids = [b[0] for b in cell[key]]
        m = np.isin(lab, ids)
        ys, xs = np.nonzero(m)
        x0, x1, y0, y1 = xs.min() * k, (xs.max() + 1) * k, ys.min() * k, (ys.max() + 1) * k
        pad = 2 * k
        x0, y0, x1, y1 = max(0, x0 - pad), max(0, y0 - pad), min(W, x1 + pad), min(H, y1 + pad)
        mm = np.asarray(Image.fromarray((m * 255).astype(np.uint8)).resize((small.shape[1] * k, small.shape[0] * k), Image.BILINEAR))
        # 掩膜放大后再膨胀一圈，保住半透明的边
        mi = Image.fromarray(mm).filter(ImageFilter.MaxFilter(2 * k + 1))
        mm = np.zeros((H, W), dtype=np.uint8)
        mm[:mi.size[1], :mi.size[0]] = np.asarray(mi)
        crop = full[y0:y1, x0:x1].copy()
        crop[..., 3] = (crop[..., 3].astype(np.float32) * (mm[y0:y1, x0:x1] > 30)).astype(np.uint8)
        st = Image.fromarray(crop, 'RGBA')
        s = size / max(st.size)
        if s < 1:
            st = st.resize((max(1, round(st.size[0] * s)), max(1, round(st.size[1] * s))), Image.LANCZOS)
        # 四周留 6 px 透明边，贴图采样不漏边
        canvas = Image.new('RGBA', (st.size[0] + 12, st.size[1] + 12), (0, 0, 0, 0))
        canvas.paste(st, (6, 6))
        name = f'{len(files) + 1:02d}.png'
        canvas.save(outdir / name)
        files.append({'file': f'{outdir.name}/{name}', 'w': canvas.size[0], 'h': canvas.size[1], 'cell': list(key)})
    return files
