"""预制图库：assets/icons（墙上的贴纸，按主题分组）和 assets/props（图片立牌道具）。

index.json:
  { "themes": { "rain": { "zh": "雨天", "keywords": ["雨", …], "icons": [ { "name": "umbrella", "zh": "雨伞", "file": "rain/umbrella.webp", "w": 320, "h": 384 }, … ] } } }
"""
import json
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

SIZE = 384      # 图标最长边（成片里一张贴纸最大约 330 px）


def save_icon(im, path, size=SIZE):
    """裁掉四周的透明边、缩到最长边 size、四周留 6 px 透明边（贴图采样不漏边），存成 WebP。"""
    im = im.convert('RGBA')
    box = im.getchannel('A').point(lambda v: 255 if v > 16 else 0).getbbox()
    if box:
        im = im.crop(box)
    s = size / max(im.size)
    if s < 1:
        im = im.resize((max(1, round(im.size[0] * s)), max(1, round(im.size[1] * s))), Image.LANCZOS)
    canvas = Image.new('RGBA', (im.size[0] + 12, im.size[1] + 12), (0, 0, 0, 0))
    canvas.paste(im, (6, 6))
    path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(path, 'WEBP', quality=90, method=6)
    return canvas.size


def _entries(root, kind, name, items):
    out = []
    for it in items:
        f = root / 'assets' / kind / name / f'{it[0]}.webp'
        if f.exists():
            w, h = Image.open(f).size
            out.append({'name': it[0], 'zh': it[1], 'file': f'{name}/{it[0]}.webp', 'w': w, 'h': h})
    return out


def write_index(root, spec):
    """按 spec（tools/library_spec.json 的结构）和磁盘上实际有的文件重写两个 index.json。"""
    for kind, key in (('icons', 'themes'), ('props', 'props')):
        old = load_index(root, kind)['themes']
        idx = {'themes': {k: v for k, v in old.items() if k not in spec[key]}}      # 用户自己加的组留着
        for name, t in spec[key].items():
            icons = _entries(root, kind, name, t['items'])
            if icons:
                idx['themes'][name] = {k: v for k, v in t.items() if k != 'items'} | {'icons': icons}
        (root / 'assets' / kind / 'index.json').write_text(json.dumps(idx, ensure_ascii=False, indent=1))


def load_index(root, kind='icons'):
    p = Path(root) / 'assets' / kind / 'index.json'
    return json.loads(p.read_text()) if p.exists() else {'themes': {}}


def _font(px):
    for f in ('/System/Library/Fonts/PingFang.ttc', '/System/Library/Fonts/STHeiti Light.ttc', 'C:/Windows/Fonts/msyh.ttc',
              '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc', '/usr/share/fonts/truetype/wqy/wqy-microhei.ttc'):
        try:
            return ImageFont.truetype(f, px)
        except Exception:
            pass
    return ImageFont.load_default()


def contact_sheet(root, kind='icons', cell=150):
    """一览图 assets/<kind>/_一览.jpg：每个主题一行，图标下面写名字。"""
    root = Path(root)
    idx = load_index(root, kind)['themes']
    if not idx:
        return
    cols = max(len(t['icons']) for t in idx.values())
    rowh = cell + 46
    out = Image.new('RGB', (cols * cell + 20, rowh * len(idx) + 10), (236, 230, 220))
    d = ImageDraw.Draw(out)
    f1, f2 = _font(17), _font(12)
    for r, (name, t) in enumerate(idx.items()):
        y = 6 + r * rowh
        d.text((10, y), f'{name}  {t.get("zh", "")}（{len(t["icons"])}）', fill=(50, 45, 40), font=f1)
        for c, ic in enumerate(t['icons']):
            im = Image.open(root / 'assets' / kind / ic['file']).convert('RGBA')
            im.thumbnail((cell - 22, cell - 22))
            x = 10 + c * cell
            out.paste(im, (x + (cell - im.size[0]) // 2, y + 24 + (cell - 22 - im.size[1]) // 2), im)
            d.text((x + 4, y + cell + 6), f'{ic["name"]} {ic["zh"]}', fill=(90, 80, 70), font=f2)
    out.save(root / 'assets' / kind / '_一览.jpg', quality=86)
