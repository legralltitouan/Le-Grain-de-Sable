#!/usr/bin/env node
/**
 * Anti-leak & AES-GCM round-trip verification test for site/data/dashboard*.json.
 */
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { decryptPayload, encryptPayload } from "./build_dashboard_data.mjs";

const ROOT = process.cwd();
const DATA_DIR = path.join(ROOT, "site", "data");

const FORBIDDEN_PATTERNS = [
  { name: "email", re: /[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}/ },
  { name: "github_pat", re: /\b(?:ghp_|github_pat_|gho_|ghs_)[A-Za-z0-9_]{12,}/ },
  { name: "google_api_key", re: /\bAIza[0-9A-Za-z\-_]{20,}/ },
  { name: "google_oauth_token", re: /\b(?:ya29\.|1\/\/)[0-9A-Za-z\-_.]{12,}/ },
  { name: "freebuff_transcript", re: /freebuff-transcript/i },
  { name: "windows_user_path", re: /[A-Za-z]:\\Users\\/i },
  { name: "unix_home_path", re: /\/(?:home|Users)\/[a-zA-Z0-9._-]+\// },
];

const plainPath = path.join(DATA_DIR, "dashboard.json");
const encPath = path.join(DATA_DIR, "dashboard.enc.json");

assert.ok(fs.existsSync(plainPath) || fs.existsSync(encPath), "Neither dashboard.json nor dashboard.enc.json exists.");

if (fs.existsSync(plainPath)) {
  const raw = fs.readFileSync(plainPath, "utf-8");
  for (const check of FORBIDDEN_PATTERNS) {
    assert.ok(!check.re.test(raw), `Leak detected in dashboard.json: ${check.name}`);
  }
  const parsed = JSON.parse(raw);
  assert.ok(parsed.rotation && Array.isArray(parsed.rotation.styles), "rotation.styles missing");
  assert.ok(Array.isArray(parsed.videos), "videos array missing");
  console.log("OK: dashboard.json passed all anti-leak checks.");
}

if (fs.existsSync(encPath)) {
  const env = JSON.parse(fs.readFileSync(encPath, "utf-8"));
  assert.equal(env.alg, "AES-256-GCM");
  assert.equal(env.kdf, "PBKDF2-SHA256");
  assert.ok(!fs.existsSync(plainPath), "Plaintext dashboard.json MUST NOT coexist with dashboard.enc.json.");
  console.log("OK: dashboard.enc.json envelope valid and plaintext absent.");
}

// Always verify AES-256-GCM round-trip compatibility
const sample = { ok: true, count: 2, title: "Le Grain de Sable" };
const sealed = encryptPayload(sample, "test-passphrase-2026");
assert.ok(!JSON.stringify(sealed).includes("Le Grain de Sable"), "Ciphertext leaked plaintext!");
const opened = decryptPayload(sealed, "test-passphrase-2026");
assert.deepEqual(opened, sample);
assert.throws(() => decryptPayload(sealed, "wrong-password"), "Wrong password must fail authentication tag.");
console.log("OK: AES-256-GCM encrypt/decrypt round-trip verified.");
