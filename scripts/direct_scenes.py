#!/usr/bin/env python3
"""根据歌词意象自动生成导演级诗意特效脚本 work/director.json（供 Agent 或用户进一步精修）。

    python3 direct_scenes.py <工程目录> [--force]

读取 work/lyrics.json，按歌词关键词自动编排：
  - custom_animations：乌鸦/飞鸟/蜻蜓飞过（flock_flyby）、玫瑰花瓣雨（rose_bloom_scatter）、
    漂浮钢琴键波浪（piano_wave）、月光聚光灯（moonlight_spotlight）、黑胶纹理（vinyl_crackle）、
    烛火光斑（candle_flicker）、闪电（lightning_flash）
  - lyric_bursts：逐字锁定关键词意象爆发（花/风/星/雨/雪/爱/光）
也可搭配工程目录下的 <工程目录>/custom_fx.js 插件实现单曲专属特效。
"""
import argparse
import json
import re
import sys
from pathlib import Path

ANIM_RULES = [
    (r'乌鸦|鸦|黑鸟', dict(type='flock_flyby', shape='crow', direction='right', color='#2C2836', count=7, scale=1.1)),
    (r'鸽|飞鸟|海鸥|白鸥|燕|鸿雁', dict(type='flock_flyby', shape='dove', direction='left', color='#F4F6FA', count=6, scale=1.05)),
    (r'蜻蜓|蝴蝶|蝶', dict(type='flock_flyby', shape='dragonfly', direction='right', color='#6EC6FF', secondary_color='#D9F3FF', count=6, scale=1.0)),
    (r'玫瑰|蔷薇|花开|落花|花海|樱花', dict(type='rose_bloom_scatter', color='#FF8FA8', secondary_color='#FFF0F4', count=16, scale=1.0)),
    (r'钢琴|琴键|弹奏|肖邦|夜曲|旋律', dict(type='piano_wave', color='#FFF8EE', secondary_color='#E6C88A', count=10, scale=1.0)),
    (r'月光|月亮|月色|夜色|月下|星空', dict(type='moonlight_spotlight', color='#9EB8FF')),
    (r'黑胶|唱片|留声机|旧时光|回忆|从前', dict(type='vinyl_crackle', color='#C6B094')),
    (r'烛|灯火|晚安|梦里|萤火|微光', dict(type='candle_flicker', color='#FFCA6B', count=10, scale=1.0)),
    (r'闪电|雷声|雷鸣|惊雷', dict(type='lightning_flash', duration=0.8)),
]

BURST_CHARS = {
    '花': 'petal_bloom', '樱': 'petal_bloom', '瓣': 'petal_bloom',
    '风': 'wind_swirl', '吹': 'wind_swirl',
    '星': 'star_flare', '月': 'star_flare', '光': 'golden_fountain', '晴': 'golden_fountain',
    '爱': 'heart_pop', '心': 'heart_pop', '吻': 'heart_pop',
    '雨': 'rain_splash', '泪': 'rain_splash',
    '雪': 'snow_burst',
}


def build_director_cues(lyrics: dict, title: str = '') -> dict:
    anims = []
    bursts = []
    last_anim_end = {}
    last_burst_t = -9.0

    for ln in lyrics.get('lines', []):
        text = ln.get('text', '')
        t0 = float(ln.get('t0', 0.0))
        t1 = float(ln.get('t1', t0 + 3.0))

        for pat, tpl in ANIM_RULES:
            if re.search(pat, text):
                atype = tpl['type']
                if t0 < last_anim_end.get(atype, -99.0) + 8.0:
                    continue
                dur = float(tpl.get('duration', max(3.6, min(6.5, t1 - t0 + 1.4))))
                cue = {**tpl, 'start': round(max(0.2, t0 - 0.15), 2), 'duration': round(dur, 2), 'line': text}
                anims.append(cue)
                last_anim_end[atype] = t0 + dur
                break

        for u in ln.get('units', []):
            ch = u.get('c', '')[:1]
            if ch in BURST_CHARS:
                ut = float(u.get('t', t0))
                if ut - last_burst_t >= 3.2:
                    bursts.append({
                        'time': round(ut, 3),
                        'char': ch,
                        'burst_type': BURST_CHARS[ch],
                        'line': text,
                    })
                    last_burst_t = ut
                    break

    return {
        'song': title,
        'auto': True,
        'custom_animations': anims,
        'lyric_bursts': bursts,
    }


def main():
    ap = argparse.ArgumentParser(description='自动生成导演级诗意特效脚本 work/director.json')
    ap.add_argument('project', help='工程目录')
    ap.add_argument('--force', action='store_true', help='覆盖手改过的 director.json')
    a = ap.parse_args()

    proj = Path(a.project).resolve()
    out = proj / 'work' / 'director.json'
    if out.exists() and not a.force:
        cur = json.loads(out.read_text(encoding='utf-8'))
        if cur.get('auto') is False:
            print(f'work/director.json 是手改过的（"auto": false），保留不动')
            return
    lyr_path = proj / 'work' / 'lyrics.json'
    if not lyr_path.exists():
        print('没有 work/lyrics.json，跳过自动导演特效生成')
        return
    plan = json.loads((proj / 'plan.json').read_text(encoding='utf-8'))
    lyrics = json.loads(lyr_path.read_text(encoding='utf-8'))
    cues = build_director_cues(lyrics, plan.get('title', ''))
    out.write_text(json.dumps(cues, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'导演特效脚本：{len(cues["custom_animations"])} 条诗意动画、{len(cues["lyric_bursts"])} 个逐字意象爆发 → {out}')


if __name__ == '__main__':
    main()
