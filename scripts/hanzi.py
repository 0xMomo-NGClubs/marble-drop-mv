"""繁体 → 简体：照内置的对照表（t2s.txt，3000 多个字，从 ICU 的 Hant-Hans 导出来的）一个字一个字换，不用装任何库，哪个系统都一样。"""
from pathlib import Path

_T = None


def to_simplified(text):
    global _T
    if _T is None:
        try:
            a, b = (Path(__file__).with_name('t2s.txt')).read_text(encoding='utf-8').split('\n')[:2]
            _T = str.maketrans(a, b)
        except Exception:
            _T = {}
    out = text.translate(_T)
    for a, b in _FIX:
        if a in out:
            out = out.replace(a, b)
    return out


# 单个字换不对的常见词（歌词里见过的）
_FIX = [('鞦韆', '秋千'), ('甚么', '什么'), ('干坤', '乾坤'), ('彷佛', '仿佛'), ('祇', '只'), ('衹', '只'), ('喒', '咱'), ('着名', '著名'), ('显着', '显著')]
