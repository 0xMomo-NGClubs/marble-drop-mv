#!/usr/bin/env python3
"""专辑封面 OKLCH 感知安全配色引擎（纯 numpy + Pillow，零额外依赖）。

    python3 palette.py <封面图.jpg> --out work/palette.json [--mode pastel|dark] [--preview work/palette_preview.png]

从任意专辑封面通过确定性 K-Means++ 聚类提取主色相，在 OKLCH 感知均匀色彩空间中映射为：
  - pastel 模式：护眼浅纸墙面（L=0.91–0.945, C=0.022–0.034）+ 明快协调的道具/荧光笔色盘
  - dark   模式：丝绒深邃夜色墙面（L=0.17–0.21, C=0.028–0.042）+ 高对比发光道具/荧光笔色盘
即使不提供封面图，也可通过 dark_wall_for(hex) 把任意浅色主题墙色无损映射到对应色相的暗黑墙面。
"""
import argparse
import json
import math
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw


def srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def linear_to_srgb(c: float) -> float:
    c = max(0.0, min(1.0, c))
    return 12.92 * c if c <= 0.0031308 else 1.055 * (c ** (1.0 / 2.4)) - 0.055


def hex_to_rgb(hx: str) -> tuple:
    s = hx.lstrip('#')
    if len(s) == 3:
        s = ''.join(c * 2 for c in s)
    return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)


def rgb_to_hex(rgb: tuple) -> str:
    return f'#{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}'


def rgb_to_oklch(r: int, g: int, b: int) -> tuple:
    lr, lg, lb = srgb_to_linear(r / 255.0), srgb_to_linear(g / 255.0), srgb_to_linear(b / 255.0)
    l_ = 0.4122214708 * lr + 0.5363325363 * lg + 0.0514459929 * lb
    m_ = 0.2119034982 * lr + 0.6806995451 * lg + 0.1073969566 * lb
    s_ = 0.0883024619 * lr + 0.2817188376 * lg + 0.6299787005 * lb

    l_c = math.copysign(abs(l_) ** (1.0 / 3.0), l_)
    m_c = math.copysign(abs(m_) ** (1.0 / 3.0), m_)
    s_c = math.copysign(abs(s_) ** (1.0 / 3.0), s_)

    L = 0.2104542553 * l_c + 0.7936177850 * m_c - 0.0040720468 * s_c
    a = 1.9779984951 * l_c - 2.4285922050 * m_c + 0.4505937099 * s_c
    b_ = 0.0259040371 * l_c + 0.7827717662 * m_c - 0.8086757660 * s_c

    C = math.hypot(a, b_)
    h = (math.degrees(math.atan2(b_, a)) + 360.0) % 360.0
    return L, C, h


def oklch_to_rgb(L: float, C: float, h_deg: float) -> tuple:
    h_rad = math.radians(h_deg)
    a = C * math.cos(h_rad)
    b = C * math.sin(h_rad)

    l_ = L + 0.3963377774 * a + 0.2158037573 * b
    m_ = L - 0.1055613458 * a - 0.0638541728 * b
    s_ = L - 0.0894841775 * a - 1.2914855480 * b

    l3, m3, s3 = l_ ** 3, m_ ** 3, s_ ** 3
    lr = +4.0767416621 * l3 - 3.3077115913 * m3 + 0.2309699292 * s3
    lg = -1.2684380046 * l3 + 2.6097574011 * m3 - 0.3413193965 * s3
    lb = -0.0041960863 * l3 - 0.7034186147 * m3 + 1.7076147010 * s3

    return (
        int(round(linear_to_srgb(lr) * 255)),
        int(round(linear_to_srgb(lg) * 255)),
        int(round(linear_to_srgb(lb) * 255)),
    )


def dark_wall_for(light_hex: str) -> str:
    """把任意浅色主题墙色转换为同色相的 OKLCH 护眼暗色墙面。"""
    _, C, h = rgb_to_oklch(*hex_to_rgb(light_hex))
    return rgb_to_hex(oklch_to_rgb(0.20, max(0.022, min(0.044, C * 1.15)), h))


def _kmeans_np(pixels: np.ndarray, k: int = 8, iters: int = 18, seed: int = 42):
    """纯 numpy 确定性 K-Means++ 聚类。"""
    rng = np.random.default_rng(seed)
    n = len(pixels)
    # 采样最多 6000 像素加速聚类
    pts = pixels[rng.choice(n, min(n, 6000), replace=False)] if n > 6000 else pixels
    centers = np.empty((k, 3), dtype=np.float32)
    centers[0] = pts[int(rng.integers(0, len(pts)))]
    d2 = np.sum((pts - centers[0]) ** 2, axis=1)
    for c in range(1, k):
        s = float(d2.sum())
        if s <= 1e-9:
            centers[c] = pts[int(rng.integers(0, len(pts)))]
        else:
            probs = d2 / s
            centers[c] = pts[int(rng.choice(len(pts), p=probs))]
        d2 = np.minimum(d2, np.sum((pts - centers[c]) ** 2, axis=1))

    for _ in range(iters):
        dists = np.sum((pts[:, None, :] - centers[None, :, :]) ** 2, axis=2)
        labels = np.argmin(dists, axis=1)
        new_centers = centers.copy()
        for c in range(k):
            m = labels == c
            if np.any(m):
                new_centers[c] = pts[m].mean(axis=0)
        if np.allclose(new_centers, centers, atol=0.5):
            centers = new_centers
            break
        centers = new_centers

    dists = np.sum((pixels[:, None, :] - centers[None, :, :]) ** 2, axis=2)
    labels = np.argmin(dists, axis=1)
    counts = np.bincount(labels, minlength=k)
    return centers, counts


def hue_dist(h1: float, h2: float) -> float:
    d = abs(h1 - h2) % 360.0
    return min(d, 360.0 - d)


def pick_closest_hue(hues: list, target_h: float, max_diff: float = 55.0) -> float:
    if not hues:
        return target_h
    best = min(hues, key=lambda h: hue_dist(h, target_h))
    return best if hue_dist(best, target_h) <= max_diff else target_h


def build_palette(cover_path: Path, mode: str = 'pastel') -> dict:
    img = Image.open(cover_path).convert('RGB').resize((140, 140), Image.Resampling.LANCZOS)
    pixels = np.array(img, dtype=np.float32).reshape(-1, 3)
    centers, counts = _kmeans_np(pixels, k=8)
    order = np.argsort(counts)[::-1]

    raw_clusters = []
    chromatic_hues = []
    for idx in order:
        r, g, b = [int(round(float(v))) for v in centers[idx]]
        L, C, h = rgb_to_oklch(r, g, b)
        raw_clusters.append({
            'hex': rgb_to_hex((r, g, b)),
            'weight': round(float(counts[idx] / len(pixels)), 3),
            'oklch': [round(L, 3), round(C, 3), round(h, 1)],
        })
        if C >= 0.035:
            chromatic_hues.append(h)

    h_warm = pick_closest_hue(chromatic_hues, 78.0, 42.0)
    h_peach = pick_closest_hue(chromatic_hues, 52.0, 38.0)
    h_sky = pick_closest_hue(chromatic_hues, 238.0, 45.0)
    h_lavender = pick_closest_hue(chromatic_hues, 290.0, 38.0)
    h_coral = pick_closest_hue(chromatic_hues, 24.0, 38.0)
    h_mint = pick_closest_hue(chromatic_hues, 152.0, 38.0)

    if mode == 'dark':
        walls = {
            'warm': rgb_to_hex(oklch_to_rgb(0.20, 0.030, h_warm)),
            'peach': rgb_to_hex(oklch_to_rgb(0.21, 0.036, h_peach)),
            'cool': rgb_to_hex(oklch_to_rgb(0.20, 0.042, h_sky)),
            'night': rgb_to_hex(oklch_to_rgb(0.18, 0.044, h_lavender)),
        }
        accents = [
            rgb_to_hex(oklch_to_rgb(0.76, 0.170, h_coral)),
            rgb_to_hex(oklch_to_rgb(0.83, 0.160, h_warm)),
            rgb_to_hex(oklch_to_rgb(0.78, 0.160, h_sky)),
            rgb_to_hex(oklch_to_rgb(0.80, 0.160, h_mint)),
            rgb_to_hex(oklch_to_rgb(0.77, 0.165, h_lavender)),
            rgb_to_hex(oklch_to_rgb(0.79, 0.170, (h_coral + 320.0) % 360.0)),
        ]
        highlighters = [
            rgb_to_hex(oklch_to_rgb(0.74, 0.155, h_peach)),
            rgb_to_hex(oklch_to_rgb(0.73, 0.160, h_coral)),
            rgb_to_hex(oklch_to_rgb(0.78, 0.150, h_warm)),
            rgb_to_hex(oklch_to_rgb(0.75, 0.150, h_sky)),
            rgb_to_hex(oklch_to_rgb(0.74, 0.155, h_lavender)),
        ]
        ball_color = rgb_to_hex(oklch_to_rgb(0.68, 0.18, h_sky))
    else:
        walls = {
            'warm': rgb_to_hex(oklch_to_rgb(0.935, 0.024, h_warm)),
            'peach': rgb_to_hex(oklch_to_rgb(0.930, 0.030, h_peach)),
            'cool': rgb_to_hex(oklch_to_rgb(0.925, 0.028, h_sky)),
            'night': rgb_to_hex(oklch_to_rgb(0.910, 0.034, h_lavender)),
        }
        accents = [
            rgb_to_hex(oklch_to_rgb(0.72, 0.155, h_coral)),
            rgb_to_hex(oklch_to_rgb(0.78, 0.145, h_warm)),
            rgb_to_hex(oklch_to_rgb(0.73, 0.135, h_sky)),
            rgb_to_hex(oklch_to_rgb(0.76, 0.140, h_mint)),
            rgb_to_hex(oklch_to_rgb(0.72, 0.145, h_lavender)),
            rgb_to_hex(oklch_to_rgb(0.75, 0.150, (h_coral + 335.0) % 360.0)),
        ]
        highlighters = [
            rgb_to_hex(oklch_to_rgb(0.84, 0.105, h_peach)),
            rgb_to_hex(oklch_to_rgb(0.83, 0.115, h_coral)),
            rgb_to_hex(oklch_to_rgb(0.86, 0.100, h_warm)),
            rgb_to_hex(oklch_to_rgb(0.84, 0.095, h_sky)),
            rgb_to_hex(oklch_to_rgb(0.83, 0.105, h_lavender)),
        ]
        ball_color = rgb_to_hex(oklch_to_rgb(0.56, 0.18, h_sky))

    return {
        'source_cover': str(cover_path.resolve()),
        'mode': mode,
        'raw_clusters': raw_clusters,
        'walls': walls,
        'accents': accents,
        'highlighters': highlighters,
        'ball': ball_color,
    }


def save_preview_card(palette: dict, out_png: Path) -> None:
    w, h = 900, 320
    bg = '#16161d' if palette.get('mode') == 'dark' else '#ffffff'
    card = Image.new('RGB', (w, h), bg)
    draw = ImageDraw.Draw(card)
    x = 20
    for c in palette['raw_clusters'][:6]:
        draw.rounded_rectangle([x, 20, x + 130, 100], radius=12, fill=c['hex'])
        x += 145
    x = 20
    for hx in palette['walls'].values():
        draw.rounded_rectangle([x, 120, x + 200, 200], radius=12, fill=hx, outline='#888888')
        x += 215
    x = 20
    for hx in palette['accents']:
        draw.rounded_rectangle([x, 220, x + 130, 300], radius=12, fill=hx)
        x += 145
    out_png.parent.mkdir(parents=True, exist_ok=True)
    card.save(out_png)


def main():
    ap = argparse.ArgumentParser(description='从专辑封面提取 OKLCH 护眼安全配色')
    ap.add_argument('cover', help='专辑封面图片路径')
    ap.add_argument('--out', required=True, help='输出 palette.json 路径')
    ap.add_argument('--mode', choices=['pastel', 'dark'], default='pastel')
    ap.add_argument('--preview', default='', help='可选：输出色卡预览图 PNG')
    a = ap.parse_args()

    pal = build_palette(Path(a.cover), mode=a.mode)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(pal, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'OKLCH 封面配色（{a.mode}）→ {out}')
    print('  墙色：', pal['walls'])
    print('  道具：', pal['accents'])
    if a.preview:
        save_preview_card(pal, Path(a.preview))
        print(f'  色卡预览 → {a.preview}')


if __name__ == '__main__':
    main()
