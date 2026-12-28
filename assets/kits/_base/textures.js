// KIT_SPEC helpers — bruits/hash déterministes et textures Canvas2D / WebGL.
// Aucun Math.random : tout est dérivé de coordonnées et de graines explicites.

import { hashString, makeCanvas, plateKey, mulberry32, sprite } from './cache.js';

export function hash2(x, y, seed = 0) {
  let h = Math.imul((x | 0) ^ 0x9e3779b9, 0x85ebca6b) ^ Math.imul((y | 0) + 0x7f4a7c15, 0xc2b2ae35) ^ (seed | 0);
  h = Math.imul(h ^ (h >>> 16), 0x7feb352d);
  h = Math.imul(h ^ (h >>> 15), 0x846ca68b);
  return ((h ^ (h >>> 16)) >>> 0) / 4294967296;
}

function smooth(t) {
  return t * t * (3 - 2 * t);
}

export function valueNoise1D(x, seed = 0) {
  const i = Math.floor(x), f = x - i;
  const a = hash2(i, 0, seed), b = hash2(i + 1, 0, seed);
  return a + (b - a) * smooth(f);
}

export function valueNoise2D(x, y, seed = 0) {
  const ix = Math.floor(x), iy = Math.floor(y);
  const fx = smooth(x - ix), fy = smooth(y - iy);
  const a = hash2(ix, iy, seed), b = hash2(ix + 1, iy, seed);
  const c = hash2(ix, iy + 1, seed), d = hash2(ix + 1, iy + 1, seed);
  return a + (b - a) * fx + (c - a) * fy + (a - b - c + d) * fx * fy;
}

// Grain monochrome déterministe (RGBA, alpha = force du grain) — utilisable en superposition.
export function makeGrainTexture(w, h, { seed = 1, strength = 0.08 } = {}) {
  const canvas = makeCanvas(w, h);
  const ctx = canvas.getContext('2d');
  if (!ctx) return canvas;
  const img = ctx.createImageData(canvas.width, canvas.height);
  const data = img.data;
  const rnd = mulberry32(hashString('grain:' + seed) || 1);
  for (let i = 0; i < data.length; i += 4) {
    const v = 128 + (rnd() - 0.5) * 255 * Math.max(0, Math.min(1, strength)) * 2;
    data[i] = data[i + 1] = data[i + 2] = Math.max(0, Math.min(255, v));
    data[i + 3] = 255;
  }
  ctx.putImageData(img, 0, 0);
  return canvas;
}

// Grain mis en cache hors-écran (clé = paramètres).
export function cachedGrain(style, w, h, opts = {}, cache = null) {
  return sprite(style, 'grain', w, h, opts, (ctx) => {
    const grain = makeGrainTexture(w, h, opts);
    ctx.drawImage(grain, 0, 0);
  }, cache);
}

// Upload WebGL d'un canvas en texture RGBA (LINAR/CLAMP_TO_EDGE), options mipmaps / flipY.
export function uploadCanvasTexture(gl, canvas, { mipmaps = false, flipY = false } = {}) {
  const tex = gl.createTexture();
  gl.bindTexture(gl.TEXTURE_2D, tex);
  gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, !!flipY);
  gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, canvas);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, mipmaps ? gl.LINEAR_MIPMAP_LINEAR : gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
  gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false);
  if (mipmaps) gl.generateMipmap(gl.TEXTURE_2D);
  return tex;
}

export function textureKey(style, name, params = {}) {
  return plateKey(style, name, params);
}

export { makeCanvas, mulberry32 };
