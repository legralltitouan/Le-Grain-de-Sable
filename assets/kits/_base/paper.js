// KIT_SPEC helpers — fonds papier déterministes (Canvas2D), mis en cache par hash si demandé.
// Palette papier crème par défaut, proche des styles crayon/papier (crayon-book, urban-sketch...).

import { hashString, mulberry32, plateKey, sprite } from './cache.js';
import { valueNoise2D } from './textures.js';

export const PAPER_DEFAULT = {
  color: '#f4efe3',
  mottle: 0.05,   // variation basse fréquence de la teinte
  fibers: 0.22,   // fibres fines horizontales
  grain: 0.035,   // grain haute fréquence
  seed: 1,
};

function parseColor(color) {
  if (Array.isArray(color)) {
    const [r, g, b] = color;
    return [Math.round(r * 255), Math.round(g * 255), Math.round(b * 255)];
  }
  const hex = String(color).replace('#', '');
  const full = hex.length === 3 ? hex.split('').map(c => c + c).join('') : hex.padEnd(6, '0').slice(0, 6);
  return [parseInt(full.slice(0, 2), 16), parseInt(full.slice(2, 4), 16), parseInt(full.slice(4, 6), 16)];
}

// Peint un fond papier : base unie + mottling + fibres + grain, tout déterministe (aucun Math.random).
export function makePaper(w, h, opts = {}) {
  const o = { ...PAPER_DEFAULT, ...opts };
  const width = Math.max(1, Math.round(w)), height = Math.max(1, Math.round(h));
  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext('2d');
  if (!ctx) return canvas;
  const [r, g, b] = parseColor(o.color);
  const seed = (o.seed | 0) || 1;
  const img = ctx.createImageData(width, height);
  const data = img.data;
  const rnd = mulberry32(hashString('paper:' + seed) || 1);
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const i = (y * width + x) * 4;
      const mott = (valueNoise2D(x / 180, y / 180, seed) - 0.5) * 2 * o.mottle
        + (valueNoise2D(x / 60 + 9, y / 60 + 9, seed + 7) - 0.5) * 1.2 * o.mottle;
      const fiber = (valueNoise2D(x / 90 + 31, y / 4.5 + 17, seed + 13) - 0.5) * 2 * o.fibers * 0.25;
      const gr = (rnd() - 0.5) * 2 * o.grain;
      const k = 1 + mott + fiber + gr;
      data[i] = Math.max(0, Math.min(255, Math.round(r * k)));
      data[i + 1] = Math.max(0, Math.min(255, Math.round(g * k)));
      data[i + 2] = Math.max(0, Math.min(255, Math.round(b * k)));
      data[i + 3] = 255;
    }
  }
  ctx.putImageData(img, 0, 0);
  return canvas;
}

// Fond papier mis en cache hors-écran : clé = [style, dimensions, options].
export function cachedPaper(style, w, h, opts = {}, cache = null) {
  const params = { ...PAPER_DEFAULT, ...opts };
  return sprite(style, 'paper', w, h, params, (ctx, cw, ch) => {
    ctx.drawImage(makePaper(cw, ch, params), 0, 0);
  }, cache);
}

export function paperKey(style, w, h, opts = {}) {
  return plateKey(style, 'paper', { w, h, ...PAPER_DEFAULT, ...opts });
}
