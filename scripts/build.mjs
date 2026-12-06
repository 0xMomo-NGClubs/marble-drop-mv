// plan.json + work/beats.json (+ work/lyrics.json) + 图库 assets/ → work/level.json
//   node build.mjs <工程目录> [--quiet]
import { readFileSync, writeFileSync, existsSync } from 'node:fs';
import { join, resolve, dirname } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const { buildLevel, serialize, PROPS, FX_NAMES } = await import(pathToFileURL(join(ROOT, 'engine/js/level.js')).href);
import { stickerManifest, expandPics, closest } from './library.mjs';

export function build(proj, quiet = false) {
  const plan = JSON.parse(readFileSync(join(proj, 'plan.json'), 'utf8'));
  const beats = JSON.parse(readFileSync(join(proj, 'work/beats.json'), 'utf8'));
  if (!Array.isArray(plan.sections) || !plan.sections.length) throw new Error('plan.json 里没有 sections');
  const pics = expandPics(ROOT, plan);
  for (const s of plan.sections) {
    for (const p of [].concat(s.prop || 'bar')) if (!PROPS[p] && !pics[p]) throw new Error(`plan.sections「${s.name}」的 prop「${p}」不存在。最像的：${closest(p, Object.keys(PROPS)).join(' / ')}；全部：${Object.keys(PROPS).join(' / ')}；图片立牌写 pic:分组名`);
    for (const f of [].concat(s.fx || []).flatMap(x => String(x).split('+'))) if (!FX_NAMES.includes(f.trim())) console.warn(`提醒：段落「${s.name}」的 fx「${f}」不认识（不显示），可用：${FX_NAMES.join(' / ')}`);
  }
  const manifest = stickerManifest(ROOT, proj, plan, (m) => console.warn('提醒：' + m));
  const lj = join(proj, 'work/lyrics.json');
  const lyrics = existsSync(lj) ? JSON.parse(readFileSync(lj, 'utf8')) : null;
  const dj = join(proj, 'work/director.json');
  const director = existsSync(dj) ? JSON.parse(readFileSync(dj, 'utf8')) : null;
  const ovj = join(proj, 'work/hit_overrides.json');
  if (existsSync(ovj)) plan.hitOverrides = JSON.parse(readFileSync(ovj, 'utf8'));
  const lv = buildLevel(plan, beats, manifest, lyrics && lyrics.lines ? lyrics : null, pics, director);
  lv.meta.hasCustomFx = existsSync(join(proj, 'custom_fx.js'));
  writeFileSync(join(proj, 'work/level.json'), serialize(lv));
  if (!quiet) {
    const gaps = lv.hits.slice(1).map((h, i) => h.t - lv.hits[i].t).sort((a, b) => a - b);
    const nv = lv.hits.filter(h => h.vocal).length;
    console.log(lyrics && lyrics.lines ? `歌词 ${lyrics.lines.length} 句（${lv.meta.lyricMode === 'wall' ? '写在墙上' : lv.meta.lyricMode === 'hud' ? '画面下方逐字点亮' : '不显示'}）；踩人声起音 ${nv} 次，踩拍点 ${lv.hits.length - nv} 次` : '没有 work/lyrics.json：全部踩拍点、不显示歌词（先跑 lyrics.py）');
    console.log(`碰撞 ${lv.hits.length} 次，轨道 ${lv.rails.length} 条，贴纸 ${lv.stickers.length} 张，文字 ${lv.decals.length} 条；` +
      `时间 ${lv.T0.toFixed(2)} → ${lv.T1.toFixed(2)} s（片长 ${(lv.T1 - lv.T0).toFixed(2)} s），总落差 ${(-(lv.loop ? lv.loop.dy : lv.cup.y)).toFixed(0)}`);
    if (lv.loop) console.log(`循环结尾：${lv.loop.tLeave.toFixed(2)} s 离开最后一个道具，下落 ${(lv.loop.tLand - lv.loop.tLeave).toFixed(2)} s 回到开头的轨道口，${lv.loop.tRest.toFixed(2)} s 停稳，之后静止 ${(lv.T1 - lv.loop.tRest).toFixed(2)} s 接第一帧`);
    console.log(`碰撞间隔 最短 ${gaps[0].toFixed(3)} 中位 ${gaps[gaps.length >> 1].toFixed(3)} 最长 ${gaps[gaps.length - 1].toFixed(3)} s`);
    console.log(`穿模 / 走位违规 ${lv.violations}（软 ${lv.soft} + 路线穿过道具 ${lv.pen}）${lv.violations ? '  ← 换个 plan.seed 再试' : ''}`);
    for (const s of lv.secs) {
      console.log(`  ${String(s.k).padStart(2)} ${s.t0.toFixed(1).padStart(6)}s ${String(s.n).padStart(3)} 次 ${s.rail ? '轨道 ' : '     '}${[].concat(s.prop).join('+').padEnd(16)} ${s.name}`);
    }
    // 墙上的歌词：唱这一句的时候它在不在画面里
    const ly = lv.decals.filter(d => d.kind === 'lyric' && d.tEnd !== undefined);
    if (ly.length) {
      const fr = ly.map((d) => {
        let on = 0, n = 0;
        for (let t = d.t; t <= d.tEnd; t += 0.1) { const c = lv.camAt(t); n++; if (Math.abs(d.y - (c[1] - 0.9)) < 5.3 && Math.abs(d.x - c[0]) < 3.4 - d.hw * 0.7) on++; }
        return n ? on / n : 1;
      });
      const low = ly.filter((d, i) => fr[i] < 0.5).map(d => d.text);
      console.log(`墙上歌词 ${ly.length} 行：唱到时平均 ${(fr.reduce((a, b) => a + b, 0) / fr.length * 100).toFixed(0)}% 的时间在画面里` + (low.length ? `；不到一半的：${low.join(' / ')}` : ''));
    }
    // 没有人声的间隔里写在墙上的“记得点赞 / 记得关注”
    if (plan.cta !== false) {
      const want = (lv.items || []).filter(it => it.kind === 'cta').length, ct = lv.decals.filter(d => d.kind === 'cta');
      console.log(`点赞关注提示 ${ct.length} 处（无人声的间隔里排了 ${want} 处，挑不到宽敞横带的不写）` + (ct.length ? '：' + ct.map(d => `${d.t.toFixed(1)}s ${d.text}`).join('、') : want ? '' : '——这首歌没有 ≥ 5 秒的无人声间隔（plan.cta.minGap 可调）'));
    }
    let off = 0, mx = 0;
    for (let t = lv.T0; t < lv.T1; t += 0.05) { const d = Math.abs(lv.posAt(t)[0] - lv.camAt(t)[0]); mx = Math.max(mx, d); if (d > 3.0) off++; }
    console.log(`球离画面中线最远 ${mx.toFixed(1)}（9:16 的可视半宽约 3.3）` + (off ? `，有 ${(off * 0.05).toFixed(1)} s 贴着边 / 出画 ← 把 plan.camera.lazy 调小（默认 2.4）` : ''));
    const badText = lv.decals.filter(d => !d.ok).map(d => d.text);
    if (badText.length) console.log('这些文字没找到宽敞的位置（可能被道具挡住一部分）：' + badText.join('、'));
  }
  return lv;
}

if ((process.argv[1] || '').endsWith('build.mjs')) {
  const proj = resolve(process.argv[2] || '.');
  build(proj, process.argv.includes('--quiet'));
}
