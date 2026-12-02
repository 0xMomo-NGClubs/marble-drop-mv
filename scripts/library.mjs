// 预制图库：assets/icons（墙上的贴纸，按主题分组）和 assets/props（图片立牌道具）。
// plan.json 里怎么点名：
//   贴纸  sections[].stickers: ["rain", "night"]          —— 主题名（一个主题 16 个图标），也可以是 stickerSets 里自己起的组名
//         stickerSets: { "mine": ["rain/umbrella", "guitar", …] }   —— 自己挑图标拼一组：写「主题/图标」或只写图标名
//         工程目录里的 stickers/<组名>/*.png|webp          —— 自己的图（透明底），组名直接写进 sections[].stickers
//   立牌  sections[].prop: "pic:pets"（这一组 16 个轮着用） / "pic:pets/cat"（只用这一个） / "pic:cat"
import { existsSync, readFileSync, readdirSync } from 'node:fs';
import { join } from 'node:path';

const load = (root, kind) => {
  const p = join(root, 'assets', kind, 'index.json');
  return existsSync(p) ? JSON.parse(readFileSync(p, 'utf8')).themes : {};
};

// 名字写错时给几个最像的
export function closest(name, all, n = 5) {
  const score = (a, b) => { let k = 0; for (const ch of new Set(a)) if (b.includes(ch)) k++; return k / Math.max(a.length, b.length) + (b.includes(a) || a.includes(b) ? 1 : 0); };
  return [...all].sort((x, y) => score(name, y) - score(name, x)).slice(0, n);
}

function imageSize(buf) {
  if (buf.length > 24 && buf.readUInt32BE(0) === 0x89504e47) return [buf.readUInt32BE(16), buf.readUInt32BE(20)];
  if (buf.length > 30 && buf.toString('ascii', 0, 4) === 'RIFF' && buf.toString('ascii', 8, 12) === 'WEBP') {
    const tag = buf.toString('ascii', 12, 16);
    if (tag === 'VP8X') return [1 + buf.readUIntLE(24, 3), 1 + buf.readUIntLE(27, 3)];
    if (tag === 'VP8L') { const b = buf.readUInt32LE(21); return [1 + (b & 0x3fff), 1 + ((b >> 14) & 0x3fff)]; }
    if (tag === 'VP8 ') return [buf.readUInt16LE(26) & 0x3fff, buf.readUInt16LE(28) & 0x3fff];
  }
  return null;
}

export function iconNames(root) {
  const t = load(root, 'icons');
  return { themes: Object.keys(t), icons: Object.entries(t).flatMap(([k, v]) => v.icons.map(i => `${k}/${i.name}`)) };
}

// plan 里用到的贴纸组 → { 组名: [{ file, w, h }] }（file 是相对渲染服务器根目录的路径）。找不到的写进 warn
export function stickerManifest(root, proj, plan, warn = () => {}) {
  const themes = load(root, 'icons');
  const byRef = {}, byName = {};
  for (const [k, t] of Object.entries(themes)) for (const i of t.icons) {
    const e = { file: `lib/icons/${i.file}`, w: i.w, h: i.h };
    byRef[`${k}/${i.name}`] = e;
    (byName[i.name] = byName[i.name] || []).push(e);
  }
  const sets = plan.stickerSets || {};
  const out = {};
  const used = new Set(plan.sections.flatMap(s => [].concat(s.stickers || [])));
  for (const name of used) {
    if (Array.isArray(sets[name])) {
      out[name] = [];
      for (const ref of sets[name]) {
        const e = byRef[ref] || (byName[ref] || [])[0];
        if (e) out[name].push(e);
        else warn(`stickerSets.${name} 里的「${ref}」图库里没有，最像的：${closest(ref, Object.keys(byRef)).join('、')}`);
      }
    } else if (themes[name]) {
      out[name] = themes[name].icons.map(i => byRef[`${name}/${i.name}`]);
    } else if (existsSync(join(proj, 'stickers', name))) {
      out[name] = [];
      for (const f of readdirSync(join(proj, 'stickers', name)).sort()) {
        if (!/\.(png|webp)$/i.test(f)) continue;
        const sz = imageSize(readFileSync(join(proj, 'stickers', name, f)));
        if (sz) out[name].push({ file: `p/stickers/${encodeURIComponent(name)}/${encodeURIComponent(f)}`, w: sz[0], h: sz[1] });
      }
    } else warn(`贴纸组「${name}」不存在（这一段不贴）。可用的主题：${Object.keys(themes).join(' / ')}`);
  }
  return out;
}

// 把 plan 里的 "pic:…" 展开成具体的立牌，返回 { "pic:pets/cat": { file, fx } }；plan.sections[].prop 就地改写
export function expandPics(root, plan) {
  const sheets = load(root, 'props');
  const all = {};
  for (const [k, t] of Object.entries(sheets)) for (const i of t.icons) all[`pic:${k}/${i.name}`] = { file: `lib/props/${i.file}`, fx: t.fx || 'spark' };
  const pics = {};
  for (const s of plan.sections) {
    const list = [].concat(s.prop || 'bar').flatMap((p) => {
      if (!String(p).startsWith('pic:')) return [p];
      const ref = p.slice(4);
      const hit = sheets[ref] ? sheets[ref].icons.map(i => `pic:${ref}/${i.name}`)
        : all[p] ? [p]
        : Object.keys(all).filter(n => n.endsWith('/' + ref)).slice(0, 1);
      if (!hit.length) throw new Error(`plan.sections「${s.name}」的 prop「${p}」图库里没有。立牌分组：${Object.keys(sheets).map(k => 'pic:' + k).join(' / ')}；最像的：${closest(p, Object.keys(all)).join('、')}`);
      for (const n of hit) pics[n] = all[n];
      return hit;
    });
    s.prop = list.length === 1 ? list[0] : list;
  }
  return pics;
}
