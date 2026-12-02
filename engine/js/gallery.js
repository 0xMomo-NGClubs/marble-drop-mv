// 道具一览：把道具（或图片立牌）排成一张图，下面写名字。scripts/render.mjs gallery 驱动。
//   ?items=[{"prop":"bar","zh":"木琴键"},…]&cols=6&title=…&pics={…}&hit=1（hit=1 画成刚被砸到的样子）
import * as THREE from 'three';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';
import { PROPS, R, registerPics } from './level.js';
import { makeProp, setEnvMap, loadPics } from './props.js';

const q = new URLSearchParams(location.search);
const items = JSON.parse(q.get('items') || '[]');
const pics = JSON.parse(q.get('pics') || '{}');
const cols = +q.get('cols') || 6, CW = 1.75, CH = 2.05, PX = 150;
const rows = Math.ceil(items.length / cols);
const W = Math.round(cols * CW * PX + 60), H = Math.round(rows * CH * PX + 90);
registerPics(pics);
await loadPics(pics, Object.keys(pics));

const canvas = document.getElementById('stage'), wrap = document.getElementById('wrap');
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, preserveDrawingBuffer: true });
renderer.setSize(W, H, false);
canvas.style.width = wrap.style.width = W + 'px';
canvas.style.height = wrap.style.height = H + 'px';
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.VSMShadowMap;
renderer.toneMapping = THREE.NeutralToneMapping;
const scene = new THREE.Scene();
scene.background = new THREE.Color(0xe4dcd2);
const pmrem = new THREE.PMREMGenerator(renderer);
scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
scene.environmentIntensity = 0.3;
setEnvMap(scene.environment);
scene.add(new THREE.HemisphereLight(0xffffff, 0xe6e6e6, 0.9));
const sun = new THREE.DirectionalLight(0xffffff, 1.9);
sun.position.set(-7, 14, 16);
sun.castShadow = true;
sun.shadow.mapSize.set(4096, 4096);
const sc = sun.shadow.camera;
sc.left = -16; sc.right = 16; sc.top = 16; sc.bottom = -16; sc.near = 2; sc.far = 80;
sun.shadow.radius = 6; sun.shadow.blurSamples = 16; sun.shadow.bias = -0.0004;
scene.add(sun, sun.target);
const wall = new THREE.Mesh(new THREE.PlaneGeometry(200, 200), new THREE.MeshStandardMaterial({ color: 0xe4dcd2, roughness: 0.96 }));
wall.receiveShadow = true;
scene.add(wall);

// 正交镜头，稍微从上往下看（和成片里的俯角差不多）
const hw = W / PX / 2, hh = H / PX / 2;
const cam = new THREE.OrthographicCamera(-hw, hw, hh, -hh, 1, 100);
const cy = -(rows - 1) * CH / 2 - 0.25, pitch = 0.4;
cam.position.set(0, cy + 30 * Math.sin(pitch), 30 * Math.cos(pitch));
cam.lookAt(0, cy, 0.5);
cam.updateMatrixWorld(true);
cam.updateProjectionMatrix();
sun.target.position.set(0, cy, 0);

if (q.get('title')) { const h1 = document.createElement('h1'); h1.textContent = q.get('title'); wrap.append(h1); }
items.forEach((it, i) => {
  const x = (i % cols - (cols - 1) / 2) * CW, y = -Math.floor(i / cols) * CH;
  const sh = PROPS[it.prop];
  const h = { id: i, prop: it.prop, x, y: y + (sh.kind === 'round' ? R + sh.rad : 0.15), nx: 0, ny: 1, s: 1, off: 0, r1: (i * 0.377) % 1, r2: i % 2 ? 0.2 : 0.8, sec: 0, acc: 1 };
  const p = makeProp(h, it.color ? [it.color] : null);
  if (q.get('hit')) p.update(0.07, 0);
  scene.add(p.group);
  const v = new THREE.Vector3(x, y - (sh.kind === 'round' ? 0.62 : 0.72), 1).project(cam);
  const lab = document.createElement('div');
  lab.className = 'lab';
  lab.innerHTML = `${it.zh || ''}<small>${it.label || it.prop}</small>`;
  lab.style.left = ((v.x + 1) / 2 * W) + 'px';
  lab.style.top = ((1 - v.y) / 2 * H) + 'px';
  wrap.append(lab);
});
renderer.render(scene, cam);
window.__gallery = { w: W, h: H };
