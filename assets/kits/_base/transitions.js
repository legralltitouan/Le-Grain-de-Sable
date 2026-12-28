// TRANSITION_SPEC — 6 transitions fluides pour films 100 % code (Canvas 2D).
// Contrat : duree 0.14–0.28 s, progression monotone p in [0, 1] (p=0 -> plan precedent exact,
// p=1 -> premiere image du plan suivant exacte), AUCUNE phase de maintien figee.
// Interdit : voiles plein ecran a gros pois / damiers opaques ; ne jamais rejouer deux fois
// la meme transition d'affilee.
//
// Usage film (Canvas 2D) :
//   import { TRANSITIONS, TRANSITION_DURATIONS, transitionDuration, drawTransition } from './engine/transitions.js';
//   const prev = snapshotPlanPrecedent();   // canvas 1080x1920 (ou fonction de dessin)
//   const next = snapshotPlanSuivant();
//   const d = transitionDuration('slideWipe');            // 0.24 s
//   const p = Math.max(0, Math.min(1, (t - cut) / d));
//   drawTransition('slideWipe', ctx, p, prev, next, { w: 1080, h: 1920, dir: 'left' });
//
// Les sources `prev` / `next` sont soit des canvas/ImageBitmap deja peints, soit des fonctions
// `(ctx) => void` qui peignent le plan complet en coordonnees 1080x1920.

export const TRANSITION_MIN_S = 0.14;
export const TRANSITION_MAX_S = 0.28;

export const TRANSITION_DURATIONS = Object.freeze({
  punchCut: 0.14, // coupe franche sur le beat + micro zoom 1.04 -> 1.0
  slideWipe: 0.24, // glissement / poussee directionnelle cubic-out
  paperFlip: 0.28, // balayage page dossier avec ombre portee fine (halftone-dossier)
  irisFocus: 0.25, // iris circulaire doux centre sur un point d'interet
  zoomMatch: 0.22, // plongee rapide scale vers l'element suivant
  softFade: 0.2, // fondu enchaine rapide (<= 0.20 s), reserve aux ellipses temporelles
});

export const TRANSITIONS = Object.freeze(Object.keys(TRANSITION_DURATIONS));

const clamp01 = (p) => (p < 0 ? 0 : p > 1 ? 1 : p);
const easeCubicOut = (u) => 1 - Math.pow(1 - u, 3);
const easeCubicIn = (u) => u * u * u;
const smoothStep = (u) => u * u * (3 - 2 * u);

function geometry(ctx, opts) {
  const canvas = ctx && ctx.canvas;
  const W = opts.w || (canvas && canvas.width) || 1080;
  const H = opts.h || (canvas && canvas.height) || 1920;
  const cx = opts.cx !== undefined ? opts.cx : W / 2;
  const cy = opts.cy !== undefined ? opts.cy : H / 2;
  return { W, H, cx, cy };
}

function drawSource(ctx, src, W, H, opts = {}) {
  if (!src) return;
  const alpha = opts.alpha === undefined ? 1 : opts.alpha;
  if (alpha <= 0) return;
  const scale = opts.scale === undefined ? 1 : opts.scale;
  const dx = opts.dx || 0;
  const dy = opts.dy || 0;
  const cx = opts.cx === undefined ? W / 2 : opts.cx;
  const cy = opts.cy === undefined ? H / 2 : opts.cy;
  ctx.save();
  ctx.globalAlpha *= alpha;
  ctx.translate(cx + dx, cy + dy);
  ctx.scale(scale, scale);
  ctx.translate(-cx, -cy);
  if (typeof src === 'function') src(ctx);
  else ctx.drawImage(src, 0, 0, W, H);
  ctx.restore();
}

function punchCut(ctx, p, prev, next, opts) {
  const u = clamp01(p);
  const { W, H, cx, cy } = geometry(ctx, opts);
  if (u < 0.5) {
    drawSource(ctx, prev, W, H, { scale: 1.04 - 0.04 * easeCubicOut(u * 2), cx, cy });
  } else {
    drawSource(ctx, next, W, H, { scale: 1.04 - 0.04 * easeCubicOut((u - 0.5) * 2), cx, cy });
  }
}

function slideWipe(ctx, p, prev, next, opts) {
  const u = easeCubicOut(clamp01(p));
  const { W, H } = geometry(ctx, opts);
  const dir = opts.dir || 'left';
  let px = 0;
  let py = 0;
  let nx = 0;
  let ny = 0;
  if (dir === 'right') {
    px = u * W;
    nx = -(1 - u) * W;
  } else if (dir === 'up') {
    py = -u * H;
    ny = (1 - u) * H;
  } else if (dir === 'down') {
    py = u * H;
    ny = -(1 - u) * H;
  } else {
    px = -u * W;
    nx = (1 - u) * W;
  }
  drawSource(ctx, prev, W, H, { dx: px, dy: py });
  drawSource(ctx, next, W, H, { dx: nx, dy: ny });
  if (u > 0.001 && u < 0.999) {
    // fine ombre portee sur la jointure (disparait au point d'arrivee)
    const sh = Math.max(10, Math.min(30, Math.min(W, H) * 0.02));
    ctx.save();
    if (dir === 'left' || dir === 'right') {
      const x = dir === 'right' ? (1 - u) * W : (1 - u) * W;
      const g = ctx.createLinearGradient(x, 0, x + sh, 0);
      g.addColorStop(0, 'rgba(0,0,0,0.16)');
      g.addColorStop(1, 'rgba(0,0,0,0)');
      ctx.fillStyle = g;
      ctx.fillRect(x, 0, sh, H);
    } else {
      const y = (1 - u) * H;
      const g = ctx.createLinearGradient(0, y, 0, y + sh);
      g.addColorStop(0, 'rgba(0,0,0,0.16)');
      g.addColorStop(1, 'rgba(0,0,0,0)');
      ctx.fillStyle = g;
      ctx.fillRect(0, y, W, sh);
    }
    ctx.restore();
  }
}

function paperFlip(ctx, p, prev, next, opts) {
  const u = easeCubicOut(clamp01(p));
  const { W, H } = geometry(ctx, opts);
  drawSource(ctx, next, W, H);
  const edge = W * (1 - u);
  if (edge <= 0.5) return;
  ctx.save();
  ctx.beginPath();
  ctx.rect(0, 0, edge, H);
  ctx.clip();
  drawSource(ctx, prev, W, H);
  ctx.restore();
  if (edge < W - 0.5) {
    const sh = Math.max(8, Math.min(36, W * 0.025));
    const g = ctx.createLinearGradient(edge, 0, edge + sh, 0);
    g.addColorStop(0, 'rgba(0,0,0,0.22)');
    g.addColorStop(1, 'rgba(0,0,0,0)');
    ctx.save();
    ctx.fillStyle = g;
    ctx.fillRect(edge, 0, sh, H);
    ctx.fillStyle = 'rgba(0,0,0,0.2)';
    ctx.fillRect(Math.max(0, edge - 2), 0, 3, H);
    ctx.restore();
  }
}

function irisFocus(ctx, p, prev, next, opts) {
  const u = easeCubicOut(clamp01(p));
  const { W, H, cx, cy } = geometry(ctx, opts);
  const fx = opts.fx !== undefined ? opts.fx : cx;
  const fy = opts.fy !== undefined ? opts.fy : cy;
  drawSource(ctx, prev, W, H);
  const maxR = Math.hypot(Math.max(fx, W - fx), Math.max(fy, H - fy)) + 8;
  const r = maxR * u;
  if (r <= 0.5) return;
  ctx.save();
  ctx.beginPath();
  ctx.arc(fx, fy, r, 0, Math.PI * 2);
  ctx.clip();
  drawSource(ctx, next, W, H, { scale: 1.04 - 0.04 * u, cx: fx, cy: fy });
  ctx.restore();
  if (r < maxR - 1) {
    ctx.save();
    ctx.strokeStyle = 'rgba(0,0,0,0.16)';
    ctx.lineWidth = Math.max(2, W * 0.004);
    ctx.beginPath();
    ctx.arc(fx, fy, r, 0, Math.PI * 2);
    ctx.stroke();
    ctx.restore();
  }
}

function zoomMatch(ctx, p, prev, next, opts) {
  const u = clamp01(p);
  const { W, H, cx, cy } = geometry(ctx, opts);
  if (u < 0.5) {
    drawSource(ctx, prev, W, H, { scale: 1 + 0.35 * easeCubicIn(u * 2), cx, cy });
  } else {
    drawSource(ctx, next, W, H, { scale: 1.35 - 0.35 * easeCubicOut((u - 0.5) * 2), cx, cy });
  }
}

function softFade(ctx, p, prev, next, opts) {
  const u = clamp01(p);
  const { W, H } = geometry(ctx, opts);
  drawSource(ctx, prev, W, H);
  if (u > 0) drawSource(ctx, next, W, H, { alpha: smoothStep(u) });
}

const DRAWERS = Object.freeze({
  punchCut,
  slideWipe,
  paperFlip,
  irisFocus,
  zoomMatch,
  softFade,
});

export function transitionDuration(name) {
  const d = TRANSITION_DURATIONS[name];
  if (d === undefined) throw new Error(`transition inconnue : ${name} (${TRANSITIONS.join(', ')})`);
  return Math.max(TRANSITION_MIN_S, Math.min(TRANSITION_MAX_S, d));
}

export function drawTransition(name, ctx, p, prev, next, opts = {}) {
  const fn = DRAWERS[name];
  if (!fn) throw new Error(`transition inconnue : ${name} (${TRANSITIONS.join(', ')})`);
  fn(ctx, clamp01(p), prev, next, opts || {});
}

export const TRANSITION_FNS = DRAWERS;
