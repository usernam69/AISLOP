// Small shared helpers: seeded random, cached materials, mesh shortcuts, canvas textures.
import * as T from 'three';

export const clamp = (v, a = 0, b = 1) => Math.min(b, Math.max(a, v));
export const lerp = (a, b, t) => a + (b - a) * t;
export const smooth = u => { u = clamp(u); return u * u * (3 - 2 * u); };

export function rng(seed) {
  let s = (seed * 2654435761) >>> 0 || 1;
  return (a = 0, b = 1) => {
    s = (s + 0x6D2B79F5) >>> 0;
    let t = Math.imul(s ^ (s >>> 15), 1 | s);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return a + (b - a) * (((t ^ (t >>> 14)) >>> 0) / 4294967296);
  };
}

export const col = c => Array.isArray(c) ? new T.Color().setRGB(c[0] / 255, c[1] / 255, c[2] / 255, T.SRGBColorSpace) : new T.Color(c);

export function mat(color, o = {}) {
  const { glow = 0, ...rest } = o;
  const m = new T.MeshStandardMaterial({ color: col(color), roughness: 0.62, metalness: 0, ...rest });
  if (glow) { m.emissive = col(color); m.emissiveIntensity = glow; }
  return m;
}
export const flat = (color, o = {}) => new T.MeshLambertMaterial({ color: col(color), ...o });

export function mesh(geo, material, x = 0, y = 0, z = 0, cast = true, receive = true) {
  const m = new T.Mesh(geo, material);
  m.position.set(x, y, z);
  m.castShadow = cast; m.receiveShadow = receive;
  return m;
}
export const box = (w, h, d, material, x, y, z, c, r) => mesh(new T.BoxGeometry(w, h, d), material, x, y, z, c, r);
export const cyl = (r1, r2, h, material, x, y, z, seg = 20) => mesh(new T.CylinderGeometry(r1, r2, h, seg), material, x, y, z);
export const ball = (r, material, x, y, z, sx = 1, sy = 1, sz = 1, seg = 24) => {
  const m = mesh(new T.SphereGeometry(r, seg, Math.round(seg * 0.7)), material, x, y, z);
  m.scale.set(sx, sy, sz);
  return m;
};
export function group(...kids) { const g = new T.Group(); if (kids.length) g.add(...kids); return g; }

export function canvasTex(w, h, draw, repeat) {
  const c = document.createElement('canvas'); c.width = w; c.height = h;
  draw(c.getContext('2d'), w, h);
  const t = new T.CanvasTexture(c);
  t.colorSpace = T.SRGBColorSpace; t.anisotropy = 4;
  if (repeat) { t.wrapS = t.wrapT = T.RepeatWrapping; t.repeat.set(...repeat); }
  return t;
}

let glowTex;
export function glow(color, size, opacity = 1) {     // soft additive halo that always faces the camera
  glowTex ??= canvasTex(128, 128, (g, w) => {
    const r = g.createRadialGradient(w / 2, w / 2, 0, w / 2, w / 2, w / 2);
    r.addColorStop(0, 'rgba(255,255,255,1)'); r.addColorStop(0.35, 'rgba(255,255,255,.42)'); r.addColorStop(1, 'rgba(255,255,255,0)');
    g.fillStyle = r; g.fillRect(0, 0, w, w);
  });
  const s = new T.Sprite(new T.SpriteMaterial({ map: glowTex, color: col(color), transparent: true, opacity, blending: T.AdditiveBlending, depthWrite: false, fog: false }));
  s.scale.setScalar(size);
  return s;
}

export function extrude(shape, depth, material, bevel = 0.03) {
  const g = new T.ExtrudeGeometry(shape, { depth, bevelEnabled: bevel > 0, bevelThickness: bevel, bevelSize: bevel, bevelSegments: 3, curveSegments: 16 });
  g.center();
  return mesh(g, material);
}
