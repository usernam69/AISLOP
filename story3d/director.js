// Turns one story scene into a 3D shot list and renders single frames. Driven by render.mjs through
// window.loadScene(job) and window.frame(f, url). Everything is a pure function of the frame number.
import * as T from 'three';
import { FontLoader } from 'three/addons/loaders/FontLoader.js';
import { TextGeometry } from 'three/addons/geometries/TextGeometry.js';
import { buildCharacter, animate } from './characters.js';
import { buildProp, animateProp, propPos } from './props.js';
import { buildSet } from './sets.js';
import { mat, group, mesh, col, clamp, lerp, smooth, rng } from './util.js';

const font = new FontLoader().parse(await (await fetch('/node_modules/three/examples/fonts/helvetiker_bold.typeface.json')).json());
const canvas = document.createElement('canvas');
const renderer = new T.WebGLRenderer({ canvas, antialias: true });
renderer.shadowMap.enabled = true; renderer.shadowMap.type = T.PCFShadowMap;
renderer.toneMapping = T.NeutralToneMapping; renderer.toneMappingExposure = 1.02;
const gl = renderer.getContext();
let S = null, buf = null;

const overlayMat = () => new T.ShaderMaterial({
  transparent: true, depthTest: false, depthWrite: false, toneMapped: false,
  uniforms: { tint: { value: new T.Vector4() }, flash: { value: 0 }, fade: { value: 0 }, lines: { value: -1 }, vig: { value: 0.42 } },
  vertexShader: 'varying vec2 v; void main(){v=position.xy; gl_Position=vec4(position.xy,0.,1.);}',
  fragmentShader: `varying vec2 v; uniform vec4 tint; uniform float flash,fade,lines,vig;
    float h(float n){return fract(sin(n*127.1)*43758.5453);}
    vec4 over(vec4 a,vec3 c,float k){float o=k+a.a*(1.-k); return vec4(o>0.?(c*k+a.rgb*a.a*(1.-k))/o:c,o);}
    void main(){ vec4 c=vec4(0.); c=over(c,tint.rgb,tint.a); float r=length(v*vec2(1.,.82)); c=over(c,vec3(.02,.01,.06),vig*smoothstep(.72,1.45,r));
      if(lines>=0.){ float a=atan(v.y*.5625,v.x)*24.; float i=floor(a),f=abs(fract(a)-.5)*2.; float n=h(i+lines*17.); float s=.62+.5*h(i*3.1+lines*5.); float w=(1.-f)-.62+.5*clamp((r-s)*1.4,0.,1.); c=over(c,vec3(1.),step(.45,n)*step(s,r)*smoothstep(0.,.1,w)*.7); }
      c=over(c,vec3(1.),flash); c=over(c,vec3(0.),fade); gl_FragColor=c; }`,
});

function buildTitle(tx) {
  const size = 0.205 * (tx.size || 170) / 170, c = tx.color || '#ffe23c';
  const g = new TextGeometry(String(tx.text), { font, size, depth: 0.07, curveSegments: 6, bevelEnabled: true, bevelThickness: 0.018, bevelSize: 0.013, bevelSegments: 3 });
  g.computeBoundingBox(); const w = g.boundingBox.max.x - g.boundingBox.min.x; g.center();
  const m = mesh(g, [mat(c, { glow: 0.6, roughness: 0.4 }), mat(col(c).multiplyScalar(0.16).getStyle(), { roughness: 0.5 })], 0, 0, 0, false, false);
  const back = mesh(new TextGeometry(String(tx.text), { font, size, depth: 0.03, curveSegments: 4, bevelEnabled: true, bevelThickness: 0.01, bevelSize: 0.03, bevelSegments: 2 }).center(), new T.MeshBasicMaterial({ color: 0x120f1e }), 0, 0, -0.07, false, false);
  const o = group(m, back); o.userData = { tx, fit: Math.min(1, 2.75 / w) };
  return o;
}

function buildParticles(kind, seed) {
  const n = { embers: 60, snow: 130, sparkles: 55, dust: 70 }[kind] || 50, r = rng(seed * 7 + 1);
  const c = { embers: '#ff8a2a', snow: '#ffffff', sparkles: '#ffe58a', dust: '#fff0d0' }[kind] || '#ffffff';
  const m = new T.InstancedMesh(kind === 'sparkles' ? new T.OctahedronGeometry(1) : new T.SphereGeometry(1, 8, 6), new T.MeshBasicMaterial({ color: col(c), transparent: true, opacity: kind === 'dust' ? 0.5 : 0.95, toneMapped: false }), n);
  m.frustumCulled = false;
  const P = Array.from({ length: n }, () => [r(-3.4, 3.4), r(0, 3), r(-2.3, 2), r(0, 6.28), r(0.6, 1.4)]), M = new T.Matrix4(), Q = new T.Quaternion(), V = new T.Vector3(), Z = new T.Vector3();
  m.userData.tick = t => {
    P.forEach(([x, y, z, p, k], i) => {
      let s = 0.012 * k, Y = y, X = x;
      if (kind === 'embers') { Y = (y + t * 0.55 * k) % 3; X += Math.sin(t * 1.6 + p) * 0.2; s = 0.016 * k * (1 - Y / 3.2); }
      else if (kind === 'snow') { Y = 3 - (y + t * 0.5 * k) % 3; X += Math.sin(t + p) * 0.15; s = 0.018 * k; }
      else if (kind === 'sparkles') { s = 0.03 * k * Math.max(0, Math.sin(t * 2.6 * k + p)) ** 2; Y += Math.sin(t * 0.6 + p) * 0.12; }
      else { X += Math.sin(t * 0.35 + p) * 0.4; Y += Math.sin(t * 0.5 + p * 2) * 0.15; s = 0.009 * k; }
      m.setMatrixAt(i, M.compose(V.set(X, Y, z), Q.setFromEuler(new T.Euler(0, t * 2 + p, 0)), Z.set(s, kind === 'sparkles' ? s * 1.7 : s, s)));
    });
    m.instanceMatrix.needsUpdate = true;
  };
  return m;
}

/** Keep props readable: move them out from behind a character's head, and below a title card. */
function clearProp(q, sc) {
  const p = { ...q }, titled = !!(sc.texts?.length || sc.text), xs = sc.chars.flatMap(c => 'to_x' in c ? [c.x ?? 0.5, c.to_x] : [c.x ?? 0.5]);
  if (p.front) return p;
  const near = xs.find(x => Math.abs(x - (p.x ?? 0.5)) < 0.13);
  if (p.kind === 'crown' && near !== undefined) return { ...p, x: near, y: 0.18, size: Math.min(p.size ?? 1, 0.8) };
  if (near !== undefined) {
    const free = [0.2, 0.8, 0.24, 0.76, 0.5].filter(x => xs.every(c => Math.abs(c - x) >= 0.2) && (sc.props || []).every(o => o === q || Math.abs((o.x ?? 0.5) - x) > 0.2));
    if (free.length) p.x = free.sort((a, b) => Math.abs(a - p.x) - Math.abs(b - p.x))[0];
  }
  if (titled && (p.y ?? 0.4) < 0.42) p.y = 0.42;
  return p;
}

/** Shot list: a wide shot, close-ups while a side character talks, and one reframing cut in long scenes. */
function planShots(job, narrator) {
  const { scene: sc, speakers = [], fps, frames } = job, dur = frames / fps, on = new Map(sc.chars.map(c => [c.id, c]));
  const r = rng(job.idx * 31 + 3); r(); const side = r() > 0.5 ? 1 : -1, az = side * r(0.06, 0.2), el = r(-0.12, 0.45);
  const wide = { from: 0, type: sc.shot || 'wide', az, el }, shots = [wide];
  let i = 0;
  while (i < speakers.length) {
    let j = i; while (j < speakers.length && speakers[j] === speakers[i]) j++;
    const id = speakers[i], len = (j - i) / fps;
    if (id && id !== narrator && on.has(id) && !sc.shot) {
      if (len >= 0.8) shots.push({ from: i / fps, type: 'close', id, az: side * -0.16 }, { from: Math.min(dur, j / fps), type: 'wide', az, el });
    }
    i = j;
  }
  if (shots.length === 1 && !sc.shot && dur > 6.2 && !['shake', 'static'].includes(sc.camera) && !sc.chars.some(c => 'to_x' in c)) shots.push({ from: dur * 0.54, type: 'wide', az: -az * 1.5, el: el > 0.15 ? -0.35 : 0.55, tight: 0.93 });
  const out = shots.filter((s, k) => k === shots.length - 1 ? s.from < dur - 0.35 || k === 0 : shots[k + 1].from - s.from > 0.02);
  out.forEach((s, k) => { s.to = out[k + 1]?.from ?? dur; });
  return out;
}

function disposeAll(root) {
  root.traverse(o => { o.geometry?.dispose(); for (const m of [].concat(o.material || [])) { for (const k of ['map', 'emissiveMap']) m[k]?.dispose(); m.dispose(); } o.shadow?.map?.dispose(); });
}

window.loadScene = job => {
  if (S) { disposeAll(S.scene); disposeAll(S.cam); }
  const { scene: sc, size: [w, h] } = job;
  renderer.setSize(w, h, false); buf = new Uint8Array(w * h * 4);
  const scene = new T.Scene(), cam = new T.PerspectiveCamera(32, w / h, 0.1, 120); scene.add(cam);
  const env = buildSet(sc.set, sc.time || 'day', sc.bg_seed || 1), P = env.userData.P; scene.add(env);
  scene.background = new T.Color(0x000000);
  if (env.userData.fog) scene.fog = new T.Fog(...env.userData.fog);
  const hemi = new T.HemisphereLight(P.sky, P.gnd, P.hi), key = new T.DirectionalLight(P.key, P.ki), rim = new T.DirectionalLight(P.rim, P.ri), pt = new T.PointLight('#ff9a5a', 0, 6, 1.6);
  key.position.set(...P.kp); key.castShadow = true; key.shadow.mapSize.set(1536, 1536); key.shadow.bias = -0.0012; key.shadow.normalBias = 0.045; key.shadow.radius = 2;
  Object.assign(key.shadow.camera, { left: -5, right: 5, top: 4.6, bottom: -3, near: 0.5, far: 16 });
  rim.position.set(3.4, 3.2, -3.4); scene.add(hemi, key, rim, pt);
  const chars = sc.chars.map(c => { const k = buildCharacter(job.characters[c.id], c); scene.add(k.root); return k; });
  // characters that share a spot step apart in depth
  chars.forEach((c, i) => { if (c.ch.z === undefined) c.ch = { ...c.ch, z: (i % 2) * -0.12 }; });
  const props = (sc.props || []).map(q => clearProp(q, sc)).map(p => { const o = buildProp(p, font); scene.add(o); return o; });
  const titles = (sc.texts || (sc.text ? [sc.text] : [])).map(t => { const o = buildTitle(t); cam.add(o); return o; });
  const parts = sc.particles ? buildParticles(sc.particles, job.idx + 1) : null; if (parts) scene.add(parts);
  const ov = new T.Mesh(new T.PlaneGeometry(2, 2), overlayMat()); ov.frustumCulled = false; ov.renderOrder = 1000; scene.add(ov);
  const narrator = Object.keys(job.characters).find(k => job.characters[k].narrator);
  S = { job, scene, cam, env, chars, props, titles, parts, ov, pt, narrator, shots: planShots(job, narrator) };
  return S.shots.map(s => `${s.type}@${s.from.toFixed(1)}`).join(' ');
};

function placeCamera(t, shake) {
  const { job: { scene: sc }, cam, chars } = S, sh = S.shots.findLast(s => t >= s.from - 1e-6) || S.shots[0];
  const st = t - sh.from, u = clamp(st / Math.max(0.01, sh.to - sh.from)), kind = sc.camera || 'zoom_in';
  let D = 5.15, az = sh.az, y = 1.45 + (sh.el || 0), tx = 0, ty = 1.12;
  if (sh.type === 'close') {
    const c = chars.find(q => q.ch.id === sh.id), s = c.root.scale.y; tx = c.root.position.x + (c.root.position.x > 0 ? -0.18 : 0.18); ty = 1.2 * s + 0.02; D = lerp(2.55, 2.3, u); y = 1.32 * s;
  } else if (sh.type === 'medium') { D = lerp(3.7, 3.4, u); tx = (chars[0]?.root.position.x || 0) * 0.6; ty = 1.18; }
  else if (sh.type === 'low') { D = lerp(4.9, 4.6, u); y = 0.4; ty = 1.25; }
  else if (sh.type === 'high') { D = 5.6; y = 3.3; ty = 0.9; }
  else {
    D *= sh.tight || 1;
    if (kind === 'zoom_in') D *= lerp(1.05, 0.92, u);
    else if (kind === 'zoom_out') { D *= lerp(0.9, 1.1, u); y += u * 0.25; }
    else if (kind === 'pan_left') { az += lerp(0.2, -0.2, smooth(u)); tx = lerp(0.18, -0.18, u); }
    else if (kind === 'pan_right') { az += lerp(-0.2, 0.2, smooth(u)); tx = lerp(-0.18, 0.18, u); }
    else if (kind === 'punch_in') D *= 1.14 - 0.2 * smooth(st / 0.3) - 0.04 * u;
    else if (kind === 'rise') { y = lerp(0.45, 2.3, smooth(u)); ty = lerp(1.22, 1.05, u); }
    else if (kind === 'shake') shake = Math.max(shake, 0.022);
  }
  const n = (a, b) => Math.sin(t * a + b) * 0.5 + Math.sin(t * a * 1.73 + b * 2.1) * 0.5;
  tx += n(0.9, 1) * 0.012; y += n(0.7, 4) * 0.012;                       // hand-held drift
  cam.position.set(tx + Math.sin(az) * D, y, Math.cos(az) * D);
  if (shake) { cam.position.x += n(47, 0) * shake; cam.position.y += n(41, 2) * shake; ty += n(53, 5) * shake; }
  cam.lookAt(tx, ty, 0); if (shake) cam.rotateZ(n(37, 7) * shake * 0.25);
  cam.updateMatrixWorld(true);
  return sh;
}

function draw(f) {
  const { job, scene, cam, env, chars, props, titles, parts, ov, pt } = S, sc = job.scene, fx = sc.fx || [], t = f / job.fps, dur = job.frames / job.fps, u = f / Math.max(1, job.frames - 1);
  let shake = 0; if (fx.includes('shake')) shake = 0.03; if (fx.includes('quake')) shake = 0.014 + 0.05 * Math.exp(-t * 1.5);
  const M = job.mouth || [], q = i => M[clamp(i, 0, M.length - 1)] || 0, mouth = M.length ? q(f - 1) * 0.25 + q(f) * 0.5 + q(f + 1) * 0.25 : 0;
  const speaker = job.speakers?.length ? job.speakers[Math.min(f, job.speakers.length - 1)] : null;
  // two passes: characters first (for their positions), then the camera, then characters again facing it
  for (let pass = 0; pass < 2; pass++) {
    if (pass) S.sh = placeCamera(t, shake);
    for (const c of chars) {
      const me = c.root.position, other = chars.find(o => o !== c && o.ch.id === speaker) || null;
      const vis = props.filter(p => t >= (p.userData.p.at || 0)), star = vis.find(p => p.userData.p.kind === 'blackhole') || vis[0], mate = chars.find(o => o !== c);
      let look = null, toTarget = false;
      if (other && speaker !== S.narrator) look = new T.Vector3(other.root.position.x, 1.35, other.root.position.z);
      else if (c.ch.id === speaker && speaker !== S.narrator && mate) { look = new T.Vector3(mate.root.position.x, 1.35, 1.6); toTarget = true; }
      else if (star) look = propPos(star.userData.p).setZ(0.35);
      else if (mate) look = new T.Vector3(mate.root.position.x, 1.35, 0.6);
      animate(c, t, { mouth: c.ch.id === speaker ? mouth : 0, talking: c.ch.id === speaker && M.length > 0, speaker: c.ch.id === speaker, lookAt: look, pointAt: star ? propPos(star.userData.p) : look, toTarget, camPos: cam.position, u });
    }
  }
  env.userData.tick?.(t);
  let lit = null; for (const p of props) { animateProp(p, t, cam); if (p.visible && p.userData.light) lit ??= p; }
  if (lit) { pt.position.copy(lit.position).add(new T.Vector3(0, 0, 0.5)); pt.color.set(lit.userData.light); pt.intensity = 2.2 * lit.scale.x; } else pt.intensity = 0;
  parts?.userData.tick(t);
  for (const o of titles) {
    const { tx, fit } = o.userData, a = t - (tx.at ?? 0.2); o.visible = a >= 0; if (!o.visible) continue;
    const pop = tx.style === 'pop'; let k = pop ? (a < 0.3 ? 0.2 + 0.9 * Math.min(1, a / 0.16) + 0.12 * Math.sin(Math.min(1, a / 0.3) * Math.PI) - 0.1 * smooth((a - 0.16) / 0.14) : 1) : 1 + Math.max(0, 1 - a / 0.18) * 1.6;
    const j = pop ? 0 : Math.max(0, 1 - a / 0.5) * 0.02, z = 1.15, s = z / 3;
    o.position.set(Math.sin(a * 90) * j * s, ((0.5 - (tx.y ?? 190) / 1080) * 1.72 + Math.cos(a * 77) * j) * s, -z); o.scale.setScalar(k * fit * s);
    o.rotation.set(-0.1 + Math.sin(a * 1.3) * 0.05, Math.sin(a * 0.9 + 0.5) * 0.16 + (pop ? 0 : Math.max(0, 1 - a / 0.3) * -0.7), 0);
  }
  const U = ov.material.uniforms, sc2 = sc.tint ? col(sc.tint).convertLinearToSRGB() : null;
  U.tint.value.set(sc2?.r || 0, sc2?.g || 0, sc2?.b || 0, sc2 ? (sc.tint_alpha ?? 0.2) * 0.8 : 0);
  const ft = t - (sc.flash_at || 0); U.flash.value = fx.includes('flash') && ft >= 0 && ft < 0.45 ? 0.9 * (1 - ft / 0.45) : 0;
  U.fade.value = Math.max(sc.fade_in ? clamp(1 - t / 0.6) : 0, sc.fade_out ? clamp((t - (dur - 0.8)) / 0.8) : 0);
  U.lines.value = fx.includes('speedlines') && S.sh.type !== 'close' ? Math.floor(t * 15) : -1;
  renderer.render(scene, cam);
}

/** Render frame f and POST the raw RGBA pixels (bottom row first) to `url`. */
window.frame = async (f, url) => {
  draw(f);
  const [w, h] = S.job.size; gl.readPixels(0, 0, w, h, gl.RGBA, gl.UNSIGNED_BYTE, buf);
  const r = await fetch(url, { method: 'POST', body: buf }); if (!r.ok) throw new Error('frame upload failed');
};
window.hideTitles = () => { S.titles.forEach(o => S.cam.remove(o)); S.titles = []; };
window.ready = true;
