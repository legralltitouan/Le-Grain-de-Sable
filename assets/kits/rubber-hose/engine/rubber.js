// Kit CI rubber-hose — moteur rapide sans shadowBlur SwiftShader, avec cache de decor par plan.

import { OffscreenCache, sprite } from '../../_base/cache.js';
import { bakeCelluloseBg, bakeHalftoneTile, bakeScratchSpriteStrip } from './plate.js';

export function createRubberHoseEngine({ width = 1080, height = 1920, seed = 31, maxCacheBytes = 64 * 1024 * 1024 } = {}) {
  const cache = new OffscreenCache({ maxBytes: maxCacheBytes });
  const bg = bakeCelluloseBg(width, height, { seed }, cache);
  const halftone = bakeHalftoneTile(128, 2.6, 12, cache);
  const scratches = bakeScratchSpriteStrip(540, 960, 4, seed + 46, cache);
  const scratchVariants = 4;

  function drawBackdrop(ctx) {
    ctx.drawImage(bg.canvas, 0, 0, width, height);
  }

  // Met en cache le decor statique de chaque plan pour ne redessiner que les personnages animes.
  function drawCachedShotBackdrop(ctx, shotId, drawFn) {
    const entry = sprite(
      'rubber-hose',
      `shot-bg-${shotId}`,
      width,
      height,
      { shotId },
      (offCtx, cw, ch) => {
        offCtx.drawImage(bg.canvas, 0, 0, cw, ch);
        drawFn(offCtx, cw, ch);
      },
      cache
    );
    ctx.drawImage(entry.canvas, 0, 0, width, height);
  }

  // Remplace ctx.shadowBlur (tres lent sous SwiftShader) par une silhouette decalee pleine.
  function drawOffsetShadow(ctx, drawShapeFn, { dx = 8, dy = 10, color = 'rgba(28, 24, 20, 0.26)' } = {}) {
    ctx.save();
    ctx.translate(dx, dy);
    ctx.fillStyle = color;
    drawShapeFn(ctx);
    ctx.restore();
  }

  function fillHalftone(ctx, alpha = 0.8) {
    const pat = ctx.createPattern(halftone.canvas, 'repeat');
    if (!pat) return;
    ctx.save();
    ctx.globalAlpha = alpha;
    ctx.fillStyle = pat;
    ctx.fill();
    ctx.restore();
  }

  function drawFilmOverlay(ctx, t = 0) {
    const idx = Math.floor(Math.max(0, t) * 12) % scratchVariants;
    const sw = scratches.canvas.width / scratchVariants;
    const sh = scratches.canvas.height;
    ctx.drawImage(scratches.canvas, idx * sw, 0, sw, sh, 0, 0, width, height);
  }

  return {
    cache,
    drawBackdrop,
    drawCachedShotBackdrop,
    drawOffsetShadow,
    fillHalftone,
    drawFilmOverlay,
    stats: () => cache.stats(),
  };
}
