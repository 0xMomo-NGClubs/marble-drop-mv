#!/usr/bin/env python3
"""环境体检：做视频要用的东西齐不齐，缺什么、怎么装。

    python3 doctor.py [--quick]        # --quick 不测联网

必须有的：Python 3.9+（numpy、Pillow）、ffmpeg（带 libx264）、Node 18+、一个 Chrome / Edge 浏览器（能开 WebGL2）。
可选的：人声分离模型 Demucs（约 500 MB，人声卡点更准）；联网（搜歌词用，没网就用 --lrc 给歌词或当纯音乐做）。
"""
import argparse, json, os, platform, shutil, subprocess, sys, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OS = {'Darwin': 'mac', 'Windows': 'win'}.get(platform.system(), 'linux')
INSTALL = {
    'ffmpeg': {'mac': 'brew install ffmpeg', 'win': 'winget install Gyan.FFmpeg（装完重开终端）', 'linux': 'sudo apt install ffmpeg'},
    'node': {'mac': 'brew install node', 'win': 'winget install OpenJS.NodeJS.LTS（装完重开终端）', 'linux': 'sudo apt install nodejs npm（版本不到 18 就用 nvm 装）'},
    'browser': {'mac': '装 Google Chrome：https://www.google.com/chrome/', 'win': 'Windows 自带 Edge，一般不用装；或装 Google Chrome', 'linux': '装 Google Chrome，或在 scripts/ 里跑 npx playwright-core install chromium'},
}


def run(cmd, **kw):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=kw.pop('timeout', 60), **kw)
    except Exception as e:
        return subprocess.CompletedProcess(cmd, 1, '', str(e))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--quick', action='store_true')
    a = ap.parse_args()
    bad, rows = [], []

    def row(name, ok, info, fix=''):
        rows.append((name, '✓' if ok else ('✗' if fix else '–'), info))
        if not ok and fix:
            bad.append(f'{name}：{fix}')

    row('Python', sys.version_info >= (3, 9), platform.python_version(), '需要 Python 3.9 以上')
    for mod, pip in (('numpy', 'numpy'), ('PIL', 'Pillow')):
        try:
            m = __import__(mod)
            row(pip, True, getattr(m, '__version__', ''))
        except ImportError:
            row(pip, False, '没装', f'{Path(sys.executable).name} -m pip install {pip}')
    ff = shutil.which('ffmpeg')
    enc = run(['ffmpeg', '-hide_banner', '-encoders']).stdout if ff else ''
    row('ffmpeg', bool(ff), (run(['ffmpeg', '-version']).stdout.split('\n')[0][:40] if ff else '没找到'), INSTALL['ffmpeg'][OS])
    if ff:
        row('ffmpeg libx264', 'libx264' in enc, '有' if 'libx264' in enc else '没有', '这个 ffmpeg 不带 libx264，换一个完整版：' + INSTALL['ffmpeg'][OS])
    nd = shutil.which('node')
    ver = run(['node', '--version']).stdout.strip() if nd else ''
    major = int(ver.lstrip('v').split('.')[0]) if ver else 0
    row('Node', major >= 18, ver or '没找到', INSTALL['node'][OS])
    pw = (HERE / 'node_modules' / 'playwright-core').exists()
    row('playwright-core', pw, '有' if pw else '没有', f'cd "{HERE}" && npm install')
    if major >= 18 and pw:
        r = run(['node', str(HERE / 'render.mjs'), 'check'], timeout=120)
        try:
            info = json.loads(r.stdout.strip().splitlines()[-1])
            row('浏览器', info.get('webgl2'), f'{info["browser"]}，{info["gpu"][:60]}', 'WebGL2 起不来：换一台有显卡的机器，或设环境变量 BALL_GL=swiftshader 用 CPU 画（很慢）')
            f = info.get('fonts', [])
            row('手写字体', bool(f), (f[0] + ('（随技能带的站酷快乐体）' if f and f[0] == 'BallHand' else '')) if f else '没有')
        except Exception:
            row('浏览器', False, (r.stderr or r.stdout).strip().split('\n')[0][:80], INSTALL['browser'][OS])
    for kind, name in (('icons', '贴纸图库'), ('props', '图片立牌')):
        p = ROOT / 'assets' / kind / 'index.json'
        t = json.loads(p.read_text())['themes'] if p.exists() else {}
        row(name, bool(t), f'{len(t)} 组 {sum(len(v["icons"]) for v in t.values())} 个', '' if t else '')
    venv = Path(os.environ.get('BALL_VENV', '~/.local/share/ball-drop-video/venv')).expanduser()
    row('人声分离（可选）', venv.exists(), '已安装' if venv.exists() else '没装——能做，人声卡点差一些；要装：lyrics.py <工程目录> --separate（约 500 MB）')
    if not a.quick:
        for name, url in (('酷狗', 'https://complexsearch.kugou.com/'), ('网易云', 'https://interface.music.163.com/'), ('lrclib', 'https://lrclib.net/api/search?q=test')):
            try:
                urllib.request.urlopen(urllib.request.Request(url, headers={'user-agent': 'Mozilla/5.0'}), timeout=8)
                ok = True
            except urllib.error.HTTPError:
                ok = True       # 有回应就算通
            except Exception:
                ok = False
            row(f'联网·{name}（可选）', ok, '通' if ok else '不通——搜不到这家的歌词')
    w = max(len(r[0]) for r in rows)
    for name, mark, info in rows:
        print(f'{mark} {name}{" " * (w - len(name) + 2)}{info}')
    if bad:
        print('\n要先解决：\n' + '\n'.join('  · ' + b for b in bad))
        sys.exit(1)
    print('\n环境没问题，可以开工。')


if __name__ == '__main__':
    main()
