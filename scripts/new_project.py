#!/usr/bin/env python3
"""新建工程：拷贝音乐 → 分析节拍 → 写一份能直接渲染的 plan.json 草稿。（一般不用单独跑，make.py 会调它）

    python3 new_project.py <音乐文件> --title 歌名 --artist 歌手 [--dir 工程目录] [--bars 8] [--bpm 92]

歌名和歌手要先问用户（搜歌词、片头都要用）。默认在【当前文件夹】里建 `小球坠落_<歌名>/`。
草稿按每 --bars 小节一段、道具轮着换；接下来 lyrics.py 拿歌词和人声时间线，auto_plan.py 按歌词把分段和搭配重写一遍。
"""
import argparse, json, shutil, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROPS = ['bar', 'drum', 'flower', 'cloud', 'book', 'heart', 'star', 'bell', 'umbrella', 'sun', 'mushroom', 'tile']
WALLS = ['#ece3d6', '#f1e8cf', '#dfe9f2', '#dde8dd', '#f0dfdc', '#e6e0ee']
FX = ['note', 'petal', 'spark', 'heart', 'star', 'bubble']


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('audio')
    ap.add_argument('--title', default='', help='歌名')
    ap.add_argument('--artist', default='', help='歌手')
    ap.add_argument('--dir', default='')
    ap.add_argument('--bars', type=int, default=8)
    ap.add_argument('--bpm', type=float, default=0, help='节拍估成一半 / 两倍时手动指定')
    a = ap.parse_args()
    src = Path(a.audio).expanduser().resolve()
    if not src.exists():
        sys.exit(f'找不到音乐文件 {src}')
    title = a.title or src.stem
    proj = Path(a.dir).expanduser().resolve() if a.dir else Path.cwd() / f'小球坠落_{title}'
    (proj / 'work').mkdir(parents=True, exist_ok=True)
    dst = proj / src.name
    if src != dst:
        shutil.copy2(src, dst)
    cmd = [sys.executable, str(HERE / 'analyze.py'), str(dst), '-o', str(proj / 'work/beats.json')]
    if a.bpm:
        cmd += ['--bpm', str(a.bpm)]
    subprocess.run(cmd, check=True)
    beats = json.loads((proj / 'work/beats.json').read_text())
    b = beats['beats']
    first = next((i for i, t in enumerate(b) if t >= beats.get('first', 0) - 0.03), 0)
    secs = []
    for n, i in enumerate(range(first, len(b), 4 * a.bars)):
        if b[i] > beats.get('last', beats['duration']) - 4:
            break
        secs.append({
            't': 0 if n == 0 else round(b[i] - 0.03, 2), 'name': f'第 {n + 1} 段（第 {n * a.bars} 小节起）',
            'prop': PROPS[n % len(PROPS)], 'wall': WALLS[n % len(WALLS)], 'fx': FX[n % len(FX)], 'fxAmt': 0.6,
            'stickers': ['music'], 'rail': n > 0 and n % 2 == 0,
        })
    plan_path = proj / 'plan.json'
    if plan_path.exists():
        print(f'{plan_path} 已存在，不覆盖（草稿写到 plan.draft.json）')
        plan_path = proj / 'plan.draft.json'
    plan = {
        'title': title, 'artist': a.artist, 'audio': dst.name, 'seed': 1, 'lead': 2.2, 'auto': True,
        'ball': {'color': '#2f7df6'},
        'sections': secs,
        'stickerSets': {},
    }
    plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=1))
    print(f'\n工程目录 {proj}\n草稿 {plan_path.name}：{len(secs)} 段，每段 {a.bars} 小节')
    if not a.artist:
        print('提醒：还没有歌手名（--artist）；搜歌词和片头都要用，先问用户')
    print(f'下一步：python3 {HERE / "lyrics.py"} "{proj}"，然后 python3 {HERE / "auto_plan.py"} "{proj}"')


if __name__ == '__main__':
    main()
