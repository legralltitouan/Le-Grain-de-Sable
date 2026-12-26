// KIT_SPEC helpers — cache hors-écran déterministe et clés de bake par hash (FNV-1a 32 bits).
// Aucun appel à Math.random / Date.now : mêmes entrées -> mêmes clés et mêmes pixels.

export const KIT_SPEC_VERSION = 1;

export function hashString(str) {
  let h = 0x811c9dc5;
  for (let i = 0; i < str.length; i++) {
    h ^= str.charCodeAt(i);
    h = Math.imul(h, 0x01000193) >>> 0;
  }
  return h >>> 0;
}

export function hashHex(value) {
  return (value >>> 0).toString(16).padStart(8, '0');
}

function canonical(value) {
  if (value === null || value === undefined) return 'null';
  if (typeof value === 'number') return Number.isFinite(value) ? String(value) : 'NaN';
  if (typeof value === 'string' || typeof value === 'boolean') return JSON.stringify(value);
  if (Array.isArray(value)) return '[' + value.map(canonical).join(',') + ']';
  if (typeof value === 'object') {
    const keys = Object.keys(value).sort();
    return '{' + keys.map(k => JSON.stringify(k) + ':' + canonical(value[k])).join(',') + '}';
  }
  return JSON.stringify(String(value));
}

// Hash stable d'une liste de valeurs (objets sérialisés avec clés triées).
export function hashParts(...parts) {
  return hashHex(hashString(canonical(parts)));
}

// Clé de planche : [KIT_SPEC_VERSION, style, nom, params]. Toute variation de paramètre change la clé.
export function plateKey(style, name, params = {}) {
  return `${style}:${name}:${hashParts(KIT_SPEC_VERSION, style, name, params)}`;
}

// RNG déterministe (mulberry32) : même graine -> même suite.
export function mulberry32(seed) {
  let a = (seed >>> 0) || 1;
  return () => {
    a = (a + 0x6D2B79F5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

export function makeCanvas(w, h) {
  const c = document.createElement('canvas');
  c.width = Math.max(1, Math.round(w));
  c.height = Math.max(1, Math.round(h));
  return c;
}

// Cache LRU de canvas hors-écran, borné en octets (RGBA8 = 4 octets/pixel).
export class OffscreenCache {
  constructor({ maxBytes = 64 * 1024 * 1024 } = {}) {
    this.maxBytes = Math.max(0, maxBytes);
    this.bytes = 0;
    this.hits = 0;
    this.misses = 0;
    this.evictions = 0;
    this.entries = new Map(); // insertion order = LRU (le plus ancien en tête)
  }

  _touch(key, entry) {
    this.entries.delete(key);
    this.entries.set(key, entry);
  }

  _bytesOf(canvas) {
    return canvas.width * canvas.height * 4;
  }

  _evict(keepKey) {
    for (const [key, entry] of this.entries) {
      if (this.bytes <= this.maxBytes) break;
      if (key === keepKey) continue;
      this.entries.delete(key);
      this.bytes -= entry.bytes;
      this.evictions++;
    }
  }

  has(key) {
    return this.entries.has(key);
  }

  get(key, w, h, draw) {
    const width = Math.max(1, Math.round(w));
    const height = Math.max(1, Math.round(h));
    const found = this.entries.get(key);
    if (found && found.canvas.width === width && found.canvas.height === height) {
      this.hits++;
      this._touch(key, found);
      return found;
    }
    if (found) {
      this.entries.delete(key);
      this.bytes -= found.bytes;
    }
    this.misses++;
    const canvas = makeCanvas(width, height);
    const ctx = canvas.getContext('2d');
    if (ctx) draw(ctx, width, height);
    const entry = { key, canvas, bytes: this._bytesOf(canvas) };
    this.entries.set(key, entry);
    this.bytes += entry.bytes;
    this._evict(key);
    return entry;
  }

  delete(key) {
    const found = this.entries.get(key);
    if (!found) return false;
    this.entries.delete(key);
    this.bytes -= found.bytes;
    return true;
  }

  clear() {
    this.entries.clear();
    this.bytes = 0;
  }

  stats() {
    return {
      entries: this.entries.size,
      bytes: this.bytes,
      maxBytes: this.maxBytes,
      hits: this.hits,
      misses: this.misses,
      evictions: this.evictions,
    };
  }
}

const defaultCaches = new Map();

function cacheFor(style, cache) {
  if (cache) return cache;
  if (!defaultCaches.has(style)) defaultCaches.set(style, new OffscreenCache());
  return defaultCaches.get(style);
}

// Dessine (une seule fois) un sprite dans un canvas hors-écran indexé par hash de ses paramètres.
export function sprite(style, name, w, h, params, draw, cache = null) {
  const key = plateKey(style, name, { w, h, ...params });
  return cacheFor(style, cache).get(key, w, h, draw);
}

export function clearStyleCache(style) {
  const cache = defaultCaches.get(style);
  if (!cache) return false;
  cache.clear();
  return true;
}
