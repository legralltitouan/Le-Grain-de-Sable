// KIT_SPEC — point d'import unique des helpers communs aux kits CI.
export {
  KIT_SPEC_VERSION,
  OffscreenCache,
  clearStyleCache,
  hashHex,
  hashParts,
  hashString,
  makeCanvas,
  mulberry32,
  plateKey,
  sprite,
} from './cache.js';
export {
  cachedGrain,
  hash2,
  makeGrainTexture,
  textureKey,
  uploadCanvasTexture,
  valueNoise1D,
  valueNoise2D,
} from './textures.js';
export { PAPER_DEFAULT, cachedPaper, makePaper, paperKey } from './paper.js';
export {
  TRANSITION_DURATIONS,
  TRANSITION_FNS,
  TRANSITION_MAX_S,
  TRANSITION_MIN_S,
  TRANSITIONS,
  drawTransition,
  transitionDuration,
} from './transitions.js';
