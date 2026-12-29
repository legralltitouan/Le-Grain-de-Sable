// Kit CI rubber-hose — planches bakees deterministes (fond cellulose, trame halftone, rayures film).

import { hashString, mulberry32, sprite } from '../../_base/cache.js';
import { cachedPaper } from '../../_base/paper.js';

export const STYLE_SLUG = 'rubber-hose';

export function bakeCelluloseBg(w = 1080, h = 1920, opts = {}, cache = null) {
  return cachedPaper(
    STYLE_SLUG,
    w,
    h,
    {
      color: '#efe2c6',
      mottle: 0.065,
      fibers: 0.18,
      grain: 0.05,
      seed: 31,
      ...opts,
    },
    cache
  );
}

export function bakeHalftoneTile(size = 128, dotRadius = 2.6, spacing = 12, cache = null) {
  return sprite(
    STYLE_SLUG,
    'halftone-dots',
    size,
    size,
    { size, dotRadius, spacing },
    (ctx, w, h) => {
      ctx.clearRect(0, 0, w, h);
      ctx.fillStyle = 'rgba(28, 22, 16, 0.22)';
      let row = 0;
      for (let y = spacing * 0.5; y < h; y += spacing) {
        const offX = row % 2 === 0 ? 0 : spacing * 0.5;
        for (let x = offX + spacing * 0.25; x < w; x += spacing) {
          ctx.beginPath();
          ctx.arc(x, y, dotRadius, 0, Math.PI * 2);
          ctx.fill();
        }
        row++;
      }
    },
    cache
  );
}

export function bakeScratchSpriteStrip(frameW = 540, frameH = 960, variants = 4, seed = 77, cache = null) {
  return sprite(
    STYLE_SLUG,
    'film-scratches',
    frameW * variants,
    frameH,
    { frameW, frameH, variants, seed },
    (ctx, totalW, h) => {
      ctx.clearRect(0, 0, totalW, h);
      for (let v = 0; v < variants; v++) {
        const rnd = mulberry32(hashString(`scratch:${seed}:${v}`));
        const ox = v * frameW;
        // Fines rayures verticales 1930s
        const nLines = 3 + Math.floor(rnd() * 4);
        for (let i = 0; i < nLines; i++) {
          const x = ox + rnd() * frameW;
          ctx.strokeStyle = rnd() > 0.45 ? 'rgba(30,24,18,0.16)' : 'rgba(255,250,235,0.22)';
          ctx.lineWidth = 0.8 + rnd() * 1.1;
          ctx.beginPath();
          ctx.moveTo(x, 0);
          ctx.lineTo(x + (rnd() - 0.5) * 4, h);
          ctx.stroke();
        }
        // Poussieres discretes
        for (let p = 0; p < 14; p++) {
          const px = ox + rnd() * frameW;
          const py = rnd() * h;
          ctx.fillStyle = 'rgba(28, 22, 16, 0.18)';
          ctx.beginPath();
          ctx.arc(px, py, 0.8 + rnd() * 1.8, 0, Math.PI * 2);
          ctx.fill();
        }
      }
    },
    cache
  );
}
