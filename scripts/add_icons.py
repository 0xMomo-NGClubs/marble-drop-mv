#!/usr/bin/env python3
"""往图库里加自己的图标（墙上的贴纸）或图片立牌（被球砸的道具）。有图片生成模型的话，这是让视频更贴歌的最省事的办法。

  ① 让图片模型出一张 N×N 的贴纸拼图（提示词用下面这条命令打印出来的），存成 PNG：
        python3 add_icons.py --prompt 4 "小笼包、生煎、豆浆、油条、……（按从左到右、从上到下列 16 个）"
  ② 切图、命名、登记进图库：
        python3 add_icons.py 拼图.png --theme breakfast --zh 早餐 --names xiaolongbao,shengjian,doujiang,youtiao,… \\
                             [--keywords 早餐,早上,包子,豆浆] [--zh-names 小笼包,生煎,…] [--grid 4] [--prop] [--fx spark]
     也可以给一个文件夹（里面每个透明 PNG 是一个图标，文件名就是图标名）：
        python3 add_icons.py 文件夹/ --theme breakfast --zh 早餐 [--keywords …]

  · --theme    组名（英文小写），plan.json 里 "stickers": ["breakfast"] 就能用；已有的组名会往里追加 / 覆盖同名图标
  · --keywords 歌词里出现这些词时 auto_plan.py 会自动选这一组（只对贴纸有用）
  · --prop     登记成图片立牌（存到 assets/props），plan.json 里 "prop": "pic:breakfast"；立牌要选轮廓接近圆形的东西
  · 拼图最好是透明背景；纯绿幕 / 纯白底也行（按四角的颜色抠掉）。数量切不对时看打印出来的提示，多半是两个贴纸挨得太近

只想这一支视频用、不想进图库：把透明图放到 <工程目录>/stickers/<组名>/ 里，plan.json 里直接写这个组名。
"""
import argparse, json, re, sys, tempfile
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))

STYLE = '可爱的手绘卡通贴纸，扁平插画，线条圆润，深色勾边，颜色明亮柔和，每个贴纸外面都有一圈白色粗描边（模切贴纸风格）'
PROP_STYLE = '圆滚滚的可爱卡通徽章，每一个都是饱满紧凑、接近圆形的轮廓，正面视角，扁平插画，线条圆润，深色勾边，颜色鲜艳明亮，外面一圈白色粗描边（模切贴纸风格）'


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('src', nargs='?', help='拼图图片，或者装着单张透明图的文件夹')
    ap.add_argument('--prompt', nargs=2, metavar=('N', '内容'), help='只打印给图片模型用的提示词：N = 每行几个（3 或 4），内容 = 按顺序列出每个贴纸')
    ap.add_argument('--theme')
    ap.add_argument('--zh', default='')
    ap.add_argument('--names', default='', help='图标的英文名，逗号分隔，顺序 = 从左到右、从上到下')
    ap.add_argument('--zh-names', default='')
    ap.add_argument('--keywords', default='')
    ap.add_argument('--grid', type=int, default=4)
    ap.add_argument('--prop', action='store_true')
    ap.add_argument('--fx', default='spark', help='立牌被砸时溅出来的小东西：note / spark / heart / star / petal / drop')
    a = ap.parse_args()
    if a.prompt:
        n, items = int(a.prompt[0]), a.prompt[1]
        print(f'一张贴纸合集图：{n * n} 个互不相同的贴纸，整齐排成 {n} 行 {n} 列的网格，每个贴纸大小相近、各占一格、位于格子正中，彼此间距均匀、互不接触、互不重叠，四周留边。'
              f'画风：{PROP_STYLE if a.prop else STYLE}。不要任何文字、字母、数字和水印。透明背景（做不了透明就用纯绿色 #00FF00 背景，贴纸本身不要出现绿色）。'
              f'画面是正方形。按从左到右、从上到下的顺序，贴纸内容依次是：{items}。')
        return
    if not a.src or not a.theme:
        ap.error('要给图片（或文件夹）和 --theme')
    if not re.fullmatch(r'[a-z][a-z0-9_]*', a.theme):
        ap.error('--theme 用英文小写字母、数字、下划线（比如 breakfast）')
    from iconlib import save_icon, load_index, contact_sheet
    kind = 'props' if a.prop else 'icons'
    src = Path(a.src).expanduser()
    out = ROOT / 'assets' / kind / a.theme
    zh = [x.strip() for x in a.zh_names.split(',')] if a.zh_names else []
    added = []
    if src.is_dir():
        files = sorted(f for f in src.iterdir() if f.suffix.lower() in ('.png', '.webp'))
        if not files:
            sys.exit(f'{src} 里没有 PNG / WebP 图片')
        for i, f in enumerate(files):
            name = re.sub(r'[^a-z0-9_]+', '_', f.stem.lower()).strip('_') or f'icon{i + 1}'
            w, h = save_icon(Image.open(f), out / f'{name}.webp')
            added.append({'name': name, 'zh': zh[i] if i < len(zh) else f.stem, 'file': f'{a.theme}/{name}.webp', 'w': w, 'h': h})
    else:
        from sheet_split import split
        names = [x.strip() for x in a.names.split(',') if x.strip()]
        expect = a.grid * a.grid
        if len(names) != expect:
            sys.exit(f'--names 要正好 {expect} 个（{a.grid}×{a.grid}），现在是 {len(names)} 个')
        bad = [n for n in names if not re.fullmatch(r'[a-z][a-z0-9_]*', n)]
        if bad or len(set(names)) != len(names):
            sys.exit(f'图标名用英文小写、不能重复：{bad or "有重名"}')
        with tempfile.TemporaryDirectory() as td:
            cut = split(src, Path(td) / 'x', expect, size=640)
            cells = {tuple(f['cell']): Path(td) / f['file'] for f in cut}
            if len(cut) != expect or len(cells) != expect:
                sys.exit(f'切出 {len(cut)} 个、占了 {len(cells)} 格，应该是 {expect} 个：这张拼图里有贴纸粘在一起、出了格子，或者少画了。'
                         f'让图片模型重出一张（强调“各占一格、互不接触”），或者把贴纸一个个存成透明 PNG 放进文件夹再加')
            for i, name in enumerate(names):
                w, h = save_icon(Image.open(cells[(i // a.grid, i % a.grid)]), out / f'{name}.webp')
                added.append({'name': name, 'zh': zh[i] if i < len(zh) else name, 'file': f'{a.theme}/{name}.webp', 'w': w, 'h': h})
    idx_path = ROOT / 'assets' / kind / 'index.json'
    idx = load_index(ROOT, kind)
    t = idx['themes'].setdefault(a.theme, {'zh': a.zh or a.theme, 'icons': []})
    if a.zh:
        t['zh'] = a.zh
    if a.prop:
        t['fx'] = a.fx
    elif a.keywords:
        t['keywords'] = sorted(set(t.get('keywords', [])) | {k.strip() for k in a.keywords.split(',') if k.strip()})
    have = {i['name']: i for i in t['icons']}
    for i in added:
        have[i['name']] = i
    t['icons'] = list(have.values())
    idx_path.write_text(json.dumps(idx, ensure_ascii=False, indent=1))
    contact_sheet(ROOT, kind)
    use = f'"prop": "pic:{a.theme}"' if a.prop else f'"stickers": ["{a.theme}"]'
    print(f'加了 {len(added)} 个 → assets/{kind}/{a.theme}/（这一组现在 {len(t["icons"])} 个）。plan.json 里这样用：{use}')
    print(f'一览图：{ROOT / "assets" / kind / "_一览.jpg"}')
    if not a.prop and not t.get('keywords'):
        print('提醒：这一组还没有关键词（--keywords），auto_plan.py 不会自动选它，要在 plan.json 里手写')


if __name__ == '__main__':
    main()
