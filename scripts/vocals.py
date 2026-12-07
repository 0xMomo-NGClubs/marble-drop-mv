#!/usr/bin/env python3
"""人声分离（可选，Demucs htdemucs）：<音乐> → 只有人声的 work/vocals.wav（单声道 44.1 kHz）。

    python3 vocals.py <工程目录>          # 一般不用直接跑：python3 lyrics.py <工程目录> --separate 会调它

第一次运行会建一个单独的 Python 环境（默认 ~/.local/share/ball-drop-video/venv，可用环境变量 BALL_VENV 改），
装 torch + demucs（约 500 MB）并下载模型（约 80 MB）；之后直接用。不装也能做视频——lyrics.py 默认从整首歌里粗提人声。
装了之后人声卡点更准（实测和参考结果差不到 60 ms 的字：粗提 70–82%，分离后 87–94%），还认得出“前面多一截 / 变速”之外更多的情况。
有 N 卡用 CUDA，苹果芯片用 MPS，其余用 CPU（4 分半的歌一两分钟到几分钟）。
"""
import json, os, shutil, subprocess, sys, wave
from pathlib import Path

VENV = Path(os.environ.get('BALL_VENV', '~/.local/share/ball-drop-video/venv')).expanduser()
PINS = ['torch==2.6.0', 'torchaudio==2.6.0', 'numpy==2.2.6', 'demucs==4.0.1']


def ensure_venv(extra_pkgs=None):
    py = VENV / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    if not py.exists():
        print(f'第一次使用：创建 {VENV} 并安装 {" ".join(PINS)}（约 500 MB，要几分钟）…', flush=True)
        VENV.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run([sys.executable, '-m', 'venv', str(VENV)], check=True)
        # Windows / Linux 上 pip 默认给的 torch 带着一整套 CUDA 库（2 GB 以上）：没有 N 卡就装纯 CPU 版
        cpu = sys.platform != 'darwin' and not shutil.which('nvidia-smi')
        extra = ['--extra-index-url', 'https://download.pytorch.org/whl/cpu'] if cpu else []
        r = subprocess.run([str(py), '-m', 'pip', 'install', '-q', *extra, *PINS])
        if r.returncode:
            shutil.rmtree(VENV, ignore_errors=True)
            sys.exit('安装失败（看上面 pip 的报错：多半是网络，或者这个 Python 版本没有对应的 torch——换 Python 3.10–3.12 再试）')
    if extra_pkgs:
        missing = []
        for pkg in extra_pkgs:
            mod = pkg.split('>=')[0].split('==')[0].replace('-', '_')
            chk = subprocess.run([str(py), '-c', f'import {mod}'], capture_output=True)
            if chk.returncode != 0:
                missing.append(pkg)
        if missing:
            print(f'在 {VENV} 中安装可选包：{" ".join(missing)}…', flush=True)
            subprocess.run([str(py), '-m', 'pip', 'install', '-q', *missing], check=True)
    return py


def main():
    proj = Path(sys.argv[1]).resolve()
    try:
        import torch  # noqa: F401
        from demucs.pretrained import get_model  # noqa: F401
    except ImportError:
        if Path(sys.prefix).resolve() != VENV.resolve():
            py = ensure_venv()
            sys.exit(subprocess.run([str(py), __file__, str(proj)]).returncode)
        raise

    import numpy as np, torch
    from demucs.pretrained import get_model
    from demucs.apply import apply_model

    plan = json.loads((proj / 'plan.json').read_text())
    audio = proj / plan['audio']
    out = proj / 'work' / 'vocals.wav'
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(audio), '-ac', '2', '-ar', '44100', '-f', 'f32le', '-'], capture_output=True, check=True).stdout
    x = np.frombuffer(raw, dtype=np.float32).reshape(-1, 2).T.copy()
    wav = torch.from_numpy(x)
    ref = wav.mean(0)
    wav = (wav - ref.mean()) / (ref.std() + 1e-8)
    model = get_model('htdemucs')
    model.eval()
    device = 'cpu' if os.environ.get('BALL_CPU') else 'cuda' if torch.cuda.is_available() else 'mps' if torch.backends.mps.is_available() else 'cpu'
    print(f'人声分离（htdemucs，{device}）…', flush=True)
    try:
        with torch.no_grad():
            src = apply_model(model, wav[None], device=device, shifts=0, split=True, overlap=0.25, progress=False)[0]
    except Exception as e:      # MPS / CUDA 偶尔有不支持的算子或显存不够，退回 CPU
        print(f'  {device} 失败（{type(e).__name__}），改用 CPU…', flush=True)
        with torch.no_grad():
            src = apply_model(model, wav[None], device='cpu', shifts=0, split=True, overlap=0.25, progress=False)[0]
    v = src[model.sources.index('vocals')].cpu().numpy() * float(ref.std()) + float(ref.mean())
    mono = v.mean(0)
    pcm = (np.clip(mono, -1, 1) * 32767).astype('<i2')
    with wave.open(str(out), 'wb') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(44100); w.writeframes(pcm.tobytes())
    print(f'→ {out}（{len(mono) / 44100:.1f} s）')


if __name__ == '__main__':
    main()
