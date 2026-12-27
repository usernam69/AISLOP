// 3D props. Every builder returns a Group about 1 unit across, with optional userData.tick(t).
import * as T from 'three';
import { TextGeometry } from 'three/addons/geometries/TextGeometry.js';
import { mat, mesh, ball, cyl, box, group, glow, extrude, col, canvasTex, rng } from './util.js';

const NOISE = `
float h2(vec2 p){return fract(sin(dot(p,vec2(127.1,311.7)))*43758.5453);}
float vn(vec2 p){vec2 i=floor(p),f=fract(p);f=f*f*(3.-2.*f);return mix(mix(h2(i),h2(i+vec2(1,0)),f.x),mix(h2(i+vec2(0,1)),h2(i+vec2(1,1)),f.x),f.y);}`;
const VERT = `varying vec2 vP; void main(){vP=position.xy; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}`;

function blackhole() {
  const g = group(), R = 0.33, uni = { t: { value: 0 } };
  const core = ball(R, new T.MeshBasicMaterial({ color: 0x000000 }), 0, 0, 0, 1, 1, 1, 40); core.receiveShadow = false; g.add(core);
  // accretion disk: swirling streaks, faster near the centre
  const disk = new T.Mesh(new T.RingGeometry(R * 1.18, R * 2.75, 96, 1), new T.ShaderMaterial({
    uniforms: uni, vertexShader: VERT, transparent: true, side: T.DoubleSide, depthWrite: false,
    fragmentShader: `varying vec2 vP; uniform float t; ${NOISE}
      void main(){ float r=length(vP)/${R.toFixed(3)}, a=atan(vP.y,vP.x); float k=clamp((r-1.18)/1.57,0.,1.);
      float sp=a+t*2.6/pow(r,1.2)+r*1.6; vec2 q=vec2(cos(sp),sin(sp));
      float n=vn(q*3.+r*5.)*.55+vn(q*7.+r*11.)*.45; float streak=.55+.45*sin(r*17.+n*5.+a);
      vec3 c=mix(vec3(1.,.95,.75),vec3(1.,.55,.12),smoothstep(0.,.3,k)); c=mix(c,vec3(1.,.2,.5),smoothstep(.3,.62,k)); c=mix(c,vec3(.5,.22,1.),smoothstep(.62,1.,k));
      float al=smoothstep(0.,.06,k)*(1.-smoothstep(.55,1.,k))*(.45+.75*n*streak+.4*(1.-k));
      gl_FragColor=vec4(c*(1.+.35*(1.-k)),clamp(al,0.,1.)); }`,
  }));
  disk.renderOrder = 3;
  const tilt = group(disk); disk.rotation.x = -Math.PI / 2; tilt.rotation.set(0.3, 0, 0.2); g.add(tilt);
  // bent light: a bright ring hugging the silhouette, always facing the camera
  const halo = new T.Mesh(new T.PlaneGeometry(R * 6, R * 6), new T.ShaderMaterial({
    uniforms: uni, vertexShader: VERT, transparent: true, depthWrite: false,
    fragmentShader: `varying vec2 vP; uniform float t; ${NOISE}
      void main(){ float r=length(vP)/${R.toFixed(3)}, a=atan(vP.y,vP.x); float n=vn(vec2(cos(a+t*.8),sin(a+t*.8))*4.);
      float ring=exp(-pow((r-1.06)*16.,2.)); float arc=exp(-pow((r-1.24-.05*n)*7.,2.))*(.55+.45*n); float outer=exp(-max(r-1.,0.)*2.3)*.5*step(.98,r);
      vec3 c=vec3(1.,.96,.85)*ring+vec3(1.,.6,.2)*arc+vec3(.62,.32,1.)*outer; float al=clamp(ring+arc*.85+outer,0.,1.)*(1.-smoothstep(2.4,3.,r));
      gl_FragColor=vec4(c/max(al,.001)*min(1.,al*1.1),al); }`,
  }));
  halo.renderOrder = 2; halo.position.z = 0.01; g.add(halo);
  // little rocks and sparks in orbit
  const bits = group(), r = rng(3); tilt.add(bits);
  for (let i = 0; i < 14; i++) { const b = mesh(new T.IcosahedronGeometry(r(0.008, 0.02), 0), mat(i % 3 ? '#ffc37a' : '#c9a0ff', { glow: 0.9 }), 0, 0, 0, false, false); b.userData = { d: r(1.5, 3.1) * R, p: r(0, 6.28), y: r(-0.05, 0.05) }; bits.add(b); }
  g.userData.tick = (t, cam) => {
    uni.t.value = t + 10;
    halo.quaternion.copy(g.getWorldQuaternion(new T.Quaternion()).invert()).multiply(cam.quaternion);
    tilt.rotation.z = 0.2 + Math.sin(t * 0.7) * 0.07;
    core.scale.setScalar(1 + Math.sin(t * 2.2) * 0.012);
    for (const b of bits.children) { const u = b.userData, a = u.p + t * 1.5 / (u.d / R) ** 1.2; b.position.set(Math.cos(a) * u.d, u.y, -Math.sin(a) * u.d); }
  };
  g.userData.light = '#ff9a5a';
  return g;
}

const starShape = (n, ro, ri) => { const s = new T.Shape(); for (let i = 0; i < n * 2; i++) { const a = Math.PI / 2 + i * Math.PI / n, r = i % 2 ? ri : ro; s[i ? 'lineTo' : 'moveTo'](Math.cos(a) * r, Math.sin(a) * r); } s.closePath(); return s; };
const poly = pts => { const s = new T.Shape(); pts.forEach((p, i) => s[i ? 'lineTo' : 'moveTo'](...p)); s.closePath(); return s; };

function glyph(font, ch, color) {
  const g = new TextGeometry(ch, { font, size: 0.75, depth: 0.16, curveSegments: 10, bevelEnabled: true, bevelThickness: 0.04, bevelSize: 0.035, bevelSegments: 4 }); g.center();
  return group(mesh(g, mat(color, { roughness: 0.35, glow: 0.25 })));
}

const B = {
  blackhole,
  star: c => group(extrude(starShape(5, 0.4, 0.19), 0.1, mat(c || '#ffd23f', { roughness: 0.3, metalness: 0.15, glow: 0.35 }), 0.05)),
  bolt: c => group(extrude(poly([[0.1, 0.48], [-0.26, -0.06], [-0.03, -0.06], [-0.12, -0.48], [0.27, 0.12], [0.04, 0.12], [0.24, 0.48]]), 0.1, mat(c || '#ffd91f', { roughness: 0.3, glow: 0.5 }), 0.035)),
  heart: c => { const s = new T.Shape(); s.moveTo(0, -0.38); s.bezierCurveTo(-0.62, 0.02, -0.42, 0.42, -0.2, 0.4); s.bezierCurveTo(-0.08, 0.39, 0, 0.3, 0, 0.2); s.bezierCurveTo(0, 0.3, 0.08, 0.39, 0.2, 0.4); s.bezierCurveTo(0.42, 0.42, 0.62, 0.02, 0, -0.38);
    const g = group(extrude(s, 0.1, mat(c || '#ff3b5c', { roughness: 0.22, glow: 0.15 }), 0.08)); g.userData.tick = t => g.children[0].scale.setScalar(1 + Math.max(0, Math.sin(t * 7)) ** 3 * 0.12); return g; },
  skull: c => { const m = mat(c || '#f1ead8', { roughness: 0.5 }), k = mat('#15121c'); const g = group(ball(0.36, m, 0, 0.1, 0, 1, 0.95, 1), box(0.36, 0.2, 0.3, m, 0, -0.26, 0.1), ball(0.11, k, -0.14, 0.05, 0.3, 1, 1.15, 0.6), ball(0.11, k, 0.14, 0.05, 0.3, 1, 1.15, 0.6), mesh(new T.ConeGeometry(0.045, 0.09, 3), k, 0, -0.1, 0.35)); for (let i = -1; i < 2; i++) g.add(box(0.012, 0.13, 0.02, k, i * 0.09, -0.29, 0.25)); return g; },
  planet: c => { const r = rng(5), base = c || '#3f8cff'; const tx = canvasTex(512, 256, (g, w, h) => { g.fillStyle = base; g.fillRect(0, 0, w, h); for (let i = 0; i < 26; i++) { g.fillStyle = c ? `rgba(255,255,255,${r(0.05, 0.2)})` : ['#4fbf67', '#6fd07c', '#3aa457'][i % 3]; g.beginPath(); const x = r(30, w - 30), y = r(45, h - 45); for (let k = 0; k < 7; k++) g.ellipse(x + r(-26, 26), y + r(-14, 14), r(9, 28), r(7, 17), r(0, 3), 0, 7); g.fill(); } g.fillStyle = 'rgba(255,255,255,.85)'; g.fillRect(0, 0, w, 16); g.fillRect(0, h - 14, w, 14); for (let i = 0; i < 16; i++) { g.fillStyle = 'rgba(255,255,255,.5)'; g.beginPath(); g.ellipse(r(0, w), r(30, h - 30), r(18, 50), r(3, 7), 0, 0, 7); g.fill(); } });
    const b = mesh(new T.SphereGeometry(0.4, 40, 28), new T.MeshStandardMaterial({ map: tx, roughness: 0.55 })); const g = group(b, ball(0.425, new T.MeshBasicMaterial({ color: col('#9fd0ff'), transparent: true, opacity: 0.13, depthWrite: false }), 0, 0, 0)); g.children[1].castShadow = false; if (c) { const q = mesh(new T.RingGeometry(0.52, 0.74, 64), mat('#e9d6a8', { side: T.DoubleSide, transparent: true, opacity: 0.85 })); q.rotation.x = 1.25; g.add(q); } g.userData.tick = t => { b.rotation.y = t * 0.5; }; return g; },
  clock: c => { const f = canvasTex(256, 256, (g, w) => { g.fillStyle = '#fffdf3'; g.fillRect(0, 0, w, w); g.translate(w / 2, w / 2); g.strokeStyle = '#1b1828'; for (let i = 0; i < 12; i++) { g.lineWidth = i % 3 ? 5 : 11; g.beginPath(); g.moveTo(0, -108); g.lineTo(0, i % 3 ? -94 : -84); g.stroke(); g.rotate(Math.PI / 6); } });
    const g = group(), rim = mat(c || '#e5484d', { roughness: 0.3 }), k = mat('#1b1828'); const bd = cyl(0.42, 0.42, 0.14, rim, 0, 0, 0, 48); bd.rotation.x = Math.PI / 2; const face = mesh(new T.CircleGeometry(0.37, 48), new T.MeshStandardMaterial({ map: f, roughness: 0.6 }), 0, 0, 0.075); const t0 = mesh(new T.TorusGeometry(0.4, 0.04, 12, 48), rim, 0, 0, 0.07); const hand = (l, w, m, z) => { const q = group(box(w, l, 0.015, m, 0, l * 0.42, 0)); q.position.z = z; return q; }; const hh = hand(0.19, 0.036, k, 0.092), mm = hand(0.29, 0.026, k, 0.105), ss = hand(0.31, 0.012, mat('#e5484d'), 0.118); g.add(bd, face, t0, hh, mm, ss, ball(0.028, k, 0, 0, 0.115)); for (const s of [-1, 1]) { g.add(ball(0.13, rim, s * 0.27, 0.41, 0, 1, 0.72, 0.8)); const l = cyl(0.03, 0.02, 0.16, k, s * 0.24, -0.43, 0); l.rotation.z = s * 0.4; g.add(l); }
    g.userData.tick = t => { mm.rotation.z = -t * 1.6; hh.rotation.z = -0.8 - t * 0.14; ss.rotation.z = -Math.floor(t * 4) / 4 * 3; }; return g; },
  brain: c => { const m = mat(c || '#ff8fa8', { roughness: 0.45 }), g = group(), r = rng(9); for (const s of [-1, 1]) { g.add(ball(0.27, m, s * 0.135, 0, 0, 0.85, 1, 1.3)); for (let i = 0; i < 16; i++) { const a = r(0, 6.28), b = r(-0.4, 1.4); const q = mesh(new T.TorusGeometry(r(0.05, 0.09), 0.028, 8, 14, 4), m, s * (0.14 + Math.cos(b) * Math.abs(Math.cos(a)) * 0.2), Math.sin(b) * 0.25, Math.sin(a) * Math.cos(b) * 0.33); q.lookAt(s * 0.8, Math.sin(b), Math.sin(a) * 2); g.add(q); } } g.add(cyl(0.06, 0.04, 0.2, m, 0, -0.3, -0.12)); return g; },
  flame: c => { const g = group(), L = [[c || '#ff4b14', 0.32, 0.95, 0.75], ['#ff9a1f', 0.23, 0.72, 0.95], ['#ffe66b', 0.14, 0.45, 1.1]]; L.forEach(([k, r, h, e], i) => { const p = []; for (let j = 0; j <= 16; j++) { const v = j / 16; p.push(new T.Vector2(Math.max(0.001, r * Math.sin(Math.PI * Math.min(1, v * 0.86 + 0.14)) ** 0.9 * (1 - v * 0.45)), v * h)); } const m = mesh(new T.LatheGeometry(p, 22), mat(k, { glow: e, transparent: i < 2, opacity: [0.55, 0.75, 1][i], depthWrite: i === 2 }), 0, -0.48, 0, false, false); m.renderOrder = 5 - i; m.userData.b = m.geometry.attributes.position.array.slice(); g.add(m); }); g.add(glow('#ff7a20', 1.9, 0.55));
    g.userData.tick = t => { for (const m of g.children) if (m.userData.b) { const p = m.geometry.attributes.position, b = m.userData.b; for (let i = 0; i < p.count; i++) { const y = b[i * 3 + 1]; p.setX(i, b[i * 3] + Math.sin(t * 9 - y * 7) * y * 0.13); p.setZ(i, b[i * 3 + 2] + Math.cos(t * 7.3 - y * 6) * y * 0.09); } p.needsUpdate = true; } }; g.userData.light = '#ff7a30'; return g; },
  shield: c => { const s = new T.Shape(); s.moveTo(0, 0.44); s.quadraticCurveTo(0.2, 0.36, 0.36, 0.36); s.quadraticCurveTo(0.4, -0.18, 0, -0.46); s.quadraticCurveTo(-0.4, -0.18, -0.36, 0.36); s.quadraticCurveTo(-0.2, 0.36, 0, 0.44); const a = extrude(s, 0.06, mat('#d8dde8', { metalness: 0.6, roughness: 0.3 }), 0.045), b = extrude(s, 0.05, mat(c || '#2f7bff', { roughness: 0.3, glow: 0.12 }), 0.02); b.scale.set(0.8, 0.8, 1); b.position.z = 0.06; const st = extrude(starShape(5, 0.15, 0.065), 0.03, mat('#ffd23f', { glow: 0.3 }), 0.012); st.position.set(0, 0.03, 0.12); return group(a, b, st); },
  crown: c => { const m = mat(c || '#ffc933', { metalness: 0.55, roughness: 0.25, glow: 0.22, side: T.DoubleSide }), g = group(mesh(new T.CylinderGeometry(0.4, 0.35, 0.26, 40, 1, true), m, 0, -0.14, 0)); const t = mesh(new T.TorusGeometry(0.355, 0.035, 10, 40), m, 0, -0.27, 0); t.rotation.x = Math.PI / 2; g.add(t); for (let i = 0; i < 8; i++) { const a = i / 8 * 6.283; g.add(mesh(new T.ConeGeometry(0.105, 0.3, 4), m, Math.sin(a) * 0.385, 0.13, Math.cos(a) * 0.385), ball(0.045, mat(i % 2 ? '#ff3b5c' : '#39c6ff', { glow: 0.4, roughness: 0.15 }), Math.sin(a) * 0.4, 0.3, Math.cos(a) * 0.4, 1, 1, 1, 12), ball(0.035, mat(i % 2 ? '#39c6ff' : '#ff3b5c', { glow: 0.3 }), Math.sin(a) * 0.385, -0.12, Math.cos(a) * 0.385, 1, 1, 1, 12)); } return g; },
  explosion: c => { const g = group(), r = rng(11), spike = (rad, len, color, e, n) => { const q = group(ball(rad, mat(color, { glow: e }), 0, 0, 0, 1, 1, 1, 18)); for (let i = 0; i < n; i++) { const y = 1 - 2 * (i + 0.5) / n, a = i * 2.39996, d = new T.Vector3(Math.sqrt(1 - y * y) * Math.cos(a), y, Math.sqrt(1 - y * y) * Math.sin(a)); const l = len * r(0.7, 1.25), k = mesh(new T.ConeGeometry(rad * 0.42, l, 7), q.children[0].material); k.position.copy(d).multiplyScalar(rad * 0.75 + l / 2); k.quaternion.setFromUnitVectors(new T.Vector3(0, 1, 0), d); q.add(k); } q.traverse(o => { o.castShadow = o.receiveShadow = false; }); return q; };
    const a = spike(0.26, 0.3, c || '#ff5a14', 0.7, 30), b = spike(0.27, 0.17, '#ffc21f', 0.9, 34); const bits = group(); for (let i = 0; i < 16; i++) { const d = new T.Vector3(r(-1, 1), r(-1, 1), r(-1, 1)).normalize(); const k = mesh(new T.IcosahedronGeometry(r(0.02, 0.05), 0), mat(i % 2 ? '#ff9a1f' : '#3a2a30', { glow: i % 2 ? 0.8 : 0 }), 0, 0, 0, false); k.userData = { d, p: r(0, 1) }; bits.add(k); } g.add(a, b, bits, glow('#ff8a2a', 2.6, 0.7));
    g.userData.tick = t => { a.rotation.set(t * 0.4, t * 0.6, 0); b.rotation.set(-t * 0.5, 0, t * 0.7); for (const k of bits.children) { const v = (t * 0.7 + k.userData.p) % 1; k.position.copy(k.userData.d).multiplyScalar(0.3 + v * 0.75); k.scale.setScalar(1 - v * 0.8); k.rotation.set(t * 5, t * 4, 0); } }; g.userData.light = '#ff8a30'; return g; },
  sword: c => { const g = group(extrude(poly([[-0.055, -0.2], [0.055, -0.2], [0.055, 0.42], [0, 0.55], [-0.055, 0.42]]), 0.015, mat('#dfe7f2', { metalness: 0.65, roughness: 0.2, glow: 0.08 }), 0.012), box(0.32, 0.055, 0.07, mat(c || '#ffc933', { metalness: 0.5, roughness: 0.3 }), 0, -0.24, 0), cyl(0.03, 0.03, 0.2, mat('#6b3d1f'), 0, -0.36, 0), ball(0.05, mat('#e5484d', { glow: 0.2 }), 0, -0.48, 0)); g.children[0].position.y = 0.16; return g; },
  rock: c => { const r = rng(4), q = new T.IcosahedronGeometry(0.4, 2), p = q.attributes.position, v = new T.Vector3(); for (let i = 0; i < p.count; i++) { v.fromBufferAttribute(p, i); const n = Math.sin(v.x * 9 + 1) * Math.cos(v.y * 8) * Math.sin(v.z * 7 + 2) * 0.24 + Math.sin(v.x * 19) * Math.cos(v.z * 17) * 0.05; v.multiplyScalar(1 + n); p.setXYZ(i, v.x, v.y * 0.85, v.z); } q.computeVertexNormals(); return group(mesh(q, mat(c || '#8b8797', { roughness: 0.95, flatShading: true }))); },
  orb: c => group(ball(0.34, mat(c || '#6bd5ff', { transparent: true, opacity: 0.45, roughness: 0.1 }), 0, 0, 0), ball(0.17, mat(c || '#9fe6ff', { glow: 1 }), 0, 0, 0), glow(c || '#6bd5ff', 1.7, 0.8)),
  coin: c => { const m = mat(c || '#ffc933', { metalness: 0.55, roughness: 0.25, glow: 0.18 }), d = cyl(0.38, 0.38, 0.07, m, 0, 0, 0, 48); d.rotation.x = Math.PI / 2; const g = group(d); for (const s of [-1, 1]) { g.add(mesh(new T.TorusGeometry(0.345, 0.03, 10, 48), m, 0, 0, s * 0.035)); const q = extrude(starShape(5, 0.2, 0.09), 0.02, m, 0.012); q.position.z = s * 0.045; g.add(q); } return g; },
};

export function buildProp(p, font) {
  const kind = p.kind || 'star';
  let g;
  if (kind === 'question') g = glyph(font, '?', p.color || '#ffe03c');
  else if (kind === 'exclaim') g = glyph(font, '!', p.color || '#ffe03c');
  else g = (B[kind] || B.star)(p.color);
  const outer = group(g); outer.userData = { p, inner: g, light: g.userData.light };
  if (['blackhole', 'orb', 'flame', 'explosion'].includes(kind)) outer.traverse(o => { if (kind !== 'blackhole' || !o.isMesh || o.geometry.type !== 'SphereGeometry') o.castShadow = false; });
  return outer;
}

/** 2D story coordinates (0-1 of the frame) -> world position at the characters' depth. */
export const propPos = p => {
  // big black holes sit further back so their disk does not slice through the characters; k keeps their place on screen
  const z = p.front ? 0.75 : p.kind === 'blackhole' ? -0.25 - (p.size ?? 1) * 0.85 : -0.35, k = p.kind === 'blackhole' && !p.front ? 1 - z / 5.15 : 1;
  return new T.Vector3(((p.x ?? 0.5) - 0.5) * 5.05 * k, 1.3 + ((0.9 - (p.y ?? 0.4)) * 2.85 - 1.3) * k, z);
};

export function animateProp(o, t, cam) {
  const { p, inner } = o.userData, at = p.at || 0, anim = p.anim || 'float';
  o.visible = t >= at; if (!o.visible) return;
  const pos = propPos(p); let s = (p.size ?? 1) * (p.kind === 'blackhole' ? 0.95 * (p.front ? 1 : 1 - pos.z / 5.15) : 0.8);
  if (anim === 'pulse') s *= 1 + 0.09 * Math.sin(t * 6);
  const a = p.at ? Math.min(1, (t - at) / 0.32) : 1; s *= a < 1 ? Math.max(0.02, 1 + 2.2 * (a - 1) ** 3 + 1.2 * (a - 1) ** 2) : 1;     // springy pop-in
  if (anim === 'float' || p.kind === 'blackhole') pos.y += Math.sin(t * 2.2 + pos.x * 3) * 0.05;
  pos.y = Math.max(pos.y, s * 0.42);
  o.position.copy(pos); o.scale.setScalar(s);
  if (p.kind !== 'blackhole') o.rotation.set(0, anim === 'spin' ? t * 2.4 : Math.sin(t * 1.3 + pos.x) * 0.38 - pos.x * 0.12, anim === 'float' ? Math.sin(t * 1.7 + pos.x) * 0.07 : 0);
  inner.userData.tick?.(t, cam);
}
