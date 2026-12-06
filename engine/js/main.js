// 两种模式：
//   ?render=1&w=1080&h=1920           逐帧抓图（scripts/render.mjs 驱动；封面就是抓第一帧）
//   （什么都不带）                     浏览器里交互式波形与单字卡点校准工作台
import { attach } from './level.js';
import { Stage } from './scene.js';

const q = new URLSearchParams(location.search);
const base = q.get('base') || 'p/';
const $ = (id) => document.getElementById(id);
const canvas = $('stage'), wrap = $('wrap');
let level = attach(await (await fetch(`${base}work/level.json`, { cache: 'no-store' })).json());

if (q.has('render')) await capture(); else await preview();

async function capture() {
  document.body.classList.add('capture');
  const w = +q.get('w') || 1080, h = +q.get('h') || 1920;
  const stage = new Stage(canvas, { capture: true, shadowSize: 4096 });
  await stage.setLevel(level, base);
  stage.resize(w, h, 1);
  wrap.style.width = canvas.style.width = w + 'px';
  wrap.style.height = canvas.style.height = h + 'px';
  for (const k of ['yaw', 'pitch', 'zoom', 'dx', 'dy']) if (q.has(k)) stage.view[k] = +q.get(k);
  const api = {
    T0: level.T0, T1: level.T1, meta: level.meta,
    secs: level.secs.map(s => ({ name: s.name, t0: s.t0, n: s.n })),
    draw(t) { stage.render(t); },
    frame(t, quality = 0.95) { stage.render(t); return canvas.toDataURL('image/jpeg', quality); },
    png(t) { stage.render(t); return canvas.toDataURL('image/png'); },
  };
  stage.render(level.T0);
  window.__mb = api;
}

async function preview() {
  const stage = new Stage(canvas, { shadowSize: 2048 });
  await stage.setLevel(level, base);
  const ratio = (q.get('ratio') || '9:16').split(':').map(Number);
  const stagePane = document.querySelector('.stage-pane');
  const fit = () => {
    const H = Math.max(240, (stagePane?.clientHeight || innerHeight) - 24);
    const maxW = Math.max(180, (stagePane?.clientWidth || innerWidth) - 24);
    const W = Math.min(maxW, H * ratio[0] / ratio[1]);
    const h = W * ratio[1] / ratio[0];
    wrap.style.width = W + 'px'; wrap.style.height = h + 'px';
    canvas.style.width = W + 'px'; canvas.style.height = h + 'px';
    stage.resize(W, h, Math.min(devicePixelRatio, 2));
  };
  addEventListener('resize', fit);
  fit();
  stage.render(level.T0);

  // 加载歌词（用于波形上显示人声汉字标签）与已有单点微调
  let lyricsData = null;
  try {
    const r = await fetch(`${base}work/lyrics.json`, { cache: 'no-store' });
    if (r.ok) lyricsData = await r.json();
  } catch {}
  let pendingEdits = new Map();
  try {
    const r = await fetch(`${base}work/hit_overrides.json`, { cache: 'no-store' });
    if (r.ok) {
      const ov = await r.json();
      for (const e of ov.edits || []) pendingEdits.set(e.orig, e.t);
    }
  } catch {}

  const audioNormal = new Audio(`${base}${level.meta.audio}`);
  let audioClick = null;
  let useClick = false;
  let playing = false;
  let leadStartMs = null;
  let extraOffsetMs = 0;

  const setStatus = (msg, isErr = false) => {
    const el = $('status');
    el.textContent = msg;
    el.style.color = isErr ? '#ff8787' : '#8ce99a';
  };

  // 关联每个碰撞点的人声汉字标签
  const labelHits = (lv) => {
    const units = lyricsData ? lyricsData.lines.flatMap(l => l.units || []) : [];
    return lv.hits.map(h => {
      let label = '';
      if (h.vocal && units.length) {
        let best = null, bd = 0.08;
        for (const u of units) {
          const d = Math.abs(u.t - h.t);
          if (d < bd) { bd = d; best = u; }
        }
        if (best) label = best.c;
      }
      return { id: h.id, orig: h.t, t: h.t, vocal: !!h.vocal, level: h.level, acc: h.acc, label };
    });
  };
  let markers = labelHits(level);

  const refreshSidebar = () => {
    $('title').textContent = `${level.meta.title || '未命名'}${level.meta.artist ? ' — ' + level.meta.artist : ''}`;
    $('meta').textContent = `${level.meta.duration.toFixed(1)}s · ${Math.round(level.meta.bpm)} BPM · ${level.hits.length} 次碰撞`;
    const badges = [];
    if (lyricsData?.align === 'ctc') badges.push('MMS_FA CTC 强制对齐');
    if (level.meta.themeMode === 'dark') badges.push('暗黑主题');
    if (level.meta.hitStyle === 'awaken') badges.push('永久觉醒状态');
    if (level.meta.hitLight) badges.push('3D 动态点光源');
    if (level.director) badges.push('导演诗意特效');
    $('badges').innerHTML = badges.map(b => `<span class="pill">${b}</span>`).join('');
    $('scrubber').min = String(level.T0.toFixed(2));
    $('scrubber').max = String(level.T1.toFixed(2));
  };
  refreshSidebar();

  const activeAudio = () => (useClick && audioClick ? audioClick : audioNormal);
  const currentTime = () => {
    const a = activeAudio();
    if (!playing) return Number($('scrubber').value) || level.T0;
    if (leadStartMs !== null && a.paused && a.currentTime === 0) {
      return Math.min(0, level.T0 + (performance.now() - leadStartMs) / 1000);
    }
    return a.currentTime;
  };

  let leadTimer = null;
  const startPlay = (fromT = null) => {
    clearTimeout(leadTimer);
    $('go').style.display = 'none';
    const a = activeAudio();
    const startAt = fromT !== null ? fromT : Number($('scrubber').value);
    playing = true;
    if (startAt < 0) {
      a.pause();
      a.currentTime = 0;
      leadStartMs = performance.now() - (startAt - level.T0) * 1000;
      leadTimer = setTimeout(() => { if (playing) a.play(); }, Math.max(0, -startAt * 1000 / a.playbackRate));
    } else {
      leadStartMs = null;
      a.currentTime = Math.max(0, Math.min(level.meta.duration, startAt));
      a.play();
    }
  };
  const pausePlay = () => {
    clearTimeout(leadTimer);
    playing = false;
    audioNormal.pause();
    if (audioClick) audioClick.pause();
  };
  const togglePlay = () => (playing ? pausePlay() : startPlay());

  $('go').onclick = () => startPlay(level.T0);
  $('playBtn').onclick = togglePlay;

  document.querySelectorAll('[data-rate]').forEach(btn => {
    btn.onclick = () => {
      const r = parseFloat(btn.dataset.rate);
      audioNormal.playbackRate = r;
      if (audioClick) audioClick.playbackRate = r;
      document.querySelectorAll('[data-rate]').forEach(b => b.classList.toggle('active', b === btn));
    };
  });

  $('clickBtn').onclick = async () => {
    const btn = $('clickBtn');
    if (!useClick) {
      if (!audioClick) {
        btn.disabled = true;
        setStatus('正在检查 / 合成听觉验拍音轨 click_check.wav…');
        let ok = false;
        try {
          const head = await fetch(`${base}work/click_check.wav`, { method: 'HEAD', cache: 'no-store' });
          ok = head.ok;
        } catch {}
        if (!ok) {
          const res = await fetch('/api/gen-click', { method: 'POST' });
          const j = await res.json();
          if (!j.ok) {
            btn.disabled = false;
            setStatus('生成失败：' + (j.error || '未知错误'), true);
            return;
          }
        }
        audioClick = new Audio(`${base}work/click_check.wav?v=${Date.now()}`);
        audioClick.playbackRate = audioNormal.playbackRate;
        btn.disabled = false;
      }
      const cur = currentTime();
      audioNormal.pause();
      useClick = true;
      btn.textContent = 'Click 验拍: 开';
      btn.classList.add('active');
      setStatus('已切换到多音色 Click 验拍音轨');
      if (playing) startPlay(cur);
    } else {
      const cur = currentTime();
      if (audioClick) audioClick.pause();
      useClick = false;
      btn.textContent = 'Click 验拍: 关';
      btn.classList.remove('active');
      setStatus('已切回原曲音频');
      if (playing) startPlay(cur);
    }
  };

  $('scrubber').oninput = () => {
    const t = parseFloat($('scrubber').value);
    $('timeLabel').textContent = `${t.toFixed(2)}s`;
    if (playing) startPlay(t);
    else {
      if (t >= 0) activeAudio().currentTime = Math.min(level.meta.duration, t);
      stage.render(t + extraOffsetMs / 1000);
    }
  };

  $('offsetSlider').oninput = () => {
    extraOffsetMs = parseFloat($('offsetSlider').value);
    $('offsetLabel').textContent = `${extraOffsetMs > 0 ? '+' : ''}${extraOffsetMs}ms`;
    if (!playing) stage.render(currentTime() + extraOffsetMs / 1000);
  };

  $('resetBtn').onclick = () => {
    pendingEdits.clear();
    markers = labelHits(level);
    setStatus('已清空本地单点拖拽（点“保存微调并重建关卡”写回）');
  };

  $('saveBtn').onclick = async () => {
    const btn = $('saveBtn');
    btn.disabled = true;
    setStatus('正在保存并重建 3D 关卡…');
    try {
      const edits = [...pendingEdits.entries()].map(([orig, t]) => ({ orig: Number(orig.toFixed(4)), t: Number(t.toFixed(4)) }));
      const payload = { edits };
      if (extraOffsetMs !== 0) payload.offset = extraOffsetMs / 1000;
      const res = await fetch('/api/save-overrides', {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const j = await res.json();
      if (!j.ok) throw new Error(j.error || '重建失败');
      // 刷新页面重新加载新生成的 level.json 与 click 音轨
      audioClick = null;
      setStatus(`保存成功（${j.hits} 次碰撞），正在刷新场景…`);
      setTimeout(() => location.reload(), 350);
    } catch (e) {
      btn.disabled = false;
      setStatus('保存失败：' + e.message, true);
    }
  };

  addEventListener('keydown', (e) => {
    if (e.target && ['INPUT', 'TEXTAREA'].includes(e.target.tagName)) return;
    if (e.key === 'ArrowRight') startPlay(Math.min(level.T1, currentTime() + 5));
    if (e.key === 'ArrowLeft') startPlay(Math.max(level.T0, currentTime() - 5));
    if (e.key === ' ') { e.preventDefault(); togglePlay(); }
  });

  // 波形与可拖拽单字卡点时间轴
  const waveCanvas = $('waveCanvas');
  const wCtx = waveCanvas.getContext('2d');
  const pxPerSec = 95;
  const dur = Math.max(10, level.meta.duration);
  const totalW = Math.ceil(dur * pxPerSec);
  waveCanvas.width = totalW;
  const wH = waveCanvas.height;

  let peaks = [];
  (async () => {
    try {
      const ac = new (window.AudioContext || window.webkitAudioContext)();
      const arr = await (await fetch(`${base}${level.meta.audio}`)).arrayBuffer();
      const buf = await ac.decodeAudioData(arr);
      const ch = buf.getChannelData(0);
      const step = Math.max(1, Math.floor(ch.length / totalW));
      const out = new Float32Array(totalW);
      for (let x = 0; x < totalW; x++) {
        let mv = 0;
        const s = x * step;
        for (let j = 0; j < step && s + j < ch.length; j += 4) {
          const v = Math.abs(ch[s + j]);
          if (v > mv) mv = v;
        }
        out[x] = mv;
      }
      peaks = out;
      ac.close().catch(() => {});
    } catch {}
  })();

  let dragging = null;
  waveCanvas.addEventListener('mousedown', (e) => {
    const rect = waveCanvas.getBoundingClientRect();
    const x = e.clientX - rect.left;
    const tClick = x / pxPerSec;
    const near = markers.find(m => Math.abs(m.t * pxPerSec - x) < 9);
    if (near && e.button === 0) {
      dragging = near;
      return;
    }
    const clamped = Math.max(0, Math.min(dur, tClick));
    $('scrubber').value = clamped.toFixed(2);
    $('timeLabel').textContent = `${clamped.toFixed(2)}s`;
    if (playing) startPlay(clamped);
    else {
      activeAudio().currentTime = clamped;
      stage.render(clamped + extraOffsetMs / 1000);
    }
  });

  addEventListener('mousemove', (e) => {
    if (!dragging) return;
    const rect = waveCanvas.getBoundingClientRect();
    const x = Math.max(0, Math.min(totalW, e.clientX - rect.left));
    dragging.t = Number((x / pxPerSec).toFixed(4));
    pendingEdits.set(dragging.orig, dragging.t);
    setStatus(`微调「${dragging.label || '拍点'}」：${dragging.orig.toFixed(3)}s → ${dragging.t.toFixed(3)}s（未保存）`);
  });

  addEventListener('mouseup', () => { dragging = null; });

  const waveWrap = $('waveWrap');
  const drawWave = (curT) => {
    const sx = waveWrap.scrollLeft;
    const vw = waveWrap.clientWidth || 800;
    const x0 = Math.max(0, Math.floor(sx) - 20);
    const x1 = Math.min(totalW, Math.ceil(sx + vw) + 20);

    wCtx.fillStyle = '#110f0d';
    wCtx.fillRect(x0, 0, x1 - x0, wH);

    // 秒刻度
    wCtx.strokeStyle = '#241f1b';
    wCtx.fillStyle = '#6e645b';
    wCtx.font = '10px monospace';
    const s0 = Math.max(0, Math.floor(x0 / pxPerSec));
    const s1 = Math.ceil(x1 / pxPerSec);
    for (let s = s0; s <= s1; s++) {
      const x = s * pxPerSec;
      wCtx.beginPath(); wCtx.moveTo(x, 0); wCtx.lineTo(x, wH); wCtx.stroke();
      wCtx.fillText(`${s}s`, x + 3, wH - 4);
    }

    // 音频波形
    if (peaks.length) {
      wCtx.fillStyle = '#4b433b';
      for (let x = x0; x < x1 && x < peaks.length; x++) {
        const h = peaks[x] * (wH * 0.44);
        wCtx.fillRect(x, wH * 0.58 - h, 1, h * 2);
      }
    }

    // 碰撞竖线与单字标签
    const t0 = x0 / pxPerSec - 0.5, t1 = x1 / pxPerSec + 0.5;
    for (const m of markers) {
      if (m.t < t0 || m.t > t1) continue;
      const x = m.t * pxPerSec;
      const col = m.vocal ? '#f67b64' : (m.level === 0 || m.acc >= 0.65 ? '#6fa9fb' : '#f2a540');
      wCtx.strokeStyle = col;
      wCtx.lineWidth = m === dragging ? 3 : 1.5;
      wCtx.beginPath(); wCtx.moveTo(x, 20); wCtx.lineTo(x, wH - 16); wCtx.stroke();
      if (m.label) {
        wCtx.fillStyle = col;
        wCtx.font = 'bold 12px "PingFang SC", sans-serif';
        wCtx.textAlign = 'center';
        wCtx.fillText(m.label, x, 14);
      }
    }
    wCtx.textAlign = 'left';

    // 播放头
    const px = Math.max(0, curT) * pxPerSec;
    wCtx.strokeStyle = '#ffffff';
    wCtx.lineWidth = 2;
    wCtx.beginPath(); wCtx.moveTo(px, 0); wCtx.lineTo(px, wH); wCtx.stroke();
    if (playing && (px < sx + 40 || px > sx + vw - 80)) {
      waveWrap.scrollLeft = Math.max(0, px - vw * 0.3);
    }
  };

  const tick = () => {
    const t = currentTime();
    if (playing) {
      $('scrubber').value = t.toFixed(2);
      $('timeLabel').textContent = `${t.toFixed(2)}s`;
      stage.render(t + extraOffsetMs / 1000);
    }
    drawWave(t);
    const sec = level.secs[level.secAt(t)];
    $('hud').textContent = `${t.toFixed(2)}s · ${sec.name}`;
    requestAnimationFrame(tick);
  };
  tick();
}
