#!/usr/bin/env python3
"""（维护者用）按 tools/library_spec.json 批量出图，生成预制图库 assets/icons 和立牌道具 assets/props。

    python3 tools/build_library.py                    # 生成所有还没有的拼图（并行）+ 切图 + 写 index.json
    python3 tools/build_library.py --only rain,sea    # 只做某几组（道具组写 prop:pets）
    python3 tools/build_library.py --force --only rain
    python3 tools/build_library.py --split-only --sheets <拼图目录>   # 只重新切图（拼图原图不随技能分发）

出图脚本用环境变量 GEN_IMAGE 指定（要支持 --prompt --ratio --out --transparent）。普通用户不需要跑这个脚本：
图库已经随技能带好了；想加自己的图标用 scripts/add_icons.py。
"""
import argparse, json, os, shutil, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))
from sheet_split import split
from iconlib import save_icon, write_index, contact_sheet

GEN = os.environ.get('GEN_IMAGE', '')
SHEETS = ROOT / 'tools' / '_sheets'


def prompt_for(items, style, green=False):
    lines = '；'.join(f'{i + 1}. {it[2]}' for i, it in enumerate(items))
    bg = '纯绿色背景（#00FF00），背景无渐变无阴影，贴纸本身不要出现绿色' if green else '透明背景'
    return (f'一张贴纸合集图：16 个互不相同的贴纸，整齐排成 4 行 4 列的网格，每个贴纸大小相近、各占一格、位于格子正中，'
            f'彼此间距均匀、互不接触、互不重叠，四周留边。画风：{style}。'
            f'不要任何文字、字母、数字和水印。{bg}。'
            f'按从左到右、从上到下的顺序，贴纸内容依次是：{lines}。')


def generate(key, items, style, model):
    out, log = SHEETS / f'{key}.png', SHEETS / f'{key}.log'
    for green in (False, True):
        cmd = [sys.executable, str(Path(GEN).expanduser()), '--prompt', prompt_for(items, style, green), '--ratio', '1:1',
               '--model', model, '--out', str(out), '--timeout', '900']
        if not green:
            cmd.append('--transparent')
        r = subprocess.run(cmd, capture_output=True, text=True)
        log.write_text((log.read_text() if log.exists() else '') + r.stdout + r.stderr)
        info = {}
        try:
            info = json.loads(r.stdout.strip().splitlines()[-1])
        except Exception:
            pass
        if r.returncode == 0 and out.exists() and (green or info.get('transparent', True)):
            print(f'[{key}] 出图完成（{"绿幕" if green else "透明"}，{info.get("model", "?")}）', flush=True)
            return True
        print(f'[{key}] {"绿幕" if green else "透明"}出图失败', flush=True)
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--only', default='')
    ap.add_argument('--force', action='store_true')
    ap.add_argument('--split-only', action='store_true')
    ap.add_argument('--model', default='gpt-image-2.6')
    ap.add_argument('--sheets', default='', help='拼图目录（默认 tools/_sheets）')
    a = ap.parse_args()
    global SHEETS
    if a.sheets:
        SHEETS = Path(a.sheets).resolve()
    SHEETS.mkdir(parents=True, exist_ok=True)
    spec = json.loads((ROOT / 'tools' / 'library_spec.json').read_text())
    groups = [(n, 'icons', n, t, spec['style']) for n, t in spec['themes'].items()] + \
             [(f'prop:{n}', 'props', n, t, spec['propStyle']) for n, t in spec['props'].items()]
    only = [x for x in a.only.split(',') if x]
    groups = [g for g in groups if not only or g[0] in only]
    key = lambda g: f'{g[1]}_{g[2]}'
    todo = [g for g in groups if a.force or not (SHEETS / f'{key(g)}.png').exists()]
    if todo and not a.split_only:
        if not GEN:
            sys.exit('要出图得用环境变量 GEN_IMAGE 指定出图脚本；只重新切图用 --split-only --sheets <拼图目录>')
        print(f'生成 {len(todo)} 张拼图：{", ".join(g[0] for g in todo)}', flush=True)
        with ThreadPoolExecutor(max_workers=8) as ex:
            list(ex.map(lambda g: generate(key(g), g[3]['items'], g[4], a.model), todo))
    bad = []
    for name, kind, n, t, _ in groups:
        sheet = SHEETS / f'{key((name, kind, n))}.png'
        if not sheet.exists():
            bad.append(f'{name}（没出图）')
            continue
        with tempfile.TemporaryDirectory() as td:
            files = split(sheet, Path(td) / 'x', 16, size=640)
            cells = {tuple(f['cell']): Path(td) / f['file'] for f in files}
            if len(files) != 16 or len(cells) != 16:
                bad.append(f'{name}（切出 {len(files)} 个，占 {len(cells)} 格）')
                continue
            out = ROOT / 'assets' / kind / n
            if out.exists():
                shutil.rmtree(out)
            out.mkdir(parents=True)
            for i, it in enumerate(t['items']):
                save_icon(Image.open(cells[(i // 4, i % 4)]), out / f'{it[0]}.webp')
        print(f'[{name}] 16 个 → assets/{kind}/{n}/')
    write_index(ROOT, spec)
    contact_sheet(ROOT, 'icons'); contact_sheet(ROOT, 'props')
    if bad:
        print('这些组要重出（--force --only …）：' + '、'.join(bad))


if __name__ == '__main__':
    main()
