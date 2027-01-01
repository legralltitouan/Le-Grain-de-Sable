/* Le Grain de Sable — tableau de bord statique (aucun framework, aucun secret au build) */
(() => {
  "use strict";

  const PARIS = "Europe/Paris";
  const TOKEN_KEY = "gds.github.pat";
  const DEFAULT_REPO = "legralltitouan/Le-Grain-de-Sable";
  const DEFAULT_WORKFLOW = "shorts.yml";

  const state = {
    data: null,
    encBlob: null,
    encrypted: false,
    runs: [],
    issues: [],
    githubError: "",
    selectedStyle: null,
    filters: { style: "all", status: "all", query: "" },
    token: "",
    countdownTimer: null,
    freshRunsTimer: null,
  };

  const $ = (id) => document.getElementById(id);

  const fmtNumber = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 1 });
  const fmtInt = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 0 });
  const parisDateTime = new Intl.DateTimeFormat("fr-FR", {
    timeZone: PARIS,
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
  const parisTime = new Intl.DateTimeFormat("fr-FR", {
    timeZone: PARIS,
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
  const parisDay = new Intl.DateTimeFormat("en-CA", {
    timeZone: PARIS,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  });

  function el(tag, attrs, children) {
    const node = document.createElement(tag);
    if (attrs) {
      for (const [key, value] of Object.entries(attrs)) {
        if (value === null || value === undefined || value === false) continue;
        if (key === "text") node.textContent = String(value);
        else if (key === "class") node.className = String(value);
        else if (key === "dataset") Object.assign(node.dataset, value);
        else if (key.startsWith("on") && typeof value === "function") node.addEventListener(key.slice(2), value);
        else node.setAttribute(key, value === true ? "" : String(value));
      }
    }
    if (children !== null && children !== undefined) {
      for (const child of [].concat(children)) {
        if (child === null || child === undefined || child === false) continue;
        node.append(child instanceof Node ? child : document.createTextNode(String(child)));
      }
    }
    return node;
  }

  function svgEl(tag, attrs) {
    const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
    if (attrs) {
      for (const [key, value] of Object.entries(attrs)) {
        if (value === null || value === undefined) continue;
        node.setAttribute(key, String(value));
      }
    }
    return node;
  }

  function safeHref(url, prefixes) {
    if (typeof url !== "string" || !url) return null;
    if (!prefixes.some((prefix) => url.startsWith(prefix))) return null;
    return url;
  }

  function cleanText(value) {
    if (value === null || value === undefined) return "";
    return String(value).replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/g, " ").trim();
  }

  function formatDate(iso, fallback = "—") {
    if (!iso) return fallback;
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return fallback;
    return parisDateTime.format(date);
  }

  function formatClock(iso) {
    if (!iso) return "—";
    const date = new Date(iso);
    if (Number.isNaN(date.getTime()) || date.getFullYear() <= 1970) return "—";
    return parisTime.format(date);
  }

  function dayKey(isoOrDate) {
    const date = isoOrDate instanceof Date ? isoOrDate : new Date(isoOrDate);
    if (Number.isNaN(date.getTime())) return "";
    return parisDay.format(date);
  }

  function formatDurationSeconds(totalSeconds) {
    const s = Math.max(0, Math.round(Number(totalSeconds) || 0));
    if (s < 60) return `${s} s`;
    const m = Math.floor(s / 60);
    const r = s % 60;
    return `${m} min ${String(r).padStart(2, "0")} s`;
  }

  function runDuration(run) {
    const start = Date.parse(run.created_at || "");
    if (Number.isNaN(start)) return "—";
    const inProgress = ["in_progress", "queued", "waiting", "requested", "pending"].includes(run.status);
    const end = inProgress ? Date.now() : Date.parse(run.updated_at || "");
    if (Number.isNaN(end)) return "—";
    return formatDurationSeconds((end - start) / 1000);
  }

  function styleShortName(slug, data) {
    const styles = (data && data.rotation && data.rotation.styles) || [];
    const found = styles.find((s) => s.slug === slug);
    if (found && found.label) return String(found.label).split(" — ")[0];
    return String(slug || "").replace(/-/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
  }

  function stylePreview(slug, data) {
    const styles = (data && data.rotation && data.rotation.styles) || [];
    const found = styles.find((s) => s.slug === slug);
    return found && found.preview ? found.preview : null;
  }

  function videoStatus(video) {
    const publishAt = video && video.publish_at ? Date.parse(video.publish_at) : NaN;
    if (!Number.isNaN(publishAt) && publishAt > Date.now() && video.privacy === "private") return "programmee";
    if (video && video.privacy === "private") return "privee";
    return "publiee";
  }

  const VIDEO_STATUS_LABELS = {
    programmee: "Programmée",
    publiee: "Publiée",
    privee: "Privée",
  };

  // --- Déchiffrement Web Crypto (AES-256-GCM + PBKDF2-SHA256) -------------------

  function b64ToBytes(text) {
    const raw = atob(String(text || ""));
    const out = new Uint8Array(raw.length);
    for (let i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
    return out;
  }

  async function decryptDashboard(blob, password) {
    if (!window.crypto || !window.crypto.subtle) {
      throw new Error("Web Crypto indisponible (contexte non sécurisé)");
    }
    const kdf = blob.kdf || {};
    const iterations = Number(kdf.iterations) || 200000;
    const salt = b64ToBytes(kdf.salt);
    const iv = b64ToBytes(blob.iv);
    const ciphertext = b64ToBytes(blob.ciphertext);
    const encoder = new TextEncoder();
    const baseKey = await crypto.subtle.importKey("raw", encoder.encode(password), "PBKDF2", false, ["deriveKey"]);
    const key = await crypto.subtle.deriveKey(
      { name: "PBKDF2", salt, iterations, hash: "SHA-256" },
      baseKey,
      { name: "AES-GCM", length: 256 },
      false,
      ["decrypt"],
    );
    const plain = await crypto.subtle.decrypt({ name: "AES-GCM", iv }, key, ciphertext);
    const parsed = JSON.parse(new TextDecoder().decode(plain));
    if (!parsed || typeof parsed !== "object") throw new Error("Données déchiffrées invalides");
    return parsed;
  }

  // --- Démarrage / verrouillage -------------------------------------------------

  function showFatal(message) {
    $("lock-screen").classList.add("hidden");
    $("app").classList.add("hidden");
    $("fatal").classList.remove("hidden");
    $("fatal-msg").textContent = message;
  }

  function showLockScreen(message) {
    $("app").classList.add("hidden");
    $("fatal").classList.add("hidden");
    $("lock-screen").classList.remove("hidden");
    const err = $("unlock-error");
    err.textContent = message || "";
    err.className = "form-msg error";
    setTimeout(() => $("unlock-password").focus(), 30);
  }

  function clearDashboardDom() {
    for (const id of [
      "hero-facts",
      "safety-nets",
      "next-style-card",
      "rotation-timeline",
      "rotation-history",
      "runs-list",
      "alerts-list",
      "videos-grid",
      "stats-content",
    ]) {
      const node = $(id);
      if (node) node.replaceChildren();
    }
    if (state.countdownTimer) clearInterval(state.countdownTimer);
    if (state.freshRunsTimer) clearTimeout(state.freshRunsTimer);
    state.countdownTimer = null;
    state.freshRunsTimer = null;
    state.selectedStyle = null;
    state.runs = [];
    state.issues = [];
    state.githubError = "";
    state.data = null;
  }

  function lockDashboard() {
    clearDashboardDom();
    showLockScreen("");
    $("unlock-password").value = "";
    $("lock-btn").classList.add("hidden");
  }

  async function onUnlockSubmit(event) {
    event.preventDefault();
    if (!state.encBlob) {
      showLockScreen("Fichier chiffré introuvable.");
      return;
    }
    const password = $("unlock-password").value;
    if (!password) return;
    const button = $("unlock-btn");
    const err = $("unlock-error");
    button.disabled = true;
    button.textContent = "Déchiffrement…";
    err.textContent = "";
    try {
      const data = await decryptDashboard(state.encBlob, password);
      $("unlock-password").value = "";
      showDashboard(data, true);
    } catch (error) {
      err.textContent = "Mot de passe incorrect ou fichier illisible.";
      $("unlock-password").select();
    } finally {
      button.disabled = false;
      button.textContent = "Déverrouiller";
    }
  }

  async function init() {
    bindStaticEvents();
    try {
      const encRes = await fetch("data/dashboard.enc.json", { cache: "no-store" });
      if (encRes.ok) {
        let blob = null;
        try {
          blob = await encRes.json();
        } catch (error) {
          blob = null;
        }
        if (blob && blob.ciphertext) {
          state.encBlob = blob;
          state.encrypted = true;
          showLockScreen("");
          return;
        }
      }
      const pubRes = await fetch("data/dashboard.json", { cache: "no-store" });
      if (!pubRes.ok) {
        showFatal("Aucune donnée publiée (data/dashboard.json ou data/dashboard.enc.json introuvable). Relance le workflow Dashboard Pages.");
        return;
      }
      const data = await pubRes.json();
      state.encrypted = false;
      state.encBlob = null;
      showDashboard(data, false);
    } catch (error) {
      showFatal("Impossible de charger les données du tableau de bord : " + (error && error.message ? error.message : "erreur réseau"));
    }
  }

  function showDashboard(data, encrypted) {
    state.data = data || {};
    state.encrypted = Boolean(encrypted);
    $("lock-screen").classList.add("hidden");
    $("fatal").classList.add("hidden");
    $("app").classList.remove("hidden");
    $("lock-btn").classList.toggle("hidden", !encrypted);

    const channel = state.data.channel || {};
    const name = cleanText(channel.name) || "Le Grain de Sable";
    document.title = name + " — Tableau de bord";
    $("brand-name").textContent = name;
    $("channel-name").textContent = name;
    $("channel-tone").textContent = cleanText(channel.tone) || "Faits divers, affaires classées et mystères documentés.";
    $("generated-at").textContent = "Généré le " + formatDate(state.data.generated_at);
    $("footer-meta").textContent = (encrypted ? "Mode chiffré · AES-256-GCM" : "Mode public") + " · " + repoSlug();

    renderHeroFacts();
    renderRotation();
    populateFilters();
    renderVideos();
    renderStats();
    renderLaunchForm();
    bindFilters();
    renderSafetyNets();
    updateCountdown();
    if (state.countdownTimer) clearInterval(state.countdownTimer);
    state.countdownTimer = setInterval(updateCountdown, 1000);
    renderDayStatus();
    renderRuns();
    renderAlerts();
    loadGithubData();
  }

  function repoSlug() {
    const repo = state.data && state.data.repo ? state.data.repo : {};
    return cleanText(repo.full_name) || DEFAULT_REPO;
  }

  function workflowFile() {
    const repo = state.data && state.data.repo ? state.data.repo : {};
    return cleanText(repo.workflow_file) || DEFAULT_WORKFLOW;
  }

  function githubActionsUrl() {
    return `https://github.com/${repoSlug()}/actions/workflows/${workflowFile()}`;
  }

  function renderHeroFacts() {
    const box = $("hero-facts");
    box.replaceChildren();
    const fmt = state.data.format || {};
    const voice = state.data.voice || {};
    const limits = state.data.limits || {};
    const facts = [];
    if (fmt.width && fmt.height) facts.push(`${fmt.width}×${fmt.height} · ${fmt.fps || 24} i/s`);
    if (fmt.duration_min_s && fmt.duration_max_s) facts.push(`${fmt.duration_min_s}–${fmt.duration_max_s} s · cible ${fmt.duration_target_s || "—"} s`);
    if (voice.voice) facts.push(`Voix ${voice.voice}`);
    if (limits.min_sources) facts.push(`${limits.min_sources} sources min.`);
    const rotation = state.data.rotation || {};
    if (rotation.rotation && rotation.rotation.length) facts.push(`${rotation.rotation.length} styles en rotation`);
    for (const fact of facts) box.append(el("span", { class: "fact-chip", text: fact }));
  }

  // --- En-tête : statut du jour, compte à rebours, filets ----------------------

  function crons() {
    const raw = state.data && Array.isArray(state.data.crons) ? state.data.crons : [];
    if (raw.length) return raw;
    return [
      { id: "principal", role: "principal", cron: "17 6 * * *", label: "Lancement principal" },
      { id: "filet1", role: "filet1", cron: "23 10 * * *", label: "Filet de sécurité n°1" },
      { id: "filet2", role: "filet2", cron: "19 13 * * *", label: "Filet de sécurité n°2" },
    ];
  }

  function parseCron(cron) {
    const parts = cleanText(cron).split(/\s+/);
    if (parts.length < 5) return null;
    const minute = Number(parts[0]);
    const hour = Number(parts[1]);
    if (!Number.isInteger(minute) || !Number.isInteger(hour)) return null;
    if (minute < 0 || minute > 59 || hour < 0 || hour > 23) return null;
    return { minute, hour };
  }

  function nextOccurrence(cron, now) {
    const parsed = parseCron(cron);
    if (!parsed) return null;
    const nowMs = now.getTime();
    for (let offset = 0; offset <= 2; offset++) {
      const candidate = new Date(
        Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate() + offset, parsed.hour, parsed.minute, 0, 0),
      );
      if (candidate.getTime() > nowMs + 200) return candidate;
    }
    return null;
  }

  function nextCronInfo(now) {
    let best = null;
    for (const item of crons()) {
      const date = nextOccurrence(item.cron, now);
      if (!date) continue;
      if (!best || date.getTime() < best.date.getTime()) {
        best = { date, item };
      }
    }
    return best;
  }

  function formatCountdown(ms) {
    const total = Math.max(0, Math.ceil(ms / 1000));
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const s = total % 60;
    return [h, m, s].map((v) => String(v).padStart(2, "0")).join(":");
  }

  function updateCountdown() {
    if (!state.data) return;
    const now = new Date();
    const next = nextCronInfo(now);
    if (!next) {
      $("countdown").textContent = "--:--:--";
      $("next-cron-label").textContent = "Crons indisponibles";
      return;
    }
    $("countdown").textContent = formatCountdown(next.date.getTime() - now.getTime());
    const role = cleanText(next.item.label) || (next.item.role === "principal" ? "Lancement principal" : next.item.label || "");
    $("next-cron-label").textContent = `${role} · ${parisTime.format(next.date)} (Europe/Paris) · ${cleanText(next.item.cron)} UTC`;
  }

  function badgeForRun(run) {
    const status = String(run.status || "");
    if (["in_progress", "queued", "waiting", "requested", "pending"].includes(status)) {
      return { cls: "badge-run", label: status === "in_progress" ? "EN COURS" : "EN FILE", pulse: true };
    }
    const conclusion = String(run.conclusion || "");
    if (conclusion === "success") return { cls: "badge-ok", label: "OK" };
    const alertText = state.issues
      .filter((i) => i.state === "open")
      .map((i) => `${i.title || ""} ${i.body || ""}`)
      .join(" ")
      .toLowerCase();
    const runText = `${run.display_title || ""} ${run.name || ""}`.toLowerCase();
    if (/quota|code 42/.test(runText) || /quota[^.]{0,80}(code )?42|(code )?42[^.]{0,80}quota/.test(alertText)) {
      return { cls: "badge-quota", label: "QUOTA (42)" };
    }
    if (/timeout|code 43/.test(runText) || /timeout[^.]{0,80}(code )?43|(code )?43[^.]{0,80}timeout/.test(alertText)) {
      return { cls: "badge-timeout", label: "TIMEOUT (43)" };
    }
    if (conclusion === "cancelled") return { cls: "badge-fail", label: "ANNULÉ" };
    return { cls: "badge-fail", label: "ÉCHEC" };
  }

  function renderDayStatus() {
    if (!state.data) return;
    const today = dayKey(new Date());
    const todayRuns = state.runs
      .filter((r) => r.created_at && dayKey(r.created_at) === today)
      .sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at));
    const latest = todayRuns[0];
    const openAlertToday = state.issues.some(
      (i) => i.state === "open" && dayKey(i.updated_at || i.created_at) === today,
    );
    const videos = state.data.videos || [];
    const publishedToday = videos.find((v) => v.published_at && dayKey(v.published_at) === today);
    const scheduledToday = videos.find((v) => v.publish_at && dayKey(v.publish_at) === today);

    let cls = "is-wait";
    let label = "En attente";
    let detail = "Aucune activité aujourd'hui — le prochain cron prend le relais.";

    if (latest && ["in_progress", "queued", "waiting", "requested", "pending"].includes(latest.status)) {
      cls = "is-run";
      label = "En cours";
      detail = `Run #${latest.run_number || "?"} · ${runDuration(latest)}`;
    } else if (latest && latest.conclusion && !["success", "cancelled", "skipped"].includes(latest.conclusion)) {
      cls = "is-fail";
      label = "Échec";
      detail = `Dernier run #${latest.run_number || "?"} · ${badgeForRun(latest).label}`;
    } else if (openAlertToday && todayRuns.length === 0) {
      cls = "is-fail";
      label = "Échec";
      detail = "Alerte pipeline ouverte aujourd'hui.";
    } else if (publishedToday) {
      cls = "is-ok";
      label = "Publié";
      detail = publishedToday.title + " · " + formatClock(publishedToday.published_at);
    } else if (latest && latest.conclusion === "success") {
      cls = "is-ok";
      label = "Publié";
      detail = `Run #${latest.run_number || "?"} terminé avec succès.`;
    } else if (scheduledToday) {
      cls = "is-wait";
      label = "En attente";
      detail = "Publication programmée aujourd'hui à " + formatClock(scheduledToday.publish_at) + ".";
    }

    const pill = $("day-status");
    pill.className = "status-pill " + cls;
    pill.replaceChildren(
      el("span", { class: "dot" }),
      el("span", { class: "status-label", text: label }),
    );
    $("day-detail").textContent = detail;
  }

  function nextSafetyStatus() {
    if (!state.data) return { cls: "is-warn", text: "initialisation" };
    const today = dayKey(new Date());
    const openAlert = state.issues.some((i) => i.state === "open");
    if (openAlert) return { cls: "is-bad", text: "alerte ouverte" };
    const failedToday = state.runs.some(
      (r) =>
        r.created_at &&
        dayKey(r.created_at) === today &&
        r.conclusion &&
        !["success", "cancelled", "skipped"].includes(r.conclusion),
    );
    if (failedToday) return { cls: "is-warn", text: "vigilance" };
    if (state.githubError && state.runs.length === 0) return { cls: "is-warn", text: "statut non vérifié" };
    return { cls: "is-ok", text: "armé" };
  }

  function renderSafetyNets() {
    if (!state.data) return;
    const box = $("safety-nets");
    box.replaceChildren();
    const now = new Date();
    const nets = Array.isArray(state.data.securite) && state.data.securite.length
      ? state.data.securite
      : [
          { id: "filet1", cron: "23 10 * * *", label: "Filet n°1" },
          { id: "filet2", cron: "19 13 * * *", label: "Filet n°2" },
        ];
    const status = nextSafetyStatus();
    for (const net of nets) {
      const next = nextOccurrence(net.cron, now);
      const when = next ? `${parisTime.format(next)} (Paris)` : "—";
      box.append(
        el("span", { class: "safety-chip " + status.cls }, [
          el("span", { class: "dot" }),
          el("strong", { text: cleanText(net.label) || cleanText(net.id) }),
          el("span", { class: "safety-time", text: `prochain ${when} · ${cleanText(net.cron)} UTC` }),
          el("span", { class: "badge", text: status.text }),
        ]),
      );
    }
  }

  // --- GitHub Actions (API publique, lecture seule) -----------------------------

  async function loadGithubData() {
    if (!state.data) return;
    const repo = repoSlug();
    const headers = { Accept: "application/vnd.github+json" };
    state.githubError = "";
    try {
      const [runsRes, issuesRes] = await Promise.all([
        fetch(`https://api.github.com/repos/${repo}/actions/workflows/${workflowFile()}/runs?per_page=15`, { headers }),
        fetch(`https://api.github.com/repos/${repo}/issues?labels=pipeline-alert&state=all&per_page=10`, { headers }),
      ]);
      if (runsRes.ok) {
        const payload = await runsRes.json();
        state.runs = Array.isArray(payload.workflow_runs) ? payload.workflow_runs : [];
      } else {
        state.githubError = `API GitHub : HTTP ${runsRes.status}`;
      }
      if (issuesRes.ok) {
        const payload = await issuesRes.json();
        state.issues = Array.isArray(payload) ? payload.filter((item) => !item.pull_request) : [];
      }
    } catch (error) {
      state.githubError = "API GitHub indisponible";
    }
    if (!state.data) return;
    renderRuns();
    renderAlerts();
    renderDayStatus();
    renderSafetyNets();
  }

  function renderRuns() {
    if (!state.data) return;
    const box = $("runs-list");
    box.replaceChildren();
    const note = $("runs-note");
    const link = $("actions-link");
    link.href = githubActionsUrl();
    if (state.runs.length === 0) {
      note.textContent = state.githubError
        ? `${state.githubError} — dépôt privé ou limite de l'API publique. Ouvre GitHub Actions pour le détail.`
        : "Aucun run récent accessible pour le moment.";
      return;
    }
    note.textContent = "";
    const eventLabels = { schedule: "cron", workflow_dispatch: "manuel", workflow_run: "auto", push: "push" };
    for (const run of state.runs.slice(0, 8)) {
      const badge = badgeForRun(run);
      const href = safeHref(run.html_url, ["https://github.com/"]);
      const title = cleanText(run.display_title || run.name || `Run #${run.run_number || "?"}`);
      const titleNode = href
        ? el("a", { class: "run-title", href, target: "_blank", rel: "noopener", text: title })
        : el("span", { class: "run-title", text: title });
      const meta = el("div", { class: "run-meta" }, [
        el("span", { text: "#" + (run.run_number || "?") }),
        el("span", { text: formatDate(run.created_at) }),
        el("span", { text: formatDurationSeconds(runDurationSeconds(run)) }),
        el("span", { text: eventLabels[run.event] || cleanText(run.event) || "run" }),
      ]);
      box.append(
        el("div", { class: "run-row" }, [
          el("div", { class: "run-main" }, [titleNode, meta]),
          el("span", { class: "badge run-badge " + badge.cls }, [
            badge.pulse ? el("span", { class: "dot" }) : null,
            el("span", { text: badge.label }),
          ]),
        ]),
      );
    }
  }

  function runDurationSeconds(run) {
    const start = Date.parse(run.created_at || "");
    if (Number.isNaN(start)) return 0;
    const inProgress = ["in_progress", "queued", "waiting", "requested", "pending"].includes(run.status);
    const end = inProgress ? Date.now() : Date.parse(run.updated_at || "");
    if (Number.isNaN(end)) return 0;
    return (end - start) / 1000;
  }

  function renderAlerts() {
    if (!state.data) return;
    const box = $("alerts-list");
    box.replaceChildren();
    if (state.issues.length === 0) {
      box.append(
        el("div", { class: "alert-card is-closed" }, [
          el("div", { class: "alert-head" }, [
            el("strong", { text: "Aucune alerte pipeline" }),
            el("span", { class: "badge badge-ok", text: "OK" }),
          ]),
          el("p", { class: "alert-body", text: state.githubError ? "Historique des issues indisponible sans jeton." : "Le pipeline est sain : aucune issue pipeline-alert ouverte ou récente." }),
        ]),
      );
      return;
    }
    for (const issue of state.issues.slice(0, 5)) {
      const isOpen = issue.state === "open";
      const href = safeHref(issue.html_url, ["https://github.com/"]);
      const excerpt = cleanText(issue.body || "").replace(/\s+/g, " ").slice(0, 180);
      const titleNode = href
        ? el("a", { href, target: "_blank", rel: "noopener", text: cleanText(issue.title) || "pipeline-alert" })
        : el("strong", { text: cleanText(issue.title) || "pipeline-alert" });
      box.append(
        el("div", { class: "alert-card" + (isOpen ? "" : " is-closed") }, [
          el("div", { class: "alert-head" }, [
            el("span", { class: "alert-head" }, [titleNode]),
            el("span", { class: "badge " + (isOpen ? "badge-fail" : "badge-ok"), text: isOpen ? "OUVERTE" : "FERMÉE" }),
          ]),
          el("span", { class: "muted small", text: formatDate(issue.updated_at || issue.created_at) }),
          excerpt ? el("p", { class: "alert-body", text: excerpt + (cleanText(issue.body || "").length > 180 ? "…" : "") }) : null,
        ]),
      );
    }
  }

  // --- Rotation et prochain style ------------------------------------------------

  function renderRotation() {
    if (!state.data) return;
    const rotation = state.data.rotation || {};
    const styles = Array.isArray(rotation.styles) ? rotation.styles : [];
    const nextStyle = cleanText(rotation.next_style) || (styles[0] && styles[0].slug) || "";
    if (!state.selectedStyle || !styles.some((s) => s.slug === state.selectedStyle)) {
      state.selectedStyle = nextStyle;
    }
    const selected = styles.find((s) => s.slug === state.selectedStyle) || styles[0];
    $("rotation-cursor").textContent = styles.length
      ? `Curseur ${(Number(rotation.next_index) || 0) + 1} / ${styles.length}`
      : "Aucun style";

    const card = $("next-style-card");
    card.replaceChildren();
    if (!selected) {
      card.append(el("div", { class: "empty-state" }, [el("p", { text: "Rotation indisponible." })]));
    } else {
      const poster = el("div", { class: "next-style__poster" });
      poster.append(posterImage(selected.preview, selected.slug));
      const isNext = selected.slug === nextStyle;
      const shortLabel = String(selected.label || "").split(" — ")[0];
      const subLabel = String(selected.label || "").includes(" — ") ? String(selected.label).split(" — ").slice(1).join(" — ") : "";
      card.append(
        el("div", { class: "next-style" }, [
          poster,
          el("div", { class: "next-style__info" }, [
            el("span", { class: "eyebrow", text: isNext ? "Prochain style de la rotation" : "Aperçu du style" }),
            el("span", { class: "next-style__name", text: shortLabel || selected.slug }),
            subLabel ? el("span", { class: "muted small", text: subLabel }) : null,
            el("span", { class: "next-style__slug", text: selected.slug }),
            el("span", { class: "next-style__position", text: `Position ${selected.position || "?"} sur ${styles.length} · prochain : ${rotation.next_style || "—"}` }),
          ]),
        ]),
      );
    }

    const timeline = $("rotation-timeline");
    timeline.replaceChildren();
    for (const style of styles) {
      const isNext = style.slug === nextStyle;
      const node = el(
        "button",
        {
          type: "button",
          class: "style-node" + (isNext ? " is-active" : "") + (style.slug === selected.slug ? " is-selected" : ""),
          title: `${style.position || ""}. ${style.label || style.slug}`,
          "aria-pressed": style.slug === selected.slug ? "true" : "false",
          onclick: () => {
            state.selectedStyle = style.slug;
            renderRotation();
          },
        },
        [
          el("span", { class: "style-node__thumb" }, [
            el("span", { class: "style-node__pos", text: String(style.position || "") }),
            posterImage(style.preview, style.slug),
            isNext ? el("span", { class: "style-node__next", text: "suivant" }) : null,
          ]),
          el("span", { class: "style-node__label", text: String(style.label || style.slug).split(" — ")[0] }),
        ],
      );
      timeline.append(node);
    }

    const history = $("rotation-history");
    history.replaceChildren();
    const rows = Array.isArray(rotation.history) ? rotation.history : [];
    if (rows.length === 0) {
      history.append(el("p", { class: "muted small", text: "Aucun tour enregistré." }));
      return;
    }
    for (const row of rows) {
      const result = cleanText(row.result) || "autre";
      const badgeCls = result === "published" ? "badge-published" : result === "dry-run" ? "badge-dry-run" : "badge-privee";
      const label = result === "published" ? "publié" : result === "dry-run" ? "dry-run" : result;
      history.append(
        el("div", { class: "history-row" }, [
          el("span", { class: "history-date", text: formatDate(row.at, "—") }),
          el("span", { class: "history-style", text: cleanText(row.style) || "—" }),
          el("span", { class: "badge " + badgeCls, text: label }),
        ]),
      );
    }
  }

  function posterImage(src, slug, altText) {
    const fragment = document.createDocumentFragment();
    const fallback = el("div", { class: "poster-fallback", text: String(slug || "◈").slice(0, 1).toUpperCase() || "◈" });
    const safeSrc = typeof src === "string" && /^[A-Za-z0-9_./-]+\.(jpg|jpeg|png|webp)$/i.test(src) ? src : null;
    if (!safeSrc) {
      fragment.append(fallback);
      return fragment;
    }
    const img = el("img", { src: safeSrc, alt: altText || `Aperçu ${slug || ""}`, loading: "lazy", decoding: "async" });
    img.addEventListener("error", () => {
      img.remove();
      fallback.classList.remove("hidden");
    });
    fallback.classList.add("hidden");
    fragment.append(img, fallback);
    return fragment;
  }

  // --- Catalogue des vidéos ------------------------------------------------------

  function populateFilters() {
    if (!state.data) return;
    const select = $("filter-style");
    const current = state.filters.style || "all";
    const options = new Map();
    for (const style of (state.data.rotation && state.data.rotation.styles) || []) {
      if (style && style.slug) options.set(style.slug, String(style.label || style.slug).split(" — ")[0]);
    }
    for (const video of state.data.videos || []) {
      if (video && video.style && !options.has(video.style)) options.set(video.style, styleShortName(video.style, state.data));
    }
    select.replaceChildren(el("option", { value: "all", text: "Tous les styles" }));
    for (const [slug, label] of [...options.entries()].sort((a, b) => a[1].localeCompare(b[1], "fr"))) {
      select.append(el("option", { value: slug, text: `${label} · ${slug}` }));
    }
    select.value = options.has(current) || current === "all" ? current : "all";
    state.filters.style = select.value;
    $("filter-status").value = state.filters.status || "all";
    $("search-videos").value = state.filters.query || "";
  }

  function bindFilters() {
    if (bindFilters.bound) return;
    bindFilters.bound = true;
    $("filter-style").addEventListener("change", (event) => {
      state.filters.style = event.target.value;
      renderVideos();
    });
    $("filter-status").addEventListener("change", (event) => {
      state.filters.status = event.target.value;
      renderVideos();
    });
    $("search-videos").addEventListener("input", (event) => {
      state.filters.query = event.target.value;
      renderVideos();
    });
    $("reset-filters").addEventListener("click", () => {
      state.filters = { style: "all", status: "all", query: "" };
      populateFilters();
      renderVideos();
    });
  }

  function filteredVideos() {
    const videos = state.data && Array.isArray(state.data.videos) ? state.data.videos : [];
    const query = cleanText(state.filters.query).toLowerCase();
    return videos.filter((video) => {
      if (state.filters.style !== "all" && video.style !== state.filters.style) return false;
      if (state.filters.status !== "all" && videoStatus(video) !== state.filters.status) return false;
      if (!query) return true;
      const haystack = [
        video.title,
        video.topic_title,
        video.topic_key,
        video.style,
        video.voice && video.voice.voice,
        video.run_id,
      ]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();
      return haystack.includes(query);
    });
  }

  function formatMetric(number, suffix, digits = 2) {
    if (typeof number !== "number" || !Number.isFinite(number)) return "—";
    return `${number.toFixed(digits)}${suffix ? " " + suffix : ""}`;
  }

  function videoCard(video) {
    const status = videoStatus(video);
    const statusLabel = VIDEO_STATUS_LABELS[status] || status;
    const styleLabel = styleShortName(video.style, state.data);

    const thumb = el("div", { class: "video-thumb" });
    thumb.append(
      el("span", { class: "badge video-badge badge-" + status, text: statusLabel }),
      videoThumbImage(video),
      el("span", { class: "video-play", text: "▶", "aria-hidden": "true" }),
    );

    const safeVideoUrl = safeHref(video.youtube_url, ["https://youtu.be/", "https://www.youtube.com/", "https://youtube.com/"]);
    const title = cleanText(video.title) || "(sans titre)";
    const titleNode = safeVideoUrl
      ? el("a", { class: "video-title", href: safeVideoUrl, target: "_blank", rel: "noopener", text: title })
      : el("span", { class: "video-title", text: title });

    const meta = el("div", { class: "video-meta" }, [
      video.style ? el("span", { class: "chip", text: styleLabel }) : null,
      video.voice && video.voice.voice ? el("span", { class: "chip", text: "voix " + cleanText(video.voice.voice) }) : null,
      typeof video.duration_s === "number" ? el("span", { class: "chip", text: video.duration_s.toFixed(1) + " s" }) : null,
    ]);

    const dateLabel = video.published_at
      ? "Publié le " + formatDate(video.published_at)
      : video.publish_at
        ? "Programmé le " + formatDate(video.publish_at)
        : "Date inconnue";

    const metrics = el("div", { class: "metrics" }, [
      el("div", { class: "metric" }, [el("span", { text: "Score ASR" }), el("strong", { text: formatMetric(video.asr_score, "", 3) })]),
      el("div", { class: "metric" }, [el("span", { text: "Loudness" }), el("strong", { text: formatMetric(video.loudness_lufs, "LUFS", 1) })]),
      el("div", { class: "metric" }, [el("span", { text: "True peak" }), el("strong", { text: formatMetric(video.true_peak_dbfs, "dBTP", 1) })]),
    ]);

    const detailsBody = el("div", { class: "details-body" });
    const detailGrid = el("dl", { class: "detail-grid" });
    const detailItems = [
      ["Sujet", cleanText(video.topic_title) || "—"],
      ["Clé", cleanText(video.topic_key) || "—"],
      ["Run", cleanText(video.run_id) || "—"],
      ["Visibilité", cleanText(video.privacy) || "—"],
      ["Publication programmée", formatDate(video.publish_at)],
      ["Publié le", formatDate(video.published_at)],
      ["Sources", String(video.sources_count || (Array.isArray(video.sources) ? video.sources.length : 0))],
      ["Voix", video.voice ? [video.voice.voice, video.voice.model].filter(Boolean).join(" · ") || "—" : "—"],
    ];
    for (const [term, value] of detailItems) {
      detailGrid.append(el("div", null, [el("dt", { text: term }), el("dd", { text: value })]));
    }
    detailsBody.append(detailGrid);

    const sources = Array.isArray(video.sources) ? video.sources : [];
    if (sources.length) {
      const list = el("div", { class: "source-list" });
      for (const source of sources) {
        const href = safeHref(source, ["https://"]);
        if (!href) continue;
        list.append(el("a", { href, target: "_blank", rel: "noopener", text: href }));
      }
      if (list.childNodes.length) detailsBody.append(el("div", null, [el("span", { class: "eyebrow", text: "Sources" }), list]));
    }
    detailsBody.append(
      safeVideoUrl
        ? el("a", { href: safeVideoUrl, target: "_blank", rel: "noopener", text: "Ouvrir sur YouTube ↗" })
        : el("span", { class: "muted", text: "Aucun identifiant YouTube enregistré." }),
    );
    const details = el("details", { class: "details" }, [el("summary", { text: "Détails" }), detailsBody]);

    return el("article", { class: "video-card" }, [
      thumb,
      el("div", { class: "video-body" }, [
        titleNode,
        video.topic_title ? el("p", { class: "video-sub", text: cleanText(video.topic_title) }) : null,
        meta,
        el("span", { class: "video-date", text: dateLabel }),
        metrics,
        details,
      ]),
    ]);
  }

  function videoThumbImage(video) {
    const fragment = document.createDocumentFragment();
    const fallback = el("div", { class: "poster-fallback", text: String(video.style || "◈").slice(0, 1).toUpperCase() });
    fallback.classList.add("hidden");
    const sources = [];
    if (video.thumbnail_url && /^https:\/\/i\.ytimg\.com\/vi\/[A-Za-z0-9_-]+\/hqdefault\.jpg$/.test(video.thumbnail_url)) {
      sources.push(video.thumbnail_url);
    }
    const preview = stylePreview(video.style, state.data);
    if (preview) sources.push(preview);
    if (sources.length === 0) {
      fallback.classList.remove("hidden");
      fragment.append(fallback);
      return fragment;
    }
    let index = 0;
    const img = el("img", { src: sources[0], alt: "Vignette — " + cleanText(video.title), loading: "lazy", decoding: "async" });
    img.addEventListener("error", () => {
      index += 1;
      if (index < sources.length) {
        img.src = sources[index];
      } else {
        img.remove();
        fallback.classList.remove("hidden");
      }
    });
    fragment.append(img, fallback);
    return fragment;
  }

  function renderVideos() {
    if (!state.data) return;
    const grid = $("videos-grid");
    grid.replaceChildren();
    const videos = filteredVideos();
    $("videos-count").textContent = String(videos.length);
    $("videos-empty").classList.toggle("hidden", videos.length > 0);
    for (const video of videos) grid.append(videoCard(video));
  }

  // --- Statistiques ---------------------------------------------------------------

  function renderStats() {
    if (!state.data) return;
    const analytics = state.data.analytics || {};
    const statusChip = $("analytics-status");
    const content = $("stats-content");
    content.replaceChildren();
    const available = Boolean(analytics.available);
    const status = cleanText(analytics.status) || "absent";
    statusChip.textContent = available ? status : "absent";

    if (!available || status !== "ok") {
      let title = "Les statistiques arrivent bientôt";
      let text = "Aucune donnée Analytics n'est disponible pour le moment. Le workflow Analytics collecte les métriques chaque lundi (lecture seule) et écrit state/analytics/latest.json.";
      if (status === "scope_missing") {
        title = "Scope YouTube Analytics à activer";
        text = "Le jeton YouTube n'a pas encore le scope yt-analytics.readonly. Régénère-le avec scripts/cli/youtube_oauth.py --with-readonly, puis relance le workflow Analytics.";
      } else if (status === "no_credentials") {
        title = "Identifiants Analytics absents";
        text = "Les secrets YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET et YOUTUBE_REFRESH_TOKEN doivent être définis dans le dépôt pour lancer la collecte.";
      } else if (available && status !== "ok") {
        title = "Collecte Analytics non aboutie";
        text = "Le dernier passage du workflow Analytics s'est terminé avec le statut « " + status + " ». La collecte reste non bloquante ; consulte GitHub Actions pour le détail.";
      }
      content.append(
        el("div", { class: "empty-state" }, [
          el("span", { class: "empty-mark", text: "◌" }),
          el("h3", { text: title }),
          el("p", { text }),
        ]),
      );
      return;
    }

    const totals = analytics.totals || {};
    const windowInfo = analytics.window || {};
    const kpis = [
      ["Vues", fmtInt.format(Number(totals.views) || 0), `${analytics.matched_videos || 0}/${analytics.published_videos || 0} vidéos suivies`],
      ["Minutes regardées", fmtNumber.format(Number(totals.minutes_watched) || 0), windowInfo.days ? `${windowInfo.days} jours` : "fenêtre glissante"],
      ["Durée vue moy.", totals.avg_view_duration_s !== null && totals.avg_view_duration_s !== undefined ? fmtNumber.format(totals.avg_view_duration_s) + " s" : "—", "par vue"],
      ["Rétention moy.", totals.avg_view_percentage !== null && totals.avg_view_percentage !== undefined ? fmtNumber.format(totals.avg_view_percentage) + " %" : "—", "pourcentage vu"],
    ];
    const kpiGrid = el("div", { class: "kpi-grid" });
    for (const [label, value, hint] of kpis) {
      kpiGrid.append(el("div", { class: "kpi-card" }, [el("span", { text: label }), el("strong", { text: value }), el("small", { text: hint })]));
    }
    content.append(kpiGrid);

    const chartGrid = el("div", { class: "chart-grid" });
    const styleEntries = Object.entries(analytics.by_style || {}).map(([key, value]) => ({
      label: styleShortName(key, state.data),
      value: Number(value.views) || 0,
      sub: `${value.videos || 0} vidéo(s) · ${fmtNumber.format(Number(value.minutes_watched) || 0)} min`,
    }));
    const voiceEntries = Object.entries(analytics.by_voice || {}).map(([key, value]) => ({
      label: String(key).charAt(0).toUpperCase() + String(key).slice(1),
      value: Number(value.views) || 0,
      sub: `${value.videos || 0} vidéo(s) · rétention ${value.avg_view_percentage ?? "—"} %`,
    }));
    const buckets = analytics.duration_buckets || {};
    const bucketLabel = (key) => {
      if (key === "court") return buckets.min_s ? `Court (< ${buckets.min_s} s)` : "Court";
      if (key === "cible") return buckets.min_s && buckets.max_s ? `Cible (${buckets.min_s}–${buckets.max_s} s)` : "Cible";
      if (key === "long") return buckets.max_s ? `Long (> ${buckets.max_s} s)` : "Long";
      return "Inconnu";
    };
    const bucketEntries = Object.entries(analytics.by_duration_bucket || {}).map(([key, value]) => ({
      label: bucketLabel(key),
      value: Number(value.views) || 0,
      sub: `${value.videos || 0} vidéo(s) · rétention ${value.avg_view_percentage ?? "—"} %`,
    }));
    chartGrid.append(
      barChartCard("Par style", styleEntries),
      barChartCard("Par voix", voiceEntries),
      barChartCard("Par tranche de durée", bucketEntries),
    );
    content.append(chartGrid);
  }

  let chartIdCounter = 0;

  function barChartCard(title, entries) {
    const card = el("div", { class: "chart-card" }, [el("h3", { text: title })]);
    const holder = el("div", { class: "chart" });
    const rows = entries.filter((e) => e && e.label).sort((a, b) => b.value - a.value);
    if (rows.length === 0) {
      holder.append(el("p", { class: "chart-empty", text: "Aucune donnée sur cette dimension." }));
    } else {
      const width = 520;
      const rowH = 32;
      const padTop = 8;
      const padBottom = 8;
      const labelW = 150;
      const barX = labelW + 8;
      const rightPad = 56;
      const height = padTop + rows.length * rowH + padBottom;
      const maxValue = Math.max(1, ...rows.map((r) => r.value));
      const barMax = width - barX - rightPad;
      const svg = svgEl("svg", { viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": title });
      const gradId = `gds-bar-${++chartIdCounter}`;
      const defs = svgEl("defs");
      const gradient = svgEl("linearGradient", { id: gradId, x1: "0", y1: "0", x2: "1", y2: "0" });
      gradient.append(
        svgEl("stop", { offset: "0%", "stop-color": "#f1d9a6" }),
        svgEl("stop", { offset: "100%", "stop-color": "#c99a4e" }),
      );
      defs.append(gradient);
      svg.append(defs);
      rows.forEach((row, index) => {
        const y = padTop + index * rowH;
        const label = String(row.label).length > 20 ? String(row.label).slice(0, 19) + "…" : String(row.label);
        const labelNode = svgEl("text", { x: 0, y: y + rowH / 2 + 4, fill: "#a6a096", "font-size": "11", "font-family": "ui-monospace, Consolas, monospace" });
        labelNode.textContent = label;
        const track = svgEl("rect", { x: barX, y: y + 8, width: barMax, height: 14, rx: 4, fill: "rgba(227,189,116,0.08)" });
        const barWidth = row.value > 0 ? Math.max(3, (row.value / maxValue) * barMax) : 0;
        const bar = svgEl("rect", { x: barX, y: y + 8, width: barWidth, height: 14, rx: 4, fill: `url(#${gradId})` });
        const valueNode = svgEl("text", {
          x: barX + barWidth + 8,
          y: y + rowH / 2 + 4,
          fill: "#f4ecdc",
          "font-size": "11",
          "font-family": "ui-monospace, Consolas, monospace",
        });
        valueNode.textContent = fmtInt.format(row.value);
        const tip = svgEl("title");
        tip.textContent = `${row.label} : ${fmtInt.format(row.value)} vues (${row.sub || ""})`;
        bar.append(tip);
        svg.append(labelNode, track, bar, valueNode);
      });
      holder.append(svg);
    }
    card.append(holder);
    return card;
  }

  // --- Lancement / programmation manuelle ----------------------------------------

  function renderLaunchForm() {
    if (!state.data) return;
    const styleSelect = $("f-style");
    styleSelect.replaceChildren(el("option", { value: "auto", text: "Auto · prochain style de la rotation" }));
    const styles = (state.data.rotation && state.data.rotation.styles) || [];
    for (const style of styles) {
      if (!style || !style.slug) continue;
      const suffix = style.slug === state.data.rotation.next_style ? " (prochain)" : "";
      styleSelect.append(el("option", { value: style.slug, text: `${style.label || style.slug}${suffix}` }));
    }
    styleSelect.value = "auto";
    const actionsUrl = githubActionsUrl();
    for (const id of ["actions-link", "workflow-link", "github-fallback"]) {
      const link = $(id);
      if (link) link.href = actionsUrl;
    }
    state.token = localStorage.getItem(TOKEN_KEY) || "";
    updateTokenStatus();
  }

  function updateTokenStatus() {
    const status = $("token-status");
    if (state.token) {
      status.textContent = "Jeton enregistré dans ce navigateur (localStorage uniquement).";
      status.className = "token-status small ok";
    } else {
      status.textContent = "Aucun jeton enregistré — le bouton « Ouvrir shorts.yml sur GitHub » reste disponible.";
      status.className = "token-status muted small";
    }
  }

  function saveToken() {
    const input = $("f-token");
    const value = input.value.trim();
    const msg = $("launch-msg");
    if (!value) {
      msg.className = "form-msg error";
      msg.textContent = "Colle un jeton GitHub personnel avant d'enregistrer.";
      return;
    }
    if (value.length < 20) {
      msg.className = "form-msg error";
      msg.textContent = "Ce jeton semble trop court (PAT fine-grained attendu).";
      return;
    }
    state.token = value;
    try {
      localStorage.setItem(TOKEN_KEY, value);
    } catch (error) {
      msg.className = "form-msg error";
      msg.textContent = "Stockage local indisponible dans ce navigateur.";
      return;
    }
    input.value = "";
    updateTokenStatus();
    msg.className = "form-msg ok";
    msg.textContent = "Jeton enregistré localement. Il ne sera envoyé qu'à l'API GitHub.";
  }

  function forgetToken() {
    state.token = "";
    try {
      localStorage.removeItem(TOKEN_KEY);
    } catch (error) {
      /* ignore */
    }
    $("f-token").value = "";
    updateTokenStatus();
    const msg = $("launch-msg");
    msg.className = "form-msg";
    msg.textContent = "Jeton oublié.";
  }

  async function onLaunchSubmit(event) {
    event.preventDefault();
    const msg = $("launch-msg");
    if (!state.token) {
      msg.className = "form-msg error";
      msg.textContent = "Aucun jeton enregistré. Ajoute un PAT fine-grained (Actions: read/write) ou utilise le bouton GitHub.";
      $("f-token").focus();
      return;
    }
    const inputs = {
      style: $("f-style").value || "auto",
      topic: $("f-topic").value.trim(),
      schedule_mode: $("f-schedule").value,
      privacy: $("f-privacy").value,
      dry_run: Boolean($("f-dry").checked),
      force_run: Boolean($("f-force").checked),
      agent_provider: $("f-agent").value,
    };
    const button = $("launch-submit");
    button.disabled = true;
    msg.className = "form-msg";
    msg.textContent = "Déclenchement…";
    try {
      const res = await fetch(
        `https://api.github.com/repos/${repoSlug()}/actions/workflows/${workflowFile()}/dispatches`,
        {
          method: "POST",
          headers: {
            Authorization: `Bearer ${state.token}`,
            Accept: "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "Content-Type": "application/json",
          },
          body: JSON.stringify({ ref: "main", inputs }),
        },
      );
      if (res.status === 204) {
        msg.className = "form-msg ok";
        msg.replaceChildren(
          document.createTextNode("Workflow déclenché sur main. "),
          el("a", { href: githubActionsUrl(), target: "_blank", rel: "noopener", text: "Suivre dans GitHub Actions ↗" }),
        );
        if (state.freshRunsTimer) clearTimeout(state.freshRunsTimer);
        state.freshRunsTimer = setTimeout(loadGithubData, 2500);
      } else if (res.status === 401) {
        msg.className = "form-msg error";
        msg.textContent = "Jeton refusé (401) : vérifie qu'il est valide et non expiré.";
      } else if (res.status === 403) {
        msg.className = "form-msg error";
        msg.textContent = "Accès refusé (403) : le jeton doit avoir Actions: read/write sur ce dépôt.";
      } else if (res.status === 404) {
        msg.className = "form-msg error";
        msg.textContent = "Dépôt ou workflow introuvable (404) : vérifie les droits du jeton.";
      } else if (res.status === 422) {
        msg.className = "form-msg error";
        msg.textContent = "Entrées refusées (422) : vérifie les valeurs du formulaire.";
      } else {
        msg.className = "form-msg error";
        msg.textContent = `Réponse inattendue de l'API GitHub (HTTP ${res.status}).`;
      }
    } catch (error) {
      msg.className = "form-msg error";
      msg.textContent = "Appel à l'API GitHub impossible (réseau ou bloqueur).";
    } finally {
      button.disabled = false;
    }
  }

  function bindStaticEvents() {
    $("unlock-form").addEventListener("submit", onUnlockSubmit);
    $("lock-btn").addEventListener("click", lockDashboard);
    $("launch-form").addEventListener("submit", onLaunchSubmit);
    $("save-token").addEventListener("click", saveToken);
    $("forget-token").addEventListener("click", forgetToken);
  }

  document.addEventListener("DOMContentLoaded", init);
})();
