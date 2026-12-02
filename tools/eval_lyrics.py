#!/usr/bin/env python3
"""（维护者用）拿一份参考的 lyrics.json（比如原版 EdgeSpeak 流程的结果）来量通用版的人声卡点准不准。
    python3 tools/eval_lyrics.py <新 lyrics.json> <参考 lyrics.json>"""
import json, sys, difflib
import numpy as np
new, ref = (json.load(open(p)) for p in sys.argv[1:3])
key = lambda l: ''.join(u['c'] for u in l['units'])
a, b = [key(l) for l in new['lines']], [key(l) for l in ref['lines']]
d = []
miss = 0
for blk in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks():
    for q in range(blk.size):
        x, y = new['lines'][blk.a + q], ref['lines'][blk.b + q]
        if abs(x['t0'] - y['t0']) > 3:
            miss += 1
            continue
        d += [u['t'] - v['t'] for u, v in zip(x['units'], y['units'])]
d = np.array(d)
on = np.array([o[0] for o in new['onsets']]); ro = np.array([o[0] for o in ref['onsets']])
hit = np.mean([np.abs(ro - t).min() < 0.06 for t in on]) if len(on) and len(ro) else 0
print(f'{len(new["lines"])}/{len(ref["lines"])} 句，对比 {len(d)} 个字（{miss} 句位置差 3 s 以上）：差 <60ms {np.mean(np.abs(d) < 0.06):.0%}，<100ms {np.mean(np.abs(d) < 0.1):.0%}，<150ms {np.mean(np.abs(d) < 0.15):.0%}，中位 {np.median(np.abs(d)) * 1000:.0f} ms，偏置 {np.median(d) * 1000:+.0f} ms；'
      f'碰撞点 {len(on)} 个（参考 {len(ro)}），{hit:.0%} 离参考碰撞点不到 60 ms')
