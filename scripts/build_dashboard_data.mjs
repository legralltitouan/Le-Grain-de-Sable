#!/usr/bin/env node
/**
 * Builds the minimal, leak-free static dataset for the GitHub Pages pilotage app:
 *   site/data/dashboard.json       (when DASHBOARD_PASSWORD is unset)
 *   site/data/dashboard.enc.json   (when DASHBOARD_PASSWORD is set — AES-256-GCM + PBKDF2)
 * Also copies style preview JPEGs and OFL fonts into site/assets/ so site/ is self-contained.
 */
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";

const ROOT = process.cwd();
const SITE_DIR = path.join(ROOT, "site");
const DATA_DIR = path.join(SITE_DIR, "data");
const PREVIEWS_DEST = path.join(SITE_DIR, "previews");
const FONTS_DEST = path.join(SITE_DIR, "fonts");

function readJson(rel, fallback) {
  const p = path.join(ROOT, rel);
  if (!fs.existsSync(p)) return fallback;
  return JSON.parse(fs.readFileSync(p, "utf-8"));
}

function copyDirFiles(srcDir, destDir, predicate) {
  if (!fs.existsSync(srcDir)) return;
  fs.mkdirSync(destDir, { recursive: true });
  for (const file of fs.readdirSync(srcDir)) {
    if (!predicate(file)) continue;
    fs.copyFileSync(path.join(srcDir, file), path.join(destDir, file));
  }
}

export function encryptPayload(jsonObj, password) {
  const salt = crypto.randomBytes(16);
  const iv = crypto.randomBytes(12);
  const iterations = 150000;
  const key = crypto.pbkdf2Sync(password, salt, iterations, 32, "sha256");
  const cipher = crypto.createCipheriv("aes-256-gcm", key, iv);
  const plaintext = Buffer.from(JSON.stringify(jsonObj), "utf-8");
  const encrypted = Buffer.concat([cipher.update(plaintext), cipher.final()]);
  const tag = cipher.getAuthTag();
  // Web Crypto AES-GCM expects ciphertext || authTag concatenated.
  const combined = Buffer.concat([encrypted, tag]);
  return {
    v: 1,
    alg: "AES-256-GCM",
    kdf: "PBKDF2-SHA256",
    iterations,
    salt: salt.toString("base64"),
    iv: iv.toString("base64"),
    ct: combined.toString("base64"),
  };
}

export function decryptPayload(envelope, password) {
  const salt = Buffer.from(envelope.salt, "base64");
  const iv = Buffer.from(envelope.iv, "base64");
  const combined = Buffer.from(envelope.ct, "base64");
  const tag = combined.subarray(combined.length - 16);
  const ct = combined.subarray(0, combined.length - 16);
  const key = crypto.pbkdf2Sync(password, salt, envelope.iterations, 32, "sha256");
  const decipher = crypto.createDecipheriv("aes-256-gcm", key, iv);
  decipher.setAuthTag(tag);
  const plain = Buffer.concat([decipher.update(ct), decipher.final()]).toString("utf-8");
  return JSON.parse(plain);
}

function sanitizeVideo(v) {
  // Strict allowlist — never emit raw logs, local paths, secrets, or emails.
  const id = typeof v.youtube_video_id === "string" ? v.youtube_video_id : null;
  const nowMs = Date.now();
  const publishAtMs = v.publish_at ? Date.parse(v.publish_at) : NaN;
  let status = "private";
  if (v.privacy === "public") status = "published";
  else if (Number.isFinite(publishAtMs) && publishAtMs > nowMs) status = "scheduled";
  else if (Number.isFinite(publishAtMs) && publishAtMs <= nowMs) status = "published";
  else if (v.privacy === "unlisted") status = "unlisted";

  return {
    run_id: String(v.run_id || ""),
    topic_key: String(v.topic_key || ""),
    topic_title: String(v.topic_title || ""),
    title: String(v.title || ""),
    youtube_video_id: id,
    youtube_url: typeof v.youtube_url === "string" ? v.youtube_url : id ? `https://youtu.be/${id}` : null,
    thumbnail_url: id ? `https://i.ytimg.com/vi/${id}/hqdefault.jpg` : null,
    status,
    privacy: String(v.privacy || "private"),
    publish_at: v.publish_at || null,
    published_at: v.published_at || null,
    duration_s: typeof v.duration_s === "number" ? v.duration_s : null,
    style: String(v.style || ""),
    voice: v.voice && typeof v.voice === "object"
      ? {
          model: String(v.voice.model || ""),
          voice: String(v.voice.voice || ""),
          language: String(v.voice.language || "fr"),
          speed: typeof v.voice.speed === "number" ? v.voice.speed : null,
        }
      : null,
    asr_score: typeof v.asr_score === "number" ? v.asr_score : null,
    loudness_lufs: typeof v.loudness_lufs === "number" ? v.loudness_lufs : null,
    true_peak_dbtp: typeof v.true_peak_dbtp === "number" ? v.true_peak_dbtp : null,
    sources: Array.isArray(v.sources)
      ? v.sources.filter((u) => typeof u === "string" && /^https:\/\//i.test(u)).slice(0, 8)
      : [],
  };
}

function buildDashboardData() {
  const cfg = readJson("config/channel.json", {});
  const rot = readJson("state/rotation.json", { cursor: 0, history: [] });
  const pub = readJson("state/published.json", { version: 2, videos: [] });
  const backlog = readJson("config/topic_backlog.json", { topics: [] });
  const analyticsRaw = readJson("state/analytics/latest.json", null);

  const stylesList = Array.isArray(cfg.style_rotation) ? cfg.style_rotation.map(String) : [];
  const cursor = typeof rot.cursor === "number" ? rot.cursor : 0;
  const nextIndex = stylesList.length ? ((cursor % stylesList.length) + stylesList.length) % stylesList.length : 0;

  const history = (Array.isArray(rot.history) ? rot.history : []).slice(-20).map((h) => ({
    run_id: String(h.run_id || ""),
    style: String(h.style || ""),
    mode: String(h.mode || ""),
    result: String(h.result || ""),
    at: String(h.at || ""),
  }));

  const analytics = analyticsRaw
    ? {
        status: String(analyticsRaw.status || "unavailable"),
        days: typeof analyticsRaw.days === "number" ? analyticsRaw.days : 7,
        totals: analyticsRaw.totals || null,
        by_style: Array.isArray(analyticsRaw.by_style) ? analyticsRaw.by_style : [],
        by_voice: Array.isArray(analyticsRaw.by_voice) ? analyticsRaw.by_voice : [],
        by_duration: Array.isArray(analyticsRaw.by_duration) ? analyticsRaw.by_duration : [],
      }
    : { status: "scope_missing", days: 7, totals: null, by_style: [], by_voice: [], by_duration: [] };

  return {
    generated_at: new Date().toISOString().replace(/\.\d{3}Z$/, "Z"),
    repo: "legralltitouan/Le-Grain-de-Sable",
    workflow_file: "shorts.yml",
    channel_name: String(cfg.channel?.name || "Chroniques du Mystère"),
    timezone: "Europe/Paris",
    crons_utc: ["17 6 * * *", "23 10 * * *", "19 13 * * *"],
    rotation: {
      cursor,
      updated_at: rot.updated_at || null,
      next_index: nextIndex,
      next_style: stylesList[nextIndex] || null,
      styles: stylesList.map((slug, index) => ({
        slug,
        index,
        is_next: index === nextIndex,
        preview: `./previews/style-${slug}.jpg`,
        has_kit: Boolean(cfg.kits && cfg.kits[slug]),
      })),
      history: history.reverse(),
    },
    videos: (Array.isArray(pub.videos) ? pub.videos : []).map(sanitizeVideo),
    backlog: (Array.isArray(backlog.topics) ? backlog.topics : []).slice(0, 12).map((t) => ({
      topic_key: String(t.topic_key || ""),
      topic_title: String(t.topic_title || ""),
      year: t.year ?? null,
      place: String(t.place || ""),
      recommended_style: String(t.recommended_style || ""),
      hook_angle: String(t.hook_angle || ""),
      sources: Array.isArray(t.sources) ? t.sources.filter((u) => /^https:\/\//i.test(String(u))) : [],
    })),
    analytics,
  };
}

function main() {
  fs.mkdirSync(DATA_DIR, { recursive: true });
  copyDirFiles(
    path.join(ROOT, "docs", "style-previews", "current"),
    PREVIEWS_DEST,
    (f) => f.startsWith("style-") && f.endsWith(".jpg")
  );
  copyDirFiles(
    path.join(ROOT, "assets", "fonts"),
    FONTS_DEST,
    (f) => f.endsWith(".ttf") || f.endsWith("-OFL.txt")
  );

  const payload = buildDashboardData();
  const password = (process.env.DASHBOARD_PASSWORD || "").trim();
  const plainPath = path.join(DATA_DIR, "dashboard.json");
  const encPath = path.join(DATA_DIR, "dashboard.enc.json");

  if (password) {
    const encrypted = encryptPayload(payload, password);
    fs.writeFileSync(encPath, JSON.stringify(encrypted, null, 2) + "\n", "utf-8");
    if (fs.existsSync(plainPath)) fs.unlinkSync(plainPath);
    console.log("[gds site] Encrypted dashboard written to site/data/dashboard.enc.json (AES-256-GCM)");
  } else {
    fs.writeFileSync(plainPath, JSON.stringify(payload, null, 2) + "\n", "utf-8");
    if (fs.existsSync(encPath)) fs.unlinkSync(encPath);
    console.log("[gds site] Filtered public dashboard written to site/data/dashboard.json");
  }
}

const isMain = process.argv[1] && path.resolve(process.argv[1]) === path.resolve(new URL(import.meta.url).pathname);
if (isMain) {
  main();
}
