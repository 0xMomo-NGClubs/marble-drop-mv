// 逐帧渲染：本机的 Chrome / Edge（playwright-core 驱动）打开 engine/index.html，一帧一帧抓图灌进 ffmpeg。
//   node render.mjs shots <工程> 0,30,60 [--w 540 --h 960] [--cols 6]     抽帧拼图 → work/shots/sheet.jpg
//   node render.mjs video <工程> [--jobs 4] [--fps 60] [--w 1080 --h 1920] [--from 0 --to 20] [--out 成片.mp4]
//   node render.mjs cover <工程> [--out 封面.png]                           封面 = 成片的第一帧（1080×1920）
//   node render.mjs loop <工程>                                            循环自检：第一帧和“最后一帧的下一帧”比像素 → work/shots/loop.jpg
//   node render.mjs serve <工程>                                           浏览器里实时预览（跟着音乐播）
import http from 'node:http';
import { createReadStream, existsSync, mkdirSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { spawn, spawnSync } from 'node:child_process';
import { dirname, extname, join, resolve, basename } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { build } from './build.mjs';

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const ENGINE = join(ROOT, 'engine');
const [mode = 'video', projArg = '.', ...rest] = process.argv.slice(2);
const PROJ = resolve(projArg);
const opt = { w: 1080, h: 1920, fps: 60, jobs: 4, crf: 16, quality: 0.95, cols: 6 };
const positional = [];
for (let i = 0; i < rest.length; i++) {
  if (rest[i].startsWith('--')) { opt[rest[i].slice(2)] = rest[i + 1] === undefined || rest[i + 1].startsWith('--') ? true : rest[++i]; } else positional.push(rest[i]);
}
for (const k of ['w', 'h', 'fps', 'jobs', 'crf', 'quality', 'cols']) opt[k] = +opt[k];
const NOPROJ = mode === 'gallery' || mode === 'check';      // 这两个模式不需要工程目录
const plan = NOPROJ ? {} : JSON.parse(readFileSync(join(PROJ, 'plan.json'), 'utf8'));

if (!opt.nobuild && !NOPROJ) build(PROJ, mode === 'cover');

// 浏览器：依次试 环境变量 BALL_BROWSER 指定的程序 → 本机的 Chrome → Edge → playwright 自己下载的 Chromium。
// 显卡后端按系统选（mac 用 Metal、Windows 用 D3D11、Linux 用 OpenGL）；没有显卡的机器加环境变量 BALL_GL=swiftshader 用 CPU 画（慢很多）
async function launch() {
  let chromium;
  try { ({ chromium } = await import('playwright-core')); } catch { throw new Error('缺 playwright-core：在 scripts/ 目录里跑一次 npm install'); }
  const gl = process.env.BALL_GL || { darwin: 'metal', win32: 'd3d11' }[process.platform] || 'gl';
  const args = [`--use-angle=${gl}`, ...(gl === 'swiftshader' ? ['--enable-unsafe-swiftshader'] : ['--enable-gpu', '--ignore-gpu-blocklist']),
    '--enable-webgl', '--hide-scrollbars', '--disable-background-timer-throttling', '--disable-renderer-backgrounding'];
  const tries = [...(process.env.BALL_BROWSER ? [{ executablePath: process.env.BALL_BROWSER }] : []), { channel: 'chrome' }, { channel: 'msedge' }, {}];
  const errs = [];
  for (const t of tries) {
    try { return await chromium.launch({ ...t, args }); } catch (e) { errs.push(`${t.executablePath || t.channel || 'playwright 的 Chromium'}：${String(e.message).split('\n')[0]}`); }
  }
  throw new Error('找不到能用的浏览器。装一个 Google Chrome 或 Microsoft Edge；或在 scripts/ 目录里跑 npx playwright-core install chromium；'
    + '或用环境变量 BALL_BROWSER 指到浏览器的可执行文件。\n' + errs.join('\n'));
}

const MIME = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json', '.png': 'image/png', '.jpg': 'image/jpeg', '.webp': 'image/webp', '.ttf': 'font/ttf', '.otf': 'font/otf', '.woff2': 'font/woff2', '.mp3': 'audio/mpeg', '.wav': 'audio/wav', '.m4a': 'audio/mp4' };
const server = http.createServer((req, res) => {
  let path = decodeURIComponent(new URL(req.url, 'http://x').pathname);
  // serve 模式本地工作台 API：保存波形微调并重建关卡 / 按需生成听觉验拍音轨
  if (mode === 'serve' && req.method === 'POST' && path === '/api/save-overrides') {
    let body = '';
    req.on('data', chunk => { body += chunk; });
    req.on('end', () => {
      try {
        const data = JSON.parse(body || '{}');
        if (typeof data.offset === 'number' && Number.isFinite(data.offset)) {
          const pp = join(PROJ, 'plan.json');
          const curPlan = JSON.parse(readFileSync(pp, 'utf8'));
          curPlan.offset = Math.round(data.offset * 1000) / 1000;
          writeFileSync(pp, JSON.stringify(curPlan, null, 1));
        }
        if (Array.isArray(data.edits)) {
          writeFileSync(join(PROJ, 'work/hit_overrides.json'), JSON.stringify({ edits: data.edits }, null, 2));
        }
        const lv = build(PROJ, true);
        res.writeHead(200, { 'content-type': 'application/json' });
        res.end(JSON.stringify({ ok: true, hits: lv.hits.length }));
      } catch (e) {
        res.writeHead(500, { 'content-type': 'application/json' });
        res.end(JSON.stringify({ ok: false, error: String(e.message || e) }));
      }
    });
    return;
  }
  if (mode === 'serve' && req.method === 'POST' && path === '/api/gen-click') {
    try {
      const py = process.env.BALL_PYTHON || (process.platform === 'win32' ? 'python' : 'python3');
      const r = spawnSync(py, [join(ROOT, 'scripts/click_track.py'), PROJ], { encoding: 'utf8' });
      if (r.status !== 0) throw new Error((r.stderr || r.stdout || 'click_track.py failed').trim());
      res.writeHead(200, { 'content-type': 'application/json' });
      res.end(JSON.stringify({ ok: true, url: 'p/work/click_check.wav' }));
    } catch (e) {
      res.writeHead(500, { 'content-type': 'application/json' });
      res.end(JSON.stringify({ ok: false, error: String(e.message || e) }));
    }
    return;
  }
  const root = path.startsWith('/p/') ? PROJ : path.startsWith('/lib/') ? join(ROOT, 'assets') : ENGINE;
  if (path.startsWith('/p/')) path = path.slice(2);
  else if (path.startsWith('/lib/')) path = path.slice(4);
  const p = join(root, path.replace(/\/$/, '/index.html'));
  if (!p.startsWith(root) || !existsSync(p) || statSync(p).isDirectory()) { res.writeHead(404); res.end(); return; }
  const size = statSync(p).size, range = /bytes=(\d+)-(\d*)/.exec(req.headers.range || '');
  const head = { 'content-type': MIME[extname(p).toLowerCase()] || 'application/octet-stream', 'cache-control': 'no-store', 'accept-ranges': 'bytes' };
  if (range) {
    const a = +range[1], b = range[2] ? +range[2] : size - 1;
    res.writeHead(206, { ...head, 'content-range': `bytes ${a}-${b}/${size}`, 'content-length': b - a + 1 });
    createReadStream(p, { start: a, end: b }).pipe(res);
  } else {
    res.writeHead(200, { ...head, 'content-length': size });
    createReadStream(p).pipe(res);
  }
});
await new Promise(r => server.listen(mode === 'serve' ? +(opt.port || 8765) : 0, '127.0.0.1', r));
const port = server.address().port;

if (mode === 'serve') {
  console.log(`预览：http://127.0.0.1:${port}/  （Ctrl+C 结束；改了 plan.json 重新跑本命令）`);
} else {
  const browser = await launch();
  const open = async (params, w = opt.w, h = opt.h) => {
    const page = await browser.newPage({ viewport: { width: w, height: h }, deviceScaleFactor: 1 });
    page.on('console', m => { if (m.type() === 'error' || m.type() === 'warning') console.log('[page]', m.text()); });
    page.on('pageerror', e => console.log('[pageerror]', e.message));
    await page.goto(`http://127.0.0.1:${port}/index.html?${new URLSearchParams({ w, h, ...params })}`);
    await page.waitForFunction(() => window.__mb, null, { timeout: 120000 });
    return page;
  };
  const grab = async (page, t) => Buffer.from((await page.evaluate(([tt, qq]) => __mb.frame(tt, qq), [t, opt.quality])).split(',')[1], 'base64');

  if (mode === 'check') {
    // 环境体检：浏览器起得来吗、WebGL 用的是哪块显卡、墙上的字会用哪个字体
    const page = await browser.newPage();
    await page.goto(`http://127.0.0.1:${port}/gallery.html?items=[]`);
    const info = await page.evaluate(async () => {
      const gl = document.createElement('canvas').getContext('webgl2'), ext = gl && gl.getExtension('WEBGL_debug_renderer_info');
      await document.fonts.load('40px "BallHand"', '字').catch(() => {});
      const has = (f) => { const c = document.createElement('canvas').getContext('2d'); c.font = `40px ${f}, monospace`; const a = c.measureText('永和九年mW').width; c.font = '40px monospace'; return a !== c.measureText('永和九年mW').width; };
      const fonts = ['HanziPen SC', 'Wawati SC', 'Hannotate SC', 'BallHand', 'Kaiti SC', 'KaiTi'].filter(f => has(`"${f}"`));
      return { webgl2: !!gl, gpu: ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : 'unknown', fonts };
    });
    console.log(JSON.stringify({ browser: browser.version(), ...info }));
  } else if (mode === 'gallery') {
    // 道具一览图：node render.mjs gallery [--out assets/道具一览.jpg]（维护图库时用）
    const { PROPS } = await import(pathToFileURL(join(ENGINE, 'js/level.js')).href);
    const ZH = JSON.parse(readFileSync(join(ROOT, 'assets/props3d.json'), 'utf8'));
    const shot = async (items, pics, title, out, cols) => {
      const vw = Math.round(cols * 1.75 * 150 + 60), vh = Math.round(Math.ceil(items.length / cols) * 2.05 * 150 + 90);      // 和 gallery.js 里的排版一致
      const page = await browser.newPage({ viewport: { width: vw, height: vh }, deviceScaleFactor: 1 });
      page.on('pageerror', e => console.log('[pageerror]', e.message));
      page.on('console', m => { if (m.type() === 'error') console.log('[page]', m.text()); });
      await page.goto(`http://127.0.0.1:${port}/gallery.html?${new URLSearchParams({ items: JSON.stringify(items), pics: JSON.stringify(pics), title, cols, ...(opt.hit ? { hit: 1 } : {}) })}`);
      await page.waitForFunction(() => window.__gallery, null, { timeout: 120000 });
      await page.screenshot({ path: out, type: 'jpeg', quality: 88 });
      await page.close();
      console.log(`→ ${out}`);
    };
    const names = Object.keys(PROPS);
    await shot(names.map(n => ({ prop: n, zh: (ZH[n] || {}).zh || '' })), {}, `3D 道具（${names.length} 个）：plan.json 里 "prop" 写英文名`, join(ROOT, 'assets/道具一览.jpg'), 9);
    const idx = existsSync(join(ROOT, 'assets/props/index.json')) ? JSON.parse(readFileSync(join(ROOT, 'assets/props/index.json'), 'utf8')).themes : {};
    const items = [], pics = {};
    for (const [k, t] of Object.entries(idx)) for (const i of t.icons) {
      const name = `pic:${k}/${i.name}`;
      pics[name] = { file: `lib/props/${i.file}`, fx: t.fx };
      items.push({ prop: name, zh: i.zh, label: `${k}/${i.name}` });
    }
    if (items.length) await shot(items, pics, `图片立牌（${items.length} 个）：整组写 "pic:pets"，单个写 "pic:pets/cat"`, join(ROOT, 'assets/立牌一览.jpg'), 16);
  } else if (mode === 'shots') {
    const out = resolve(opt.out || join(PROJ, 'work/shots'));
    rmSync(out, { recursive: true, force: true });
    mkdirSync(out, { recursive: true });
    if (!positional.length && !opt.w_set) { opt.w = rest.includes('--w') ? opt.w : 540; opt.h = rest.includes('--h') ? opt.h : 960; }
    const view = {};
    for (const k of ['zoom', 'dx', 'dy', 'yaw', 'pitch']) if (opt[k] !== undefined) view[k] = opt[k];
    const page = await open({ render: 1, ...view });
    const info = await page.evaluate(() => ({ T0: __mb.T0, T1: __mb.T1 }));
    const times = positional[0] ? positional[0].split(',').map(Number) : Array.from({ length: 24 }, (_, i) => info.T0 + (info.T1 - info.T0) * (i + 0.5) / 24);
    let i = 0;
    for (const t of times) writeFileSync(join(out, `${String(i++).padStart(3, '0')}.jpg`), await grab(page, t));
    const cols = Math.min(opt.cols, times.length), rows = Math.ceil(times.length / cols);
    spawnSync('ffmpeg', ['-v', 'error', '-y', '-framerate', '1', '-i', join(out, '%03d.jpg'), '-vf', `tile=${cols}x${rows}`, '-frames:v', '1', '-q:v', '3', join(out, 'sheet.jpg')]);
    console.log(`抽帧 ${times.map(t => t.toFixed(2)).join(', ')}\n→ ${join(out, 'sheet.jpg')}`);
  } else if (mode === 'loop') {
    // 循环自检：T1 那一刻（成片最后一帧的下一帧）应该和 T0 的第一帧一模一样；再看最后一帧到第一帧的跳变有没有比相邻两帧大
    const out = resolve(opt.out || join(PROJ, 'work/shots'));
    mkdirSync(out, { recursive: true });
    const page = await open({ render: 1 });
    const info = await page.evaluate(() => ({ T0: __mb.T0, T1: __mb.T1, loop: __mb.meta.loop }));
    if (!info.loop) console.log('这个工程关掉了循环结尾（plan.loop = false），首尾帧本来就不一样');
    const dt = 1 / opt.fps, shot = { first: info.T0, wrap: info.T1, last: info.T1 - dt, prev: info.T1 - 2 * dt, second: info.T0 + dt, fall: info.T1 - 2.2 };
    for (const k in shot) writeFileSync(join(out, `loop_${k}.jpg`), await grab(page, shot[k]));
    const psnr = (a, b) => {
      const r = spawnSync('ffmpeg', ['-v', 'info', '-i', join(out, `loop_${a}.jpg`), '-i', join(out, `loop_${b}.jpg`), '-lavfi', 'psnr', '-f', 'null', '-'], { encoding: 'utf8' });
      const m = /average:(inf|[\d.]+)/.exec(r.stderr || '');
      return m ? (m[1] === 'inf' ? Infinity : +m[1]) : NaN;
    };
    const same = psnr('first', 'wrap'), seam = psnr('last', 'first'), inner = Math.min(psnr('prev', 'last'), psnr('first', 'second'));
    spawnSync('ffmpeg', ['-v', 'error', '-y', '-i', join(out, 'loop_fall.jpg'), '-i', join(out, 'loop_last.jpg'), '-i', join(out, 'loop_first.jpg'), '-filter_complex',
      '[1:v][2:v]blend=all_mode=difference,eq=contrast=8:brightness=0.35[d];[0:v][1:v][2:v][d]hstack=inputs=4,scale=iw/2:-2', '-frames:v', '1', '-q:v', '3', join(out, 'loop.jpg')]);
    const f = (v) => (v === Infinity ? '完全一样' : v.toFixed(1) + ' dB');
    console.log(`循环自检：第一帧 vs 片尾接回来的那一帧 ${f(same)}（要 ≥ 50 dB）；最后一帧 → 第一帧 ${f(seam)}，片中相邻两帧 ${f(inner)}（两者应该差不多）`);
    console.log(same >= 50 && seam >= inner - 3 ? '首尾接得上 ✓' : '首尾接不上 ✗ —— 看 work/shots/loop.jpg（落回开头前 2.2 秒 / 最后一帧 / 第一帧 / 后两张的差）');
    console.log(`→ ${join(out, 'loop.jpg')}`);
  } else if (mode === 'cover') {
    // 封面 = 成片的第一帧（歌名、歌手写在墙上，球停在轨道口），和视频同一个尺寸，存成 PNG
    const page = await open({ render: 1 });
    const out = resolve(PROJ, opt.out || '封面.png');
    writeFileSync(out, Buffer.from((await page.evaluate(() => __mb.png(__mb.T0))).split(',')[1], 'base64'));
    console.log(`封面（第一帧）${opt.w}×${opt.h} → ${out}`);
  } else {
    // 成片：分成 jobs 段并行渲染，再拼起来配上音乐
    const tmp = join(PROJ, 'work/render');
    rmSync(tmp, { recursive: true, force: true });
    mkdirSync(tmp, { recursive: true });
    const probe = await open({ render: 1 });
    const info = await probe.evaluate(() => {
      const gl = document.createElement('canvas').getContext('webgl2'), ext = gl.getExtension('WEBGL_debug_renderer_info');
      return { T0: __mb.T0, T1: __mb.T1, lead: __mb.meta.lead, gpu: ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : 'unknown' };
    });
    await probe.close();
    const tA = opt.from !== undefined ? +opt.from : info.T0, tB = opt.to !== undefined ? +opt.to : info.T1;
    const total = Math.round((tB - tA) * opt.fps);
    const jobs = Math.max(1, Math.min(opt.jobs, Math.ceil(total / 120)));
    console.log(`渲染 ${opt.w}×${opt.h}@${opt.fps}，${tA.toFixed(2)} → ${tB.toFixed(2)} s，共 ${total} 帧，${jobs} 路并行，GPU ${info.gpu}`);
    const t0 = Date.now();
    let done = 0;
    const tick = setInterval(() => {
      const el = (Date.now() - t0) / 1000;
      process.stdout.write(`\r  ${done}/${total} 帧  ${(done / el).toFixed(1)} 帧/秒  已用 ${el.toFixed(0)}s  预计还要 ${done ? ((total - done) * el / done).toFixed(0) : '?'}s   `);
    }, 2000);
    const segs = [];
    await Promise.all(Array.from({ length: jobs }, async (_, j) => {
      const f0 = Math.floor(total * j / jobs), f1 = Math.floor(total * (j + 1) / jobs);
      const seg = join(tmp, `seg_${String(j).padStart(2, '0')}.mp4`);
      segs[j] = seg;
      const page = await open({ render: 1 });
      const ff = spawn('ffmpeg', [
        '-v', 'error', '-y', '-f', 'image2pipe', '-framerate', String(opt.fps), '-c:v', 'mjpeg', '-i', '-',
        '-c:v', 'libx264', '-preset', 'medium', '-crf', String(opt.crf), '-pix_fmt', 'yuv420p', '-g', String(opt.fps),
        '-color_primaries', 'bt709', '-color_trc', 'bt709', '-colorspace', 'bt709', '-color_range', 'tv', seg,
      ], { stdio: ['pipe', 'inherit', 'inherit'] });
      const closed = new Promise((res, rej) => ff.on('close', c => (c ? rej(new Error('ffmpeg exit ' + c)) : res())));
      for (let f = f0; f < f1; f++) {
        const buf = await grab(page, tA + f / opt.fps);
        if (!ff.stdin.write(buf)) await new Promise(r => ff.stdin.once('drain', r));
        done++;
      }
      ff.stdin.end();
      await closed;
      await page.close();
    }));
    clearInterval(tick);
    console.log(`\n画面渲染完成，用时 ${((Date.now() - t0) / 1000).toFixed(0)}s，合成音乐…`);
    writeFileSync(join(tmp, 'list.txt'), segs.map(s => `file '${s.replace(/'/g, "'\\''")}'`).join('\n'));
    const audio = join(PROJ, plan.audio);
    const out = resolve(PROJ, opt.out || `${plan.title || basename(PROJ)}_小球坠落.mp4`);
    // 画面时间 0 = 音乐时间 T0（负数 = 片头导入），所以音乐要么延后、要么从中间切入
    const aStart = Math.max(0, tA), aDelay = Math.max(0, -tA);
    const af = [`atrim=start=${aStart}:end=${Math.max(aStart + 0.1, tB)}`, 'asetpts=PTS-STARTPTS', ...(aDelay ? [`adelay=${Math.round(aDelay * 1000)}:all=1`] : []), 'apad'];
    const r = spawnSync('ffmpeg', [
      '-v', 'error', '-y', '-f', 'concat', '-safe', '0', '-i', join(tmp, 'list.txt'), '-i', audio,
      '-filter_complex', `[1:a]${af.join(',')}[a]`, '-map', '0:v', '-map', '[a]',
      '-c:v', 'copy', '-c:a', 'aac', '-b:a', '256k', '-shortest', '-movflags', '+faststart', out,
    ], { stdio: 'inherit' });
    if (r.status) throw new Error('合成失败');
    console.log(`成片 → ${out}`);
  }
  await browser.close();
  server.close();
}
