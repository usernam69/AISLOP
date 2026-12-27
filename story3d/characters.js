// Rigged 3D cartoon characters: body, face, hair, outfits, poses and lip-sync. Height is about 1.8 units.
import * as T from 'three';
import { mat, mesh, ball, cyl, box, group, glow, extrude, clamp, lerp, smooth, col, rng } from './util.js';

const R = 0.335;                       // head radius
const UP = 0.225, FORE = 0.2;          // arm segment lengths
const THIGH = 0.24, SHIN = 0.22;

// ---- mouth: three ribbons (lips/inside, teeth, tongue) wrapped onto the head sphere ----------------------
const MN = 20;
function ribbon(color) {
  const g = new T.BufferGeometry(), idx = [];
  g.setAttribute('position', new T.BufferAttribute(new Float32Array((MN + 1) * 6), 3));
  g.setAttribute('normal', new T.BufferAttribute(new Float32Array((MN + 1) * 6), 3));
  for (let i = 0; i < MN; i++) { const a = i * 2; idx.push(a, a + 1, a + 2, a + 1, a + 3, a + 2); }
  g.setIndex(idx);
  const m = mesh(g, mat(color, { roughness: 0.5, side: T.DoubleSide }), 0, 0, 0, false, false);
  m.frustumCulled = false;
  return m;
}
function shapeRibbon(m, xa, top, bot, lift) {
  const p = m.geometry.attributes.position, n = m.geometry.attributes.normal, v = new T.Vector3();
  for (let i = 0; i <= MN; i++) {
    const s = -1 + 2 * i / MN;
    [top(s), bot(s)].forEach((y, k) => {
      const x = xa(s);
      v.set(x, y, Math.sqrt(Math.max(0.001, 1 - (x * x + y * y) / (R * R))) * R);
      p.setXYZ(i * 2 + k, v.x * lift, v.y * lift, v.z * lift);
      v.normalize(); n.setXYZ(i * 2 + k, v.x, v.y, v.z);
    });
  }
  p.needsUpdate = n.needsUpdate = true;
}

const FACES = {   // w: half width, smile: corner lift, open: resting opening, round: 0 = D shape, 1 = O shape
  neutral: { w: 0.075, smile: 0.008, open: 0, round: 0.5, lid: -0.55, brow: 0, tilt: 0, eye: 1, pupil: 1 },
  happy: { w: 0.115, smile: 0.05, open: 0.055, round: 0, lid: -0.6, brow: 0.02, tilt: -0.12, eye: 1.04, pupil: 1.12 },
  shocked: { w: 0.05, smile: -0.004, open: 0.085, round: 1, lid: -0.95, brow: 0.055, tilt: -0.18, eye: 1.2, pupil: 0.68 },
  sad: { w: 0.07, smile: -0.035, open: 0, round: 0.5, lid: -0.2, brow: 0.015, tilt: -0.5, eye: 1, pupil: 1.12 },
  angry: { w: 0.08, smile: -0.025, open: 0, round: 0.3, lid: -0.3, brow: -0.03, tilt: 0.5, eye: 1, pupil: 0.9 },
  smug: { w: 0.085, smile: 0.022, open: 0, round: 0.1, lid: -0.12, brow: 0.012, tilt: 0.1, eye: 1, pupil: 1, skew: 0.028 },
};

function buildHead(spec, M) {
  const head = group();
  head.add(ball(R, M.skin, 0, 0, 0, 1, 1, 1, 40));
  for (const s of [-1, 1]) head.add(ball(0.065, M.skin, s * R * 0.98, -0.02, -0.01, 0.55, 1, 0.8, 16));
  head.add(ball(0.034, M.nose, 0, -0.045, R + 0.004, 1, 0.85, 0.8, 16));

  const eyes = [];
  for (const s of [-1, 1]) {
    const dir = new T.Vector3(s * 0.128, 0.035, 0); dir.z = Math.sqrt(R * R - dir.x ** 2 - dir.y ** 2);
    const e = group(); e.position.copy(dir).multiplyScalar(0.955);
    e.quaternion.setFromUnitVectors(new T.Vector3(0, 0, 1), dir.clone().normalize().lerp(new T.Vector3(0, 0, 1), 0.45).normalize());
    const g = group(); g.scale.set(0.082, 0.1, 0.05); e.add(g);
    g.add(ball(1, M.white, 0, 0, 0, 1, 1, 1, 24));
    const pupil = group(ball(0.56, M.iris, 0, 0, 0, 1, 0.86, 0.5, 20), ball(0.36, M.black, 0, 0, 0.15, 1, 0.86, 0.5, 16), ball(0.13, M.shine, -0.17, 0.2, 0.33, 1, 0.8, 0.4, 10));
    g.add(pupil);
    const lid = mesh(new T.SphereGeometry(1.1, 24, 10, 0, Math.PI * 2, 0, Math.PI / 2), M.lid, 0, 0, 0, false, true);
    g.add(lid);
    const brow = mesh(new T.CapsuleGeometry(0.0165, 0.105, 4, 10), M.hair, 0, 0, 0, false, false);
    brow.rotation.z = Math.PI / 2;
    const bg = group(brow); head.add(bg);
    head.add(e);
    eyes.push({ s, g, pupil, lid, brow: bg });
  }
  const mouth = [ribbon('#5a1220'), ribbon('#fff8f0'), ribbon('#e8606c')];
  const mg = group(...mouth); mg.rotation.x = 0.43; head.add(mg);

  // ---- hair ----
  const h = M.hair, hair = group(); head.add(hair);
  const cap = (r, theta, tilt) => { const m = mesh(new T.SphereGeometry(r, 36, 20, 0, Math.PI * 2, 0, theta), h); m.rotation.x = tilt; hair.add(m); return m; };
  const kind = spec.hair || 'spiky';
  const lock = (dir, len, wid, bend = 0) => {
    const c = mesh(new T.ConeGeometry(wid, len, 10), h);
    const d = new T.Vector3(...dir).normalize();
    c.position.copy(d).multiplyScalar(R + len * 0.36);
    c.quaternion.setFromUnitVectors(new T.Vector3(0, 1, 0), d.clone().add(new T.Vector3(0, bend, 0)).normalize());
    hair.add(c);
  };
  if (kind === 'spiky') {
    cap(R * 1.05, 1.52, -0.5);
    const r = rng(7);
    [[0, 1, 0.2, 0.3], [0, 1, -0.35, 0.3]].forEach(a => lock(a, a[3], 0.13));
    for (let i = 0; i < 9; i++) { const a = i / 9 * Math.PI * 2; lock([Math.sin(a) * 0.75, 0.75, Math.cos(a) * 0.6 - 0.08], 0.27 + r(0, 0.07), 0.115, 0.15); }
    for (let i = 0; i < 9; i++) { const a = Math.PI / 2 + i / 8 * Math.PI; lock([Math.sin(a), 0.2 + r(-0.08, 0.08), Math.cos(a) - 0.12], 0.22, 0.11, 0.1); }
    for (let i = 0; i < 5; i++) { const x = (i - 2) * 0.17; const c = mesh(new T.ConeGeometry(0.062, 0.18, 10), h, x, 0.265 - Math.abs(i - 2) * 0.03, R * 0.8 - Math.abs(i - 2) * 0.045); c.rotation.set(2.5, 0, (i - 2) * -0.16 + 0.12); hair.add(c); }
  } else if (kind === 'bob') {
    cap(R * 1.1, 1.62, -0.42);
    hair.add(ball(R, h, 0, -0.03, -0.14, 1.12, 1.02, 0.86, 30));
    for (const s of [-1, 1]) hair.add(ball(0.13, h, s * 0.325, -0.1, -0.03, 0.5, 1.5, 0.9, 20));
    for (const [x, y, z, a, w] of [[0.1, 0.225, 0.2, -0.32, 1.35], [-0.17, 0.215, 0.18, 0.55, 0.85]]) { const b = ball(0.15, h, x, y, z, w, 0.5, 0.72, 22); b.rotation.z = a; hair.add(b); }
    if (spec.clip !== null) hair.add(ball(0.035, mat(spec.clip || '#ffd23f', { roughness: 0.3 }), 0.24, 0.2, 0.2, 1, 1, 0.6, 14));
  } else if (kind === 'long') {
    cap(R * 1.09, 1.58, -0.46);
    hair.add(ball(0.33, h, 0, -0.17, -0.13, 1.02, 1.45, 0.62, 30));
    for (const s of [-1, 1]) hair.add(ball(0.1, h, s * 0.315, -0.17, 0.05, 0.6, 2.5, 0.8, 20));
    for (const s of [-1, 1]) { const b = ball(0.17, h, s * 0.13, 0.225, 0.175, 1.05, 0.5, 0.65, 20); b.rotation.z = -s * 0.5; hair.add(b); }
  } else if (kind === 'mohawk') {
    for (let i = 0; i < 8; i++) { const a = -0.75 + i * 0.32; lock([0, Math.cos(a), -Math.sin(a)], 0.3, 0.09); }
  } else if (kind === 'cap') {
    const c = mat(spec.cap_color || spec.shirt, { roughness: 0.7 });
    const m = cap(R * 1.09, 1.45, -0.18); m.material = c;
    const brim = ball(0.24, c, 0, 0.12, 0.36, 1, 0.1, 0.9, 24); brim.rotation.x = 0.12; hair.add(brim);
    hair.add(ball(0.3, h, 0, -0.03, -0.09, 1.05, 0.85, 0.9, 24));
  } else {                              // bald: just a stubble ring
    const s = mesh(new T.SphereGeometry(R * 1.012, 32, 12, 0, Math.PI * 2, 1.25, 0.75), mat(col(spec.skin).lerp(col('#3a3a40'), 0.35).getStyle(), { roughness: 0.9 }), 0, 0, -0.012);
    s.rotation.x = -0.35; hair.add(s);
  }

  // ---- accessories ----
  const acc = [].concat(spec.accessory || []);
  if (acc.includes('glasses')) {
    const g = mat('#15151d', { roughness: 0.25 });
    for (const s of [-1, 1]) {
      const t = mesh(new T.TorusGeometry(0.106, 0.0125, 10, 32), g, s * 0.13, 0.035, R + 0.018, true, false); t.rotation.y = s * 0.2; head.add(t);
      const a = new T.Vector3(s * 0.232, 0.05, R - 0.005), b = new T.Vector3(s * (R + 0.012), 0.03, 0), arm = cyl(0.01, 0.01, a.distanceTo(b), g, 0, 0, 0, 6);
      arm.position.copy(a).add(b).multiplyScalar(0.5); arm.quaternion.setFromUnitVectors(new T.Vector3(0, 1, 0), b.clone().sub(a).normalize()); head.add(arm);
    }
    const b = cyl(0.01, 0.01, 0.05, g, 0, 0.05, R + 0.03, 6); b.rotation.z = Math.PI / 2; head.add(b);
  }
  if (acc.includes('crown')) {
    const g = mat('#ffc933', { metalness: 0.6, roughness: 0.3, glow: 0.15 });
    head.add(mesh(new T.CylinderGeometry(0.21, 0.19, 0.1, 24, 1, true), Object.assign(g, { side: T.DoubleSide }), 0, R + 0.06, 0));
    for (let i = 0; i < 6; i++) { const a = i / 6 * Math.PI * 2; head.add(mesh(new T.ConeGeometry(0.05, 0.13, 8), g, Math.sin(a) * 0.2, R + 0.16, Math.cos(a) * 0.2)); }
  }
  if (spec.outfit === 'uniform') {     // officer's cap
    const c = mat(spec.shirt, { roughness: 0.8 }), k = mat('#14161c', { roughness: 0.25 });
    head.add(cyl(R * 1.18, R * 0.99, 0.13, c, 0, 0.3, -0.03, 32), cyl(R * 0.985, R * 0.985, 0.075, k, 0, 0.215, -0.02, 32));
    const v = ball(0.23, k, 0, 0.185, 0.27, 1, 0.1, 0.65, 24); v.rotation.x = 0.35; head.add(v);
    head.add(ball(0.045, mat('#ffcf3d', { metalness: 0.5, roughness: 0.3 }), 0, 0.29, R * 1.03, 1, 1, 0.5, 14));
  }
  return { head, eyes, mouth };
}

function buildArm(s, M, spec) {
  const sh = group(); sh.position.set(s * 0.178, 0.905, 0);
  const sleeve = spec.outfit ? M.outer : M.shirt;
  sh.add(ball(0.078, sleeve, 0, 0, 0, 1, 1, 1, 18));
  const up = mesh(new T.CapsuleGeometry(0.058, UP, 6, 14), spec.outfit ? sleeve : M.skin, 0, -UP / 2, 0); sh.add(up);
  if (!spec.outfit) sh.add(cyl(0.077, 0.085, 0.13, sleeve, 0, -0.06, 0, 18));
  const el = group(); el.position.y = -UP; sh.add(el);
  el.add(mesh(new T.CapsuleGeometry(spec.outfit ? 0.056 : 0.05, FORE - 0.02, 6, 14), spec.outfit ? sleeve : M.skin, 0, -FORE / 2, 0));
  const hand = group(); hand.position.y = -FORE - 0.05; el.add(hand);
  hand.add(ball(0.066, M.skin, 0, 0, 0, 0.8, 1, 0.95, 18));
  const fingers = group(); hand.add(fingers);
  for (let i = 0; i < 3; i++) fingers.add(mesh(new T.CapsuleGeometry(0.021, 0.04, 4, 8), M.skin, 0, -0.065, (i - 1) * 0.038));
  const thumb = mesh(new T.CapsuleGeometry(0.02, 0.035, 4, 8), M.skin, 0, -0.02, 0.066); thumb.rotation.x = -0.8; hand.add(thumb);
  const index = mesh(new T.CapsuleGeometry(0.021, 0.095, 4, 8), M.skin, 0, -0.095, 0.022); index.visible = false; hand.add(index);
  return { s, sh, el, fingers, index };
}

function buildLeg(s, M) {
  const hip = group(); hip.position.set(s * 0.088, 0.5, 0);
  hip.add(mesh(new T.CapsuleGeometry(0.083, THIGH - 0.04, 6, 16), M.pants, 0, -THIGH / 2, 0));
  const knee = group(); knee.position.y = -THIGH; hip.add(knee);
  knee.add(mesh(new T.CapsuleGeometry(0.073, SHIN - 0.06, 6, 16), M.pants, 0, -SHIN / 2 + 0.02, 0));
  const foot = group(); foot.position.y = -SHIN; knee.add(foot);
  foot.add(ball(0.095, M.shoe, 0, 0.012, 0.045, 0.85, 0.62, 1.4, 20), ball(0.097, M.sole, 0, -0.018, 0.045, 0.88, 0.25, 1.42, 20));
  return { s, hip, knee, foot };
}

export function buildCharacter(spec, ch) {
  const fx = ch.fx || [], over = {};
  const mk = (c, o = {}) => {
    if (fx.includes('stone')) return mat(col(c).lerp(col('#8d8f96'), 0.88).getStyle(), { roughness: 0.95, flatShading: true });
    if (fx.includes('steel')) return mat(col(c).lerp(col('#b9c4d2'), 0.85).getStyle(), { roughness: 0.22, metalness: 0.75 });
    if (fx.includes('ghost')) return mat(col(c).lerp(col('#a8dcff'), 0.5).getStyle(), { ...o, transparent: true, opacity: 0.45, glow: 0.25 });
    return mat(c, o);
  };
  const skin = col(spec.skin || '#f2c9a0');
  const outer = spec.outfit === 'coat' ? (spec.coat_color || '#f4f6fb') : spec.outfit ? spec.shirt : spec.shirt;
  const M = {
    skin: mk(skin.getStyle(), { roughness: 0.55 }), nose: mk(skin.clone().lerp(col('#e0604a'), 0.18).getStyle(), { roughness: 0.5 }),
    lid: mk(skin.clone().multiplyScalar(0.86).getStyle()), hair: mk(spec.hair_color || '#2b2b3a', { roughness: 0.48 }),
    shirt: mk(spec.shirt || '#3b82f6', { roughness: 0.75 }), outer: mk(outer || '#3b82f6', { roughness: 0.75 }), pants: mk(spec.pants || '#1f2937', { roughness: 0.8 }),
    shoe: mk(spec.shoes || (spec.outfit === 'uniform' ? '#15161b' : '#e5484d'), { roughness: 0.4 }), sole: mk('#f3f1ea'),
    white: mat('#ffffff', { roughness: 0.25 }), black: mat('#0b0b12', { roughness: 0.15 }), iris: mat(spec.eyes || '#5b3a22', { roughness: 0.3 }),
    shine: new T.MeshBasicMaterial({ color: 0xffffff }),
  };
  const root = group(), body = group(), torso = group();
  root.add(body);
  const legs = [-1, 1].map(s => buildLeg(s, M)); legs.forEach(l => body.add(l.hip));
  body.add(torso);
  const prof = [[0.001, 0.4], [0.12, 0.405], [0.168, 0.45], [0.172, 0.55], [0.168, 0.68], [0.185, 0.82], [0.178, 0.9], [0.13, 0.965], [0.07, 0.995], [0.001, 1.0]].map(p => new T.Vector2(...p));
  const lathe = (pts, m) => { const g = mesh(new T.LatheGeometry(new T.SplineCurve(pts).getPoints(36), 32), m); g.scale.z = 0.82; return g; };
  torso.add(lathe(prof, spec.outfit === 'coat' ? M.shirt : M.outer));
  torso.add(ball(0.166, M.pants, 0, 0.445, 0, 1.0, 0.5, 0.82, 24));
  torso.add(cyl(0.062, 0.07, 0.12, M.skin, 0, 1.0, 0, 16));
  if (spec.outfit === 'coat') {
    const g = new T.LatheGeometry(new T.SplineCurve([[0.235, 0.27], [0.215, 0.45], [0.19, 0.62], [0.2, 0.82], [0.19, 0.91], [0.135, 0.975], [0.085, 1.0]].map(p => new T.Vector2(...p))).getPoints(24), 32, 0.28, Math.PI * 2 - 0.56);
    M.outer.side = T.DoubleSide;
    const c = mesh(g, M.outer); c.scale.z = 0.88; torso.add(c);
    for (const s of [-1, 1]) torso.add(box(0.085, 0.012, 0.02, mat('#c3cad8'), s * 0.13, 0.55, 0.142));
    torso.add(box(0.05, 0.07, 0.012, mat('#4aa8ff', { glow: 0.2 }), 0.105, 0.78, 0.152));
  } else if (spec.outfit === 'uniform') {
    const gold = mat('#ffcf3d', { metalness: 0.5, roughness: 0.3 });
    const belt = cyl(0.178, 0.178, 0.05, mat('#17181d', { roughness: 0.35 }), 0, 0.6, 0, 32); belt.scale.z = 0.84; torso.add(belt, box(0.06, 0.05, 0.02, gold, 0, 0.6, 0.15));
    for (const s of [-1, 1]) torso.add(box(0.12, 0.025, 0.11, gold, s * 0.165, 0.972, 0));
    for (let i = 0; i < 4; i++) torso.add(box(0.034, 0.022, 0.012, mat(['#e5484d', '#3b82f6', '#22c55e', '#facc15'][i]), 0.07 + (i % 2) * 0.037, 0.83 - (i >> 1) * 0.027, 0.152));
    for (let i = 0; i < 3; i++) torso.add(ball(0.013, gold, 0, 0.7 + i * 0.075, 0.148, 1, 1, 0.6, 10));
  } else {
    const c = mesh(new T.TorusGeometry(0.082, 0.02, 10, 24), M.shirt, 0, 0.985, 0); c.rotation.x = Math.PI / 2; torso.add(c);
  }
  if (spec.emblem) { const e = mesh(new T.OctahedronGeometry(0.055), mat(spec.emblem, { roughness: 0.3, glow: 0.2 }), spec.outfit ? -0.085 : 0, 0.8, 0.152); e.scale.z = 0.35; torso.add(e); }
  let cape;
  if ([].concat(spec.accessory || []).includes('cape')) {
    cape = mesh(new T.PlaneGeometry(0.62, 0.85, 8, 10), mat(spec.cape_color || '#dc2626', { side: T.DoubleSide, roughness: 0.7 })); cape.position.set(0, 0.55, -0.2); torso.add(cape);
    cape.userData.base = cape.geometry.attributes.position.array.slice();
  }
  const arms = [-1, 1].map(s => buildArm(s, M, spec)); arms.forEach(a => torso.add(a.sh));
  const neck = group(); neck.position.y = 1.015; torso.add(neck);
  const H = buildHead(spec, M); H.head.position.y = 0.305; neck.add(H.head);
  let aura;
  if (ch.aura) { aura = group(glow(ch.aura, 3.4, 0.6)); aura.children[0].position.set(0, 0.95, -0.35); root.add(aura); }
  let label;
  if (ch.label) {
    const c = document.createElement('canvas'); c.width = 512; c.height = 96; const g = c.getContext('2d');
    g.font = 'bold 60px sans-serif'; g.textAlign = 'center'; g.textBaseline = 'middle'; g.lineWidth = 12; g.strokeStyle = '#12101e'; g.fillStyle = '#fff'; g.lineJoin = 'round';
    g.strokeText(ch.label, 256, 48); g.fillText(ch.label, 256, 48);
    const t = new T.CanvasTexture(c); t.colorSpace = T.SRGBColorSpace;
    label = new T.Sprite(new T.SpriteMaterial({ map: t, transparent: true, toneMapped: false })); label.scale.set(1.3, 0.244, 1); label.position.y = 2.08; root.add(label);
  }
  return { spec, ch, root, body, torso, neck, legs, arms, cape, aura, ...H, seed: [...ch.id].reduce((a, c) => a * 31 + c.charCodeAt(0), 7) % 997 };
}

// ---- poses: arms = [swing forward, raise sideways, elbow forward, elbow inward] per side; legs = [hip, knee, spread] ----
const sin = Math.sin, TAU = Math.PI * 2;
function pose(name, t, k) {
  const b = sin(t * 2.4 + k), P = { L: [0.05, 0.2 + b * 0.02, -0.25, 0], R: [0.05, 0.2 - b * 0.02, -0.25, 0], l: [0, 0, 0.05], r: [0, 0, 0.05], y: 0, lean: 0, roll: 0, twist: 0, nod: 0, tilt: b * 0.03, spin: 0 };
  const w = t * TAU;
  switch (name) {
    case 'walk': case 'run': {
      const run = name === 'run', a = w * (run ? 2.3 : 1.25), s = sin(a), A = run ? 0.95 : 0.5;
      P.l = [-s * A, Math.max(0, -Math.cos(a)) * (run ? 1.5 : 0.8) + 0.08, 0.02]; P.r = [s * A, Math.max(0, Math.cos(a)) * (run ? 1.5 : 0.8) + 0.08, 0.02];
      P.L = [s * A * 0.9, 0.16, run ? -1.5 : -0.4, 0]; P.R = [-s * A * 0.9, 0.16, run ? -1.5 : -0.4, 0];
      P.y = Math.abs(Math.cos(a)) * (run ? 0.09 : 0.03) - 0.02; P.lean = run ? 0.25 : 0.05; P.twist = s * 0.1; break;
    }
    case 'jump': { const j = Math.abs(sin(t * 4)); P.y = j * 0.45; P.L = P.R = [0, 1.2 + j, 0, 0.3]; P.l = [-0.5 * j, 0.9 * j, 0.1]; P.r = [-0.2 * j, 0.7 * j, 0.1]; break; }
    case 'point': P.aim = true; P.L = [0.1, 0.42, -0.5, -1.0]; P.twist = b * 0.03; break;
    case 'shock': { const j = Math.exp(-t * 5) * sin(t * 26) * 0.05, q = sin(t * 17) * 0.012; P.L = P.R = [-0.3, 1.85 + q, -0.2, 1.05 + q]; P.lean = -0.09 + j; P.y = Math.max(0, 0.14 * sin(clamp(t / 0.35) * Math.PI)); P.l = [0, 0, 0.14]; P.r = [0, 0, 0.14]; P.tilt = q; break; }
    case 'fall': P.y = 0.55 + sin(t * 2) * 0.08; P.spin = -0.9 + sin(t * 1.3) * 0.35; P.L = [sin(w * 1.2) * 0.8, 1.7, 0, 0.4]; P.R = [-sin(w * 1.2) * 0.8, 1.7, 0, 0.4]; P.l = [-0.7 + sin(w) * 0.3, 0.6, 0.15]; P.r = [-0.3 - sin(w) * 0.3, 0.8, 0.15]; break;
    case 'float': P.y = 0.42 + sin(t * 1.8) * 0.07; P.L = P.R = [0, 1.05 + sin(t * 1.8) * 0.15, -0.2, 0.15]; P.l = [0.15 + b * 0.1, 0.4, 0.08]; P.r = [-0.2 - b * 0.1, 0.7, 0.08]; P.lean = 0.08; P.roll = sin(t * 1.1) * 0.06; break;
    case 'flex': P.L = P.R = [-0.1, 1.5 + b * 0.05, 0, 1.38 + sin(t * 7) * 0.08]; P.l = P.r = [0, 0, 0.14]; P.lean = -0.06; break;
    case 'cheer': { const j = Math.abs(sin(t * 5.2)); P.y = j * 0.13; const q = sin(t * 10.4) * 0.12; P.L = [-0.1, 2.15 + q, 0, 0.3]; P.R = [-0.1, 2.15 - q, 0, 0.3]; P.l = [-0.25 * j, 0.45 * j, 0.09]; P.r = [-0.1 * j, 0.3 * j, 0.09]; P.lean = -0.05; P.tilt = sin(t * 5.2) * 0.07; break; }
    case 'sad': P.L = P.R = [-0.12, 0.09, -0.12, 0]; P.lean = 0.14; P.nod = 0.3 + b * 0.03; P.l = P.r = [0, 0, 0.02]; break;
    case 'dance': { const s = sin(t * 7), c = Math.cos(t * 7); P.L = [-0.3, 1.3 + s * 0.8, 0, 0.9]; P.R = [-0.3, 1.3 - s * 0.8, 0, 0.9]; P.roll = s * 0.1; P.twist = c * 0.3; P.y = Math.abs(s) * 0.07; P.l = [Math.max(0, s) * -0.6, Math.max(0, s) * 0.9, 0.08]; P.r = [Math.max(0, -s) * -0.6, Math.max(0, -s) * 0.9, 0.08]; P.tilt = s * 0.13; break; }
    case 'punch': { const q = Math.max(0, sin(t * 6)) ** 0.6; P.R = [-0.5 - q * 1.05, 0.25 - q * 0.15, -1.9 * (1 - q), 0]; P.L = [-0.6, 0.25, -1.9, 0]; P.twist = 0.15 - q * 0.45; P.lean = 0.12; P.l = [-0.35, 0.3, 0.06]; P.r = [0.3, 0.1, 0.06]; break; }
    case 'sit': P.y = -0.14; P.l = P.r = [-1.5, 1.45, 0.1]; P.L = P.R = [-0.45, 0.15, -0.5, 0]; break;
  }
  return P;
}

/** Update the rig for time t. env = {mouth 0..2 (smoothed), talking, lookAt: Vector3|null, camPos, u} */
export function animate(c, t, env) {
  const { ch } = c, moving = 'to_x' in ch;
  const name = ch.pose || (moving ? 'walk' : 'idle'), P = pose(name, t, c.seed);
  const talk = env.talking ? 1 : 0;
  // placement
  let x = ch.x ?? 0.5; if (moving) x = lerp(x, ch.to_x, smooth(env.u));
  let s = (ch.scale ?? 1.2) / 1.2; if ((ch.fx || []).includes('big')) s *= 1.6;
  if (ch.enter === 'pop') s *= t < 0.38 ? Math.max(0.02, smooth(t / 0.24) * 1.14 - 0.14 * smooth((t - 0.24) / 0.14)) : 1;
  const drop = ch.enter === 'drop' && t < 0.35 ? (1 - smooth(t / 0.35) ** 1.5) * 3.4 : 0;
  const squash = ch.enter === 'drop' && t >= 0.35 ? Math.exp(-(t - 0.35) * 9) * Math.cos((t - 0.35) * 24) * 0.22 : 0;
  c.root.position.set((x - 0.5) * 5, drop + (ch.lift || 0), ch.z || 0);
  c.root.scale.set(s * (1 + squash * 0.5), s * (1 - squash), s * (1 + squash * 0.5));
  // heading: walk direction, otherwise partly towards what they are looking at
  const head = new T.Vector3(c.root.position.x, 1.35 * s + drop, c.root.position.z);
  const toCam = env.camPos.clone().sub(head), camYaw = Math.atan2(toCam.x, toCam.z);
  let lookYaw = camYaw, lookPitch = 0;
  if (env.lookAt) {
    const d = env.lookAt.clone().sub(head); lookYaw = Math.atan2(d.x, Math.max(0.55, d.z + 0.9)); lookPitch = clamp(Math.atan2(d.y, Math.hypot(d.x, d.z) + 0.6), -0.35, 0.4);
    const cam = talk && !env.toTarget ? 0.55 : 0.12 + 0.3 * smooth(Math.sin(t * 0.9 + c.seed) * 2 - 0.6);      // glance back at the viewer now and then
    lookYaw = lerp(lookYaw, camYaw, cam); lookPitch *= 1 - cam;
  }
  let yaw = clamp(lookYaw * 0.42, -0.6, 0.6);
  if (moving && (name === 'walk' || name === 'run')) yaw = Math.sign(ch.to_x - (ch.x ?? 0.5)) * 1.0;
  if (ch.flip) yaw = -yaw;
  c.root.rotation.set(0, yaw, 0);
  if (ch.rot) c.root.rotation.z = ch.rot * Math.PI / 180;
  c.body.position.y = P.y; c.body.rotation.set(P.spin, 0, P.roll);
  if (P.spin) c.body.position.z = 0.3;
  const breathe = 1 + sin(t * 2.4 + c.seed) * 0.008;
  c.torso.scale.set(breathe, 1, breathe);
  c.torso.rotation.set(P.lean, P.twist, 0); c.torso.position.set(0, 0, -P.lean * 0.5);
  // limbs
  const g1 = sin(t * 5.1 + c.seed) * 0.5 + 0.5, g2 = sin(t * 3.7 + c.seed * 2) * 0.5 + 0.5;
  c.arms.forEach((a, i) => {
    let A = i ? P.R : P.L;
    if (talk && (name === 'idle' || name === 'sit')) A = i ? [-0.35 - g1 * 0.25, 0.3, -1.25 - g1 * 0.4, 0.25] : [-0.2 - g2 * 0.2, 0.28, -0.8 - g2 * 0.5, 0.2];
    a.sh.quaternion.setFromEuler(new T.Euler(A[0], 0, a.s * A[1]));
    a.el.rotation.set(A[2], 0, a.s * A[3]);
    a.index.visible = false; a.fingers.visible = true;
  });
  if (P.aim) {                                   // point the nearer arm at the target
    const target = env.pointAt || new T.Vector3(c.root.position.x + 2, 1.5, 1);
    const side = target.x >= c.root.position.x ? 1 : -1, a = c.arms.find(q => q.s === side), o = c.arms.find(q => q.s !== side);
    const local = target.clone().sub(c.root.position).divideScalar(s).applyAxisAngle(new T.Vector3(0, 1, 0), -yaw).sub(a.sh.position); local.z = Math.max(local.z, 0.25) + 0.25; local.x = side * Math.max(local.x * side, 0.75);   // never across their own face
    a.sh.quaternion.setFromUnitVectors(new T.Vector3(0, -1, 0), local.normalize());
    a.el.rotation.set(-0.12 + sin(t * 5) * 0.05, 0, 0); a.index.visible = true; a.fingers.visible = false;
    o.sh.quaternion.setFromEuler(new T.Euler(0.15, 0, o.s * 0.75)); o.el.rotation.set(-0.5, 0, -o.s * 1.75);   // hand on hip
  }
  c.legs.forEach((l, i) => { const A = i ? P.r : P.l; l.hip.rotation.set(A[0], 0, l.s * A[2]); l.knee.rotation.x = A[1]; l.foot.rotation.x = -(A[0] + A[1]) * 0.45; });
  // head and face
  const F = FACES[ch.emotion] || FACES.neutral, m = env.mouth;
  c.neck.rotation.set(P.nod - lookPitch * 0.8 - P.lean * 0.6 + talk * sin(t * 6.3) * 0.035, clamp(lookYaw - yaw, -0.85, 0.85) * 0.75 - P.twist, P.tilt + talk * sin(t * 3.1) * 0.04);
  const bt = (t + c.seed * 0.37) % 3.3, blink = bt < 0.16 ? sin(bt / 0.16 * Math.PI) : 0;
  const px = clamp((lookYaw - yaw - c.neck.rotation.y - P.twist) * 0.9, -0.34, 0.34), py = clamp(lookPitch * 0.6, -0.25, 0.25);
  for (const e of c.eyes) {
    const k = F.eye; e.g.scale.set(0.082 * k, 0.1 * k, 0.05);
    e.pupil.scale.setScalar(F.pupil); e.pupil.position.set(px, py - (ch.emotion === 'sad' ? 0.12 : 0), Math.sqrt(1 - px * px - py * py) * 0.86);
    e.lid.rotation.x = lerp(F.lid, 1.45, blink);
    const by = 0.165 + F.brow + (k - 1) * 0.1 + talk * 0.01 * sin(t * 4.3), bx = e.s * 0.13;
    e.brow.position.set(bx, by, Math.sqrt(Math.max(0.01, R * R - bx * bx - by * by)) + 0.012);
    e.brow.rotation.set(-0.35, e.s * 0.35, e.s * F.tilt + (ch.emotion === 'smug' ? e.s > 0 ? 0.28 : -0.05 : 0));
  }
  const open = F.open * (env.speaker ? 0.25 : 1) + m * (0.036 + F.round * 0.012), wd = F.w * (1 - m * 0.05), sk = F.skew || 0;
  const edge = q => q * q * F.smile + q * sk, arch = q => Math.sqrt(Math.max(0, 1 - q * q));
  const cx = q => q * wd + sk * 0.7, top = q => edge(q) + 0.007 * arch(q) ** 0.5 + open * 0.45 * F.round * arch(q), bot = q => edge(q) - 0.007 * arch(q) ** 0.5 - open * arch(q);
  shapeRibbon(c.mouth[0], cx, top, bot, 1.004);
  c.mouth[1].visible = c.mouth[2].visible = open > 0.02;
  if (open > 0.02) {
    shapeRibbon(c.mouth[1], q => cx(q * 0.86), q => top(q * 0.86) - 0.004, q => Math.max(top(q * 0.86) - 0.004 - 0.022 * arch(q) ** 0.5, bot(q * 0.86)), 1.008);
    shapeRibbon(c.mouth[2], q => cx(q * 0.6), q => bot(q * 0.6) + Math.min(open * 0.42, 0.03) * arch(q) + 0.003, q => bot(q * 0.6) + 0.004, 1.007);
  }
  if (c.cape) {
    const p = c.cape.geometry.attributes.position, B = c.cape.userData.base;
    for (let i = 0; i < p.count; i++) { const v = 0.5 - B[i * 3 + 1] / 0.85; p.setZ(i, -v * v * 0.25 + sin(t * 5 - v * 5 + B[i * 3] * 6) * 0.05 * v); p.setX(i, B[i * 3] * (0.55 + v * 0.75)); }
    p.needsUpdate = true; c.cape.geometry.computeVertexNormals();
  }
  if (c.aura) c.aura.scale.setScalar(1 + 0.08 * sin(t * 6));
}
