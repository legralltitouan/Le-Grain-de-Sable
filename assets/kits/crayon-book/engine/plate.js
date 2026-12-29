// Kit CI crayon-book — generation et cache des planches deterministes (papier, hachures cire, vignette).
// Respecte KIT_SPEC : 100 % deterministe (PRNG seede uniquement) ; memes parametres -> memes pixels.

import { hashString, mulberry32, plateKey, sprite } from '../../_base/cache.js';
import { cachedPaper } from '../../_base/paper.js';

export const STYLE_SLUG = 'crayon-book';

export function bakeCrayonPaper(w = 1080, h = 1920, opts = {}, cache = null) {
  return cachedPaper(
    STYLE_SLUG,
    w,
    h,
    {
      color: '#f6f0e2',
      mottle: 0.055,
      fibers: 0.28,
      grain: 0.04,
      seed: 11,
      ...opts,
    },
    cache
  );
}

export function bakeWaxHatchTile(density = 'medium', size = 256, seed = 23, cache = null) {
  const counts = { light: 90, medium: 220, dense: 420 };
  const alphaMap = { light: 0.14, medium: 0.22, dense: 0.34 };
  const count = counts[density] || counts.medium;
  const alpha = alphaMap[density] || alphaMap.medium;
  return sprite(
    STYLE_SLUG,
    `wax-hatch-${density}`,
    size,
    size,
    { density, size, seed },
    (ctx, w, h) => {
      const rnd = mulberry32(hashString(`crayon:${density}:${seed}`));
      ctx.clearRect(0, 0, w, h);
      ctx.lineCap = 'round';
      for (let i = 0; i < count; i++) {
        const x = rnd() * w;
        const y = rnd() * h;
        const len = 18 + rnd() * 38;
        const angle = -0.62 + (rnd() - 0.5) * 0.22;
        const lw = 1.4 + rnd() * 2.2;
        ctx.strokeStyle = `rgba(38, 32, 26, ${(alpha * (0.65 + rnd() * 0.55)).toFixed(3)})`;
        ctx.lineWidth = lw;
        // Double draw wrapped pour tuile sans couture
        for (const ox of [-w, 0, w]) {
          for (const oy of [-h, 0, h]) {
            const x0 = x + ox;
            const y0 = y + oy;
            const x1 = x0 + Math.cos(angle) * len;
            const y1 = y0 + Math.sin(angle) * len;
            if (x1 < -4 || x0 > w + 4 || y1 < -4 || y0 > h + 4) continue;
            ctx.beginPath();
            ctx.moveTo(x0, y0);
            ctx.lineTo(x1, y1);
            ctx.stroke();
          }
        }
      }
    },
    cache
  );
}

export function bakeDeckleVignette(w = 1080, h = 1920, borderPx = 34, seed = 41, cache = null) {
  return sprite(
    STYLE_SLUG,
    'deckle-vignette',
    w,
    h,
    { w, h, borderPx, seed },
    (ctx, cw, ch) => {
      const grad = ctx.createRadialGradient(
        cw * 0.5,
        ch * 0.48,
        Math.min(cw, ch) * 0.34,
        cw * 0.5,
        ch * 0.5,
        Math.max(cw, ch) * 0.62
      );
      grad.addColorStop(0, 'rgba(24, 19, 14, 0)');
      grad.addColorStop(1, 'rgba(24, 19, 14, 0.20)');
      ctx.fillStyle = grad;
      ctx.fillRect(0, 0, cw, ch);

      const rnd = mulberry32(hashString(`deckle:${seed}`));
      ctx.strokeStyle = 'rgba(42, 34, 24, 0.35)';
      ctx.lineWidth = 3;
      ctx.beginPath();
      const step = 28;
      for (let x = borderPx; x <= cw - borderPx; x += step) {
        ctx.lineTo(x, borderPx + (rnd() - 0.5) * 6);
      }
      for (let y = borderPx; y <= ch - borderPx; y += step) {
        ctx.lineTo(cw - borderPx + (rnd() - 0.5) * 6, y);
      }
      for (let x = cw - borderPx; x >= borderPx; x -= step) {
        ctx.lineTo(x, ch - borderPx + (rnd() - 0.5) * 6);
      }
      for (let y = ch - borderPx; y >= borderPx; y -= step) {
        ctx.lineTo(borderPx + (rnd() - 0.5) * 6, y);
      }
      ctx.closePath();
      ctx.stroke();
    },
    cache
  );
}

export function crayonPlateKey(name, params = {}) {
  return plateKey(STYLE_SLUG, name, params);
}
