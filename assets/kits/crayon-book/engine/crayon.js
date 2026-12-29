// Kit CI crayon-book — moteur rapide (remplace les filtres feTurbulence animes par des offsets transform).

import { OffscreenCache, hashString, mulberry32 } from '../../_base/cache.js';
import { bakeCrayonPaper, bakeDeckleVignette, bakeWaxHatchTile } from './plate.js';

export function createCrayonEngine({ width = 1080, height = 1920, seed = 11, maxCacheBytes = 64 * 1024 * 1024 } = {}) {
  const cache = new OffscreenCache({ maxBytes: maxCacheBytes });
  const paper = bakeCrayonPaper(width, height, { seed }, cache);
  const vignette = bakeDeckleVignette(width, height, 34, seed + 30, cache);
  const hatches = {
    light: bakeWaxHatchTile('light', 256, seed + 12, cache),
    medium: bakeWaxHatchTile('medium', 256, seed + 13, cache),
    dense: bakeWaxHatchTile('dense', 256, seed + 14, cache),
  };

  function boilOffset(t, fps = 8, ampPx = 1.6) {
    const frame = Math.floor(t * fps);
    const rnd = mulberry32(hashString(`boil:${seed}:${frame}`));
    return { dx: (rnd() - 0.5) * 2 * ampPx, dy: (rnd() - 0.5) * 2 * ampPx };
  }

  function drawPaperBackdrop(ctx) {
    ctx.drawImage(paper.canvas, 0, 0, width, height);
  }

  function fillWithWaxHatch(ctx, density = 'medium', alpha = 1) {
    const tile = hatches[density] || hatches.medium;
    const pat = ctx.createPattern(tile.canvas, 'repeat');
    if (!pat) return;
    ctx.save();
    ctx.globalAlpha = alpha;
    ctx.fillStyle = pat;
    ctx.fill();
    ctx.restore();
  }

  function drawCrayonStroke(ctx, points, { color = '#241f1a', lineWidth = 4, t = 0, wobble = 1.8 } = {}) {
    if (!points || points.length < 2) return;
    const { dx, dy } = boilOffset(t, 8, wobble * 0.5);
    ctx.save();
    ctx.translate(dx, dy);
    ctx.strokeStyle = color;
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    ctx.lineWidth = lineWidth;
    ctx.beginPath();
    ctx.moveTo(points[0][0], points[0][1]);
    for (let i = 1; i < points.length; i++) {
      ctx.lineTo(points[i][0], points[i][1]);
    }
    ctx.stroke();
    // Seconde passe fine pour texture cire sans filtre SVG couteux
    ctx.globalAlpha = 0.35;
    ctx.lineWidth = Math.max(1.2, lineWidth * 0.45);
    ctx.translate(1.2, -0.8);
    ctx.stroke();
    ctx.restore();
  }

  function drawOverlay(ctx, t = 0) {
    const { dx, dy } = boilOffset(t, 6, 0.8);
    ctx.save();
    ctx.translate(dx, dy);
    ctx.drawImage(vignette.canvas, 0, 0, width, height);
    ctx.restore();
  }

  return {
    cache,
    boilOffset,
    drawPaperBackdrop,
    fillWithWaxHatch,
    drawCrayonStroke,
    drawOverlay,
    stats: () => cache.stats(),
  };
}
