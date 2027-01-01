// film.js — 1930s film post: 4:3 rounded film gate, gate weave, brightness flicker, scratches, dust, hairs, vignette
// Kit CI : le cadre arrondi, la vignette et l'ombre de bord floue sont peints UNE fois dans un overlay hors-écran
// (bakeOverlay) puis simplement composites a chaque image ; le filtre par image se limite a contrast(1.14)
// (le blur(0.55px) est retire : parite mesuree SSIM >= 0,9986 / PSNR >= 52,8 dB sur 5 images cles).
import { hash, vnoise, clamp } from '/core/lib.js';
export const GATE = { x: 240, y: 0, w: 1440, h: 1080, r: 28 };

export function bakeOverlay(w = 1920, h = 1080) {
  const { x, y, w: gw, h: gh, r } = GATE;
  const cv = document.createElement('canvas'); cv.width = w; cv.height = h;
  const go = cv.getContext('2d');
  // fond noir hors du cadre arrondi (meme clip que le composite d'origine)
  go.fillStyle = '#000'; go.fillRect(0, 0, w, h);
  go.globalCompositeOperation = 'destination-out';
  go.beginPath(); go.roundRect(x + .5, y - 4, gw - 1, gh + 8, r); go.fill();
  go.globalCompositeOperation = 'source-over';
  go.save();
  go.beginPath(); go.roundRect(x + .5, y - 4, gw - 1, gh + 8, r); go.clip();
  // vignette radiale fixe
  const vg = go.createRadialGradient(960, 540, 380, 960, 540, 900);
  vg.addColorStop(0, 'rgba(0,0,0,0)'); vg.addColorStop(.7, 'rgba(0,0,0,.18)'); vg.addColorStop(1, 'rgba(0,0,0,.62)');
  go.fillStyle = vg; go.fillRect(x, y, gw, gh);
  // ombre portee interieure du bord de gate (flou 6 px, calcule une seule fois)
  go.strokeStyle = 'rgba(0,0,0,.55)'; go.lineWidth = 14; go.filter = 'blur(6px)';
  go.beginPath(); go.roundRect(x, y - 4, gw, gh + 8, r); go.stroke(); go.filter = 'none';
  go.restore();
  return cv;
}

export function makeFilm(main) {
  const g = main.getContext('2d');
  const scene = document.createElement('canvas'); scene.width = 1920; scene.height = 1080;
  return { g, scene, sg: scene.getContext('2d'), overlay: bakeOverlay(1920, 1080) };
}

// t = seconds; o.jump = extra frame jump (at cuts); o.clean = gate only, no defects (for style-frame comparison)
export function post(F, t, o = {}) {
  const g = F.g, f = Math.floor(t * 24 + 1e-6);
  g.setTransform(1, 0, 0, 1, 0, 0); g.globalAlpha = 1; g.globalCompositeOperation = 'source-over';
  g.fillStyle = '#000'; g.fillRect(0, 0, 1920, 1080);
  // gate weave: low-frequency drift + occasional small jumps
  const wx = (vnoise(t * 1.3) - .5) * 2.4 + (hash(f * 7.1) > .985 ? (hash(f) - .5) * 5 : 0);
  const wy = (vnoise(t * 1.1 + 40) - .5) * 2.6 + (hash(f * 3.3) > .985 ? (hash(f + 9) - .5) * 6 : 0) + (o.jump || 0);
  const { x, y, w, h, r } = GATE;
  g.save();
  g.beginPath(); g.roundRect(x + .5, y - 4, w - 1, h + 8, r); g.clip();
  g.filter = 'contrast(1.14)';
  g.drawImage(F.scene, wx, wy);
  g.filter = 'none';
  if (!o.clean) {
    // brightness flicker (per frame)
    const fl = (hash(f * 1.618) - .5) * .08 + (vnoise(t * 3) - .5) * .04;
    if (fl > 0) { g.fillStyle = `rgba(255,252,240,${fl})`; g.fillRect(x, y, w, h); } else { g.fillStyle = `rgba(0,0,0,${-fl})`; g.fillRect(x, y, w, h); }
    // vertical scratches: 1–3 of them, drifting over a few frames
    const seg = Math.floor(t * 2.3);
    for (let i = 0; i < 3; i++) {
      if (hash(seg * 13.7 + i * 3.1) < .45) continue;
      const sx = x + hash(seg * 5.3 + i) * w + Math.sin(t * 7 + i) * 6, light = hash(seg + i * 9) > .4;
      g.strokeStyle = light ? 'rgba(245,242,230,.5)' : 'rgba(10,10,8,.45)'; g.lineWidth = .8 + hash(seg * 2 + i) * 1.4;
      g.beginPath(); const y0 = hash(seg * 3 + i) * h * .5; g.moveTo(sx, y0); g.lineTo(sx + (hash(f + i) - .5) * 3, y0 + h * (.4 + hash(seg + i * 5) * .6)); g.stroke();
    }
    // dust specks (different every frame)
    const nd = 3 + Math.floor(hash(f * 2.7) * 6);
    for (let i = 0; i < nd; i++) {
      const dx = x + hash(f * 11.1 + i * 1.7) * w, dy = y + hash(f * 17.3 + i * 2.9) * h, rr = .8 + hash(f + i * 4.4) * 2.8, dark = hash(f * 1.3 + i) > .35;
      g.fillStyle = dark ? 'rgba(12,11,10,.75)' : 'rgba(250,248,240,.7)';
      g.beginPath(); g.ellipse(dx, dy, rr * (1 + hash(i + f) * 1.5), rr, hash(i * 3 + f) * 3, 0, 7); g.fill();
    }
    // an occasional hair
    if (hash(Math.floor(t * 1.5) * 9.9) > .82) {
      const s0 = Math.floor(t * 1.5), hx = x + hash(s0 * 2.2) * w, hy = y + hash(s0 * 4.4) * h;
      g.strokeStyle = 'rgba(15,14,12,.6)'; g.lineWidth = 1.3; g.beginPath(); g.moveTo(hx, hy);
      for (let i = 1; i <= 8; i++) g.lineTo(hx + i * 7 + Math.sin(i * 1.3 + s0) * 8, hy + Math.sin(i * .9 + s0 * 2) * 10 + i * 3);
      g.stroke();
    }
  }
  g.restore();
  // overlay fixe : noir hors cadre + vignette + ombre de bord (bake unique au chargement)
  g.drawImage(F.overlay, 0, 0);
}
