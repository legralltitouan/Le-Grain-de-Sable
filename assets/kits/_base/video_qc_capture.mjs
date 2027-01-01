// Helper opt-in pour video.mjs : capture les frames de reference de video_qc.py pendant
// l'unique boucle Chromium du rendu (evite un 2e demarrage Chromium et un 2e bake des planches).
//
// Utilisation (sans effet si outDir est vide ou absent) :
//   import { parseQcTimes, createQcFrameRecorder } from './assets/kits/_base/video_qc_capture.mjs';
//   const qcTimes = parseQcTimes(process.env.GDS_QC_TIMES || '', durationS);
//   const qcRecorder = createQcFrameRecorder({ outDir: process.env.GDS_QC_FRAMES_DIR || '', times: qcTimes, fps });
//   // dans la boucle d'images, apres avoir rendu t :
//   const match = qcRecorder.shouldCapture(t);
//   if (match) qcRecorder.recordBuffer(match, t, pngBuffer);
//   // en fin de rendu : qcRecorder.writeManifest();
//
// Cablage dans lemo-opuscar/core/render/video.mjs : les instants passes via GDS_QC_TIMES
// doivent etre calcules hors des fenetres +/- 0,25 s autour des coupes (via
// `video_qc.sample_times`), pour ne pas capturer une frame de transition.
//
// Le manifeste `film/out/qc_frames/qc_frames.json` est lu par `grain_de_sable.qc.video_qc`
// uniquement si aucune image de reference n'est fournie explicitement (mode opt-in).

import fs from 'node:fs';
import path from 'node:path';

export function parseQcTimes(raw, durationS = 48) {
  if (typeof raw === 'string' && raw.trim()) {
    const vals = raw
      .split(',')
      .map((s) => Number(s.trim()))
      .filter((n) => Number.isFinite(n) && n >= 0);
    if (vals.length > 0) return vals.sort((a, b) => a - b);
  }
  const d = Math.max(1, Number(durationS) || 48);
  return [0, d * 0.25, d * 0.5, d * 0.75, Math.max(0, d - 0.5)].map((v) => Number(v.toFixed(2)));
}

export function createQcFrameRecorder({ outDir, times, fps = 24 }) {
  const targets = Array.isArray(times) ? times.slice().sort((a, b) => a - b) : [];
  const captured = [];
  const done = new Set();
  const halfFrame = 0.5 / Math.max(1, fps);

  if (outDir) {
    fs.mkdirSync(outDir, { recursive: true });
  }

  return {
    shouldCapture(t) {
      if (!outDir) return null;
      for (let i = 0; i < targets.length; i++) {
        if (done.has(i)) continue;
        if (Math.abs(t - targets[i]) <= halfFrame || t >= targets[i]) {
          return { index: i, targetT: targets[i] };
        }
      }
      return null;
    },
    recordBuffer(match, actualT, pngBuffer) {
      if (!match || !outDir) return null;
      done.add(match.index);
      const filename = `qc_${String(match.index + 1).padStart(2, '0')}.png`;
      const fullPath = path.join(outDir, filename);
      fs.writeFileSync(fullPath, pngBuffer);
      const entry = {
        index: match.index + 1,
        target_t: Number(match.targetT.toFixed(3)),
        actual_t: Number(actualT.toFixed(3)),
        file: filename,
      };
      captured.push(entry);
      return entry;
    },
    writeManifest() {
      if (!outDir) return null;
      const manifestPath = path.join(outDir, 'qc_frames.json');
      const manifest = {
        version: 1,
        fps,
        count: captured.length,
        frames: captured,
      };
      fs.writeFileSync(manifestPath, JSON.stringify(manifest, null, 2) + '\n', 'utf-8');
      return manifestPath;
    },
  };
}
