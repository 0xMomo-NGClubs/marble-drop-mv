#!/usr/bin/env python3
"""自动出分段方案：读歌词和节拍，按歌词里的关键词给每一段配好道具、墙色、氛围和墙上的贴纸，直接写进 plan.json。

    python3 auto_plan.py <工程目录> [--themes love,night] [--seed 3] [--bars 8] [--force]

这样不用自己读歌词写方案，跑完就能渲染；想改哪一段，直接改 plan.json 里那一段的 prop / wall / fx / stickers（见 SKILL.md）。
做法：
  1. 分段：歌词里连着唱的几句（中间停不到 2.5 秒、加起来不超过 14 秒）算一段，段落起点落在这一句开口前的那一拍上；
     没人声的地方（前奏、间奏 ≥ 6 秒、尾奏）单独成段，前面加一条轨道。
  2. 定主题：每个主题有一串关键词（图库 assets/icons/index.json 里的 keywords，比如“雨 淋 伞”→ rain）。一段歌词里
     哪个主题对上的关键词最多就用哪个（一样多看谁先唱到）；一个都没有的段落沿用全曲出现最多的那几个主题。歌词一样的段落（几遍副歌）主题和道具也一样。
  3. 每个主题配好了一套搭配（THEMES 这张表）：几种道具轮着用、墙色、光线、氛围。歌词里明说了天气的（雨、风、雪、雷）再盖一层氛围。
  4. 贴纸直接用同名的图库主题（一个主题 16 个图标）。
纯音乐（没有 work/lyrics.json）：每 --bars 小节一段，主题按 music → stage → dream → … 轮着来。
"""
import argparse, json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import palette as pal_mod

# 主题 → 所属 OKLCH 墙色槽位（用于 --cover 封面配色映射）
THEME_WALL_SLOT = {
    'music': 'warm', 'home': 'warm', 'guofeng': 'warm', 'campus': 'warm', 'autumn': 'warm',
    'sunny': 'peach', 'love': 'peach', 'food': 'peach', 'toys': 'peach', 'animals': 'peach', 'spring': 'peach',
    'rain': 'cool', 'heartbreak': 'cool', 'sea': 'cool', 'winter': 'cool', 'travel': 'cool', 'city': 'cool',
    'night': 'night', 'dream': 'night', 'stage': 'night',
}

# 主题 → 道具（轮着用，"pic:…" 是图片立牌）、墙色、光线、氛围
THEMES = {
    'music':      dict(props=['bar', 'piano', 'note', 'vinyl', 'cassette'], wall='#ece3d6', light=1.0, fx='note', amt=0.6),
    'stage':      dict(props=['drum', 'cymbal', 'mic', 'tamb', 'tile', 'pic:beats'], wall='#e6e0ee', light=1.0, fx='spark', amt=0.8),
    'love':       dict(props=['heart', 'balloon', 'strawberry', 'lollipop'], wall='#f6e1e4', light=1.04, fx='heart', amt=0.7),
    'heartbreak': dict(props=['cloud', 'umbrella', 'leaf', 'moon'], wall='#d9dee6', light=0.9, fx='rain', amt=0.5),
    'rain':       dict(props=['umbrella', 'cloud', 'lotus'], wall='#cfd6de', light=0.85, fx='rain', amt=1.0),
    'sunny':      dict(props=['sun', 'flower', 'balloon', 'cloud'], wall='#f4ecd2', light=1.08, fx='spark', amt=0.7),
    'night':      dict(props=['moon', 'star', 'planet', 'lantern'], wall='#d8d9ea', light=0.9, fx='star', amt=0.8),
    'sea':        dict(props=['fish', 'duck', 'lotus', 'cloud'], wall='#d6ebf2', light=1.03, fx='bubble', amt=0.7),
    'winter':     dict(props=['snowflake', 'bell', 'cloud'], wall='#e3ecf3', light=0.96, fx='snow', amt=0.9),
    'autumn':     dict(props=['leaf', 'mushroom', 'book'], wall='#f0e2cc', light=1.0, fx='leaf', amt=0.8),
    'spring':     dict(props=['flower', 'leaf', 'bunny', 'mushroom'], wall='#e4efdc', light=1.05, fx='petal', amt=0.8),
    'campus':     dict(props=['book', 'bar', 'note', 'keycap'], wall='#ece8d8', light=1.03, fx='petal', amt=0.5),
    'city':       dict(props=['tile', 'keycap', 'cassette', 'vinyl'], wall='#e2e2e6', light=0.97, fx='spark', amt=0.5),
    'travel':     dict(props=['cloud', 'balloon', 'planet', 'star'], wall='#e0ecf0', light=1.04, fx='leaf', amt=0.5),
    'home':       dict(props=['lantern', 'flower', 'book', 'bear'], wall='#f1e6d6', light=1.02, fx='petal', amt=0.5),
    'guofeng':    dict(props=['lantern', 'lotus', 'moon', 'bell'], wall='#eee3d2', light=1.0, fx='petal', amt=0.7),
    'dream':      dict(props=['planet', 'star', 'moon', 'balloon'], wall='#e2ddf0', light=1.0, fx='star', amt=0.8),
    'animals':    dict(props=['cat', 'bear', 'bunny', 'duck', 'pic:pets'], wall='#f3ead8', light=1.04, fx='heart', amt=0.5),
    'toys':       dict(props=['balloon', 'lollipop', 'duck', 'donut', 'pic:sky'], wall='#f5ead0', light=1.05, fx='bubble', amt=0.6),
    'food':       dict(props=['donut', 'macaron', 'strawberry', 'lollipop', 'pic:sweets'], wall='#f6ecd6', light=1.04, fx='spark', amt=0.5),
}
INSTRUMENTAL = ['bar', 'piano', 'drum', 'tamb', 'bell', 'tile']      # 前奏 / 间奏 / 尾奏的道具，轮着用
CYCLE = ['music', 'stage', 'dream', 'sunny', 'night', 'toys', 'animals', 'food']     # 纯音乐时主题轮着来
# 歌词里明说了天气：氛围跟着走（盖在主题自带的氛围上）
WEATHER = [(r'暴雨|暴风雨|雷|闪电', 'storm', 1.0), (r'风.{0,6}雨|雨.{0,6}风', 'rain+wind', 1.0), (r'雨|淋', 'rain', 1.0), (r'雪', 'snow', 1.0),
           (r'落叶|枫', ['leaf', 'wind'], 0.9), (r'风', 'wind', 0.8), (r'花瓣|花落|樱', 'petal', 0.9), (r'流星|星空|繁星|星星', 'star', 0.9), (r'泡泡|泡沫', 'bubble', 0.9)]
BALLS = ['#2f7df6', '#ff5d5d', '#22b8a6', '#8b5cf6', '#f59f00']


def keywords():
    p = ROOT / 'assets' / 'icons' / 'index.json'
    idx = json.loads(p.read_text())['themes'] if p.exists() else {}
    return {k: v.get('keywords', []) for k, v in idx.items()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('project')
    ap.add_argument('--themes', default='', help='只在这几个主题里挑（逗号分隔），比如 love,night,rain')
    ap.add_argument('--seed', type=int, default=0, help='换一种道具轮换顺序 / 换一面墙')
    ap.add_argument('--bars', type=int, default=8, help='纯音乐：每多少小节一段')
    ap.add_argument('--cover', default='', help='专辑封面图片：提取 OKLCH 护眼配色覆盖墙色与道具色盘')
    ap.add_argument('--mode', default='pastel', choices=['pastel', 'dark'], help='配色明暗模式：pastel 浅色纸墙（默认）/ dark 丝绒暗黑夜色')
    ap.add_argument('--hit-style', default='flash', choices=['flash', 'awaken'], help='道具受击表现：flash 瞬时闪光（默认）/ awaken 永久觉醒点亮')
    ap.add_argument('--hit-light', action='store_true', help='开启碰撞动态彩色 3D PointLight 照墙')
    ap.add_argument('--force', action='store_true', help='plan.json 已经手改过也重写')
    a = ap.parse_args()
    proj = Path(a.project).resolve()
    plan_path = proj / 'plan.json'
    plan = json.loads(plan_path.read_text())
    if plan.get('sections') and not plan.get('auto', True) and not a.force:
        sys.exit('plan.json 是手改过的（"auto": false），不覆盖；确定要重新自动出就加 --force')
    beats = json.loads((proj / 'work/beats.json').read_text())
    b = beats['beats']
    dur = beats['duration']
    lj = proj / 'work/lyrics.json'
    lyr = json.loads(lj.read_text()) if lj.exists() else None
    lines = lyr['lines'] if lyr and lyr.get('lines') else []
    kw = keywords()
    allow = [t for t in (a.themes.split(',') if a.themes else THEMES) if t in THEMES]
    if kw:
        allow = [t for t in allow if t in kw] or allow
    beat_before = lambda t: max([x for x in b if x <= t - 0.1] or [0.0])

    # 1. 分段
    segs = []       # { t, text, vocal }
    if lines:
        groups, cur = [], []
        for ln in lines:
            if cur and (ln['t0'] - cur[-1]['t1'] > 2.5 or ln['t1'] - cur[0]['t0'] > 14 or len(cur) >= 4):
                groups.append(cur); cur = []
            cur.append(ln)
        if cur:
            groups.append(cur)
        first = beats.get('first', 0)
        if groups[0][0]['t0'] - first > 4:
            segs.append({'t': 0.0, 'text': '', 'vocal': False, 'name': '前奏'})
        for n, g in enumerate(groups):
            t = 0.0 if not segs else round(beat_before(g[0]['t0']) - 0.03, 2)
            gap = g[0]['t0'] - groups[n - 1][-1]['t1'] if n else 0
            if n and gap >= 6:      # 间奏单独成段：从上一段唱完后的那一拍起
                t_int = round(min([x for x in b if x >= groups[n - 1][-1]['t1'] + 0.3] or [t]) - 0.03, 2)
                if t - t_int >= 3.5:
                    segs.append({'t': t_int, 'text': '', 'vocal': False, 'name': '间奏'})
            segs.append({'t': t, 'text': ' '.join(l['text'] for l in g), 'vocal': True, 'after_gap': n == 0 or gap >= 4})
        end = groups[-1][-1]['t1']
        if beats.get('last', dur) - end > 6:
            segs.append({'t': round(min([x for x in b if x >= end + 0.3] or [end + 0.3]) - 0.03, 2), 'text': '', 'vocal': False, 'name': '尾奏'})
    else:
        i0 = next((i for i, t in enumerate(b) if t >= beats.get('first', 0) - 0.03), 0)
        for n, i in enumerate(range(i0, len(b), 4 * a.bars)):
            if b[i] > beats.get('last', dur) - 4:
                break
            segs.append({'t': 0.0 if n == 0 else round(b[i] - 0.03, 2), 'text': '', 'vocal': False, 'name': f'第 {n + 1} 段', 'cycle': n})
    # 太短的段并到前一段（道具换得太勤看不清）
    out = []
    for s in segs:
        if out and s['t'] - out[-1]['t'] < 3.0:
            out[-1]['text'] = (out[-1]['text'] + ' ' + s['text']).strip()
            out[-1]['vocal'] = out[-1]['vocal'] or s['vocal']
            continue
        out.append(s)
    segs = out
    segs[0]['t'] = 0.0

    # 2. 主题
    # 带“风”“雨”“雪”“花”字但说的不是天气的词，配主题和氛围之前先拿掉（“风化千年的誓言”不是刮风）
    NOT_WEATHER = re.compile(r'风化|风景|风格|风采|风流|风情|风光|风尘|风华|风雅|风筝|风度|风骚|作风|雪白|雪亮|花费|花样|花心|烟花')
    for s in segs:
        s['raw'], s['text'] = s['text'], NOT_WEATHER.sub('', s['text'])

    def score(text):
        """每个主题有几个关键词在这段歌词里出现了（一个词出现几遍只算一次，“从前从前”不该压过“放晴”）。"""
        sc = {t: sum(k in text for k in kw.get(t, [])) for t in allow}
        return {t: v for t, v in sc.items() if v > 0}

    def first_at(text, t):
        return min((text.find(k) for k in kw.get(t, []) if k in text), default=1e9)

    whole = score(' '.join(s['text'] for s in segs))
    ranked = sorted(whole, key=lambda t: -whole[t]) or [t for t in CYCLE if t in allow] or allow
    memo, n_fb = {}, 0
    for s in segs:
        if not s['vocal']:
            s['theme'] = 'music' if 'cycle' not in s else [t for t in CYCLE if t in allow or not a.themes][s['cycle'] % len(CYCLE)]
            continue
        key = re.sub(r'\W', '', s['text'])[:14]
        if key not in memo:
            sc = score(s['text'])
            if sc:
                memo[key] = max(sc, key=lambda t: (sc[t], -first_at(s['text'], t)))      # 一样多的时候，看谁的关键词先唱到
            else:       # 这一段没有关键词：在全曲最常出现的几个主题里轮
                memo[key] = ranked[n_fb % min(3, len(ranked))]
                n_fb += 1
        s['theme'] = memo[key]

    cover_pal = None
    if a.cover:
        cpath = Path(a.cover).expanduser().resolve()
        if cpath.exists():
            cover_pal = pal_mod.build_palette(cpath, mode=a.mode)
            (proj / 'work' / 'palette.json').write_text(json.dumps(cover_pal, ensure_ascii=False, indent=2), encoding='utf-8')
            pal_mod.save_preview_card(cover_pal, proj / 'work' / 'palette_preview.png')
            print(f'封面 OKLCH 配色（{a.mode}）：墙色 {cover_pal["walls"]} → work/palette_preview.png')
        else:
            print(f'警告：找不到封面图 {cpath}，改用内置主题配色')

    # 3. 搭配
    used, last_prop, pmemo, n_inst = {}, None, {}, a.seed
    sections = []
    for n, s in enumerate(segs):
        th = THEMES[s['theme']]
        if not s['vocal'] and 'cycle' not in s:
            prop = INSTRUMENTAL[n_inst % len(INSTRUMENTAL)]
            n_inst += 1
        else:
            key = re.sub(r'\W', '', s['text'])[:14] or f'#{n}'
            if key not in pmemo:
                k = used.get(s['theme'], a.seed)
                prop = th['props'][k % len(th['props'])]
                if prop == last_prop and len(th['props']) > 1:
                    k += 1
                    prop = th['props'][k % len(th['props'])]
                used[s['theme']] = k + 1
                pmemo[key] = prop
            prop = pmemo[key]
        last_prop = prop
        fx, amt = th['fx'], th['amt']
        for pat, f, am in WEATHER:
            if s['text'] and re.search(pat, s['text']):
                fx, amt = f, am
                break
        wall, light = th['wall'], th['light']
        if isinstance(fx, str) and ('rain' in fx or fx == 'storm'):
            wall, light = '#cfd6de', 0.85
        if cover_pal:
            slot = THEME_WALL_SLOT.get(s['theme'], 'warm')
            if isinstance(fx, str) and ('rain' in fx or fx == 'storm'):
                slot = 'cool'
            wall = cover_pal['walls'][slot]
        elif a.mode == 'dark':
            wall = pal_mod.dark_wall_for(wall)
        if a.mode == 'dark':
            light = round(min(1.05, max(0.88, light)), 2)
        name = s.get('name') or re.sub(r'\s+', ' ', s['raw'])[:16]
        sec = {'t': s['t'], 'name': f'{name}（{s["theme"]}）', 'prop': prop, 'wall': wall, 'light': light, 'fx': fx, 'fxAmt': amt, 'stickers': [s['theme']]}
        if cover_pal:
            # 轮换封面提取出的 OKLCH 协调道具色盘（避开自带固定色的太阳/白云）
            if prop not in ('sun', 'cloud', 'cymbal', 'lotus') and not str(prop).startswith('pic:'):
                acc = cover_pal['accents']
                rot = n % len(acc)
                sec['palette'] = acc[rot:] + acc[:rot]
            sec['accent'] = cover_pal['highlighters'][n % len(cover_pal['highlighters'])]
        # 轨道只放在大段落的开头：前面隔了一段没人声的（主歌、副歌进来），或者间奏 / 尾奏；两条轨道至少隔 20 秒
        prev_rail = max((x['t'] for x in sections if x.get('rail')), default=-99)
        if n > 0 and s['t'] - prev_rail >= 20 and (s.get('after_gap') or not s['vocal']):
            sec['rail'] = True
        sections.append(sec)

    plan['sections'] = sections
    plan['auto'] = True
    plan.setdefault('seed', 1)
    if a.seed:
        plan['seed'] = a.seed
    plan.setdefault('lead', 2.2)
    plan['ball'] = {'color': cover_pal['ball'] if cover_pal else BALLS[a.seed % len(BALLS)]}
    if a.mode == 'dark':
        plan['themeMode'] = 'dark'
        plan['wall'] = sections[0]['wall'] if sections else '#242333'
    else:
        plan.pop('themeMode', None)
    if a.hit_style == 'awaken':
        plan['hitStyle'] = 'awaken'
    else:
        plan.pop('hitStyle', None)
    if a.hit_light or a.hit_style == 'awaken' or a.mode == 'dark':
        plan['hitLight'] = True
    else:
        plan.pop('hitLight', None)
    for k in ('stickerStyle', 'cover'):
        plan.pop(k, None)
    plan.setdefault('stickerSets', {})
    plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=1))
    print(f'{plan_path}：{len(sections)} 段' + ('' if lines else '（没有歌词：按小节分段、全部踩拍点）'))
    for s in sections:
        m, sec = divmod(s['t'], 60)
        fx = s['fx'] if isinstance(s['fx'], str) else '+'.join(s['fx'])
        print(f'  {int(m)}:{sec:05.2f}  {"轨道 " if s.get("rail") else "     "}{s["prop"]:11s} {fx:10s} {s["name"]}')
    if lines and not whole:
        print('提醒：歌词里一个主题关键词都没对上（外语歌？），主题是按默认顺序轮的；可以用 --themes 指定，比如 --themes love,night')
    print('想改哪一段：直接改 plan.json 里那一段的 prop / wall / fx / stickers，改完把 "auto" 改成 false（免得被重新覆盖）')


if __name__ == '__main__':
    main()
