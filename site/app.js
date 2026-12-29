(function () {
  "use strict";

  const PAT_STORAGE_KEY = "gds_pilotage_github_pat_v1";
  let dashboard = null;
  let cronTimer = null;

  function el(tag, attrs, children) {
    const node = document.createElement(tag);
    if (attrs) {
      for (const [k, v] of Object.entries(attrs)) {
        if (v == null) continue;
        if (k === "className") node.className = v;
        else if (k === "text") node.textContent = String(v);
        else node.setAttribute(k, String(v));
      }
    }
    if (Array.isArray(children)) {
      for (const c of children) {
        if (c == null) continue;
        node.appendChild(typeof c === "string" ? document.createTextNode(c) : c);
      }
    }
    return node;
  }

  function b64ToBytes(b64) {
    const bin = atob(b64);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    return bytes;
  }

  async function decryptEnvelope(env, password) {
    const enc = new TextEncoder();
    const baseKey = await crypto.subtle.importKey("raw", enc.encode(password), "PBKDF2", false, ["deriveKey"]);
    const aesKey = await crypto.subtle.deriveKey(
      {
        name: "PBKDF2",
        salt: b64ToBytes(env.salt),
        iterations: env.iterations,
        hash: "SHA-256",
      },
      baseKey,
      { name: "AES-GCM", length: 256 },
      false,
      ["decrypt"]
    );
    const plainBuf = await crypto.subtle.decrypt(
      { name: "AES-GCM", iv: b64ToBytes(env.iv) },
      aesKey,
      b64ToBytes(env.ct)
    );
    return JSON.parse(new TextDecoder().decode(plainBuf));
  }

  function formatParisDate(iso) {
    if (!iso) return "—";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    return new Intl.DateTimeFormat("fr-FR", {
      timeZone: "Europe/Paris",
      dateStyle: "medium",
      timeStyle: "short",
    }).format(d) + " (Paris)";
  }

  function parseCronTimes(cronsUtc) {
    return (cronsUtc || ["17 6 * * *", "23 10 * * *", "19 13 * * *"]).map((expr) => {
      const [m, h] = expr.split(/\s+/).map(Number);
      return { hour: h || 0, minute: m || 0 };
    });
  }

  function nextCronUtc(cronsUtc, now) {
    const times = parseCronTimes(cronsUtc);
    const candidates = [];
    for (let dayOffset = 0; dayOffset <= 1; dayOffset++) {
      for (const t of times) {
        const dt = new Date(
          Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate() + dayOffset, t.hour, t.minute, 0)
        );
        if (dt.getTime() > now.getTime()) candidates.push(dt);
      }
    }
    candidates.sort((a, b) => a.getTime() - b.getTime());
    return candidates[0] || null;
  }

  function startCountdown(cronsUtc) {
    const elCount = document.getElementById("next-cron-countdown");
    const elLabel = document.getElementById("next-cron-label");
    const elHours = document.getElementById("safety-hours");

    const now = new Date();
    const parisFmt = new Intl.DateTimeFormat("fr-FR", {
      timeZone: "Europe/Paris",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
      timeZoneName: "short",
    });
    const labels = parseCronTimes(cronsUtc).map((t) => {
      const d = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate(), t.hour, t.minute, 0));
      const parts = parisFmt.formatToParts(d);
      const hh = parts.find((p) => p.type === "hour")?.value || "00";
      const mm = parts.find((p) => p.type === "minute")?.value || "00";
      return hh + ":" + mm;
    });
    const tzLabel = parisFmt.formatToParts(now).find((p) => p.type === "timeZoneName")?.value || "Paris";
    elHours.textContent = labels.join(" · ") + " (" + tzLabel + ")";

    function tick() {
      const cur = new Date();
      const target = nextCronUtc(cronsUtc, cur);
      if (!target) {
        elCount.textContent = "—";
        return;
      }
      const diff = Math.max(0, Math.floor((target.getTime() - cur.getTime()) / 1000));
      const h = Math.floor(diff / 3600);
      const m = Math.floor((diff % 3600) / 60);
      const s = diff % 60;
      elCount.textContent =
        String(h).padStart(2, "0") + "h " + String(m).padStart(2, "0") + "m " + String(s).padStart(2, "0") + "s";
      elLabel.textContent = "Cible : " + formatParisDate(target.toISOString());
    }
    tick();
    if (cronTimer) clearInterval(cronTimer);
    cronTimer = setInterval(tick, 1000);
  }

  function renderDashboard(data) {
    dashboard = data;
    document.getElementById("channel-name").textContent = data.channel_name || "Chroniques du Mystère";
    document.getElementById("generated-at").textContent = "Données : " + formatParisDate(data.generated_at);
    startCountdown(data.crons_utc);

    // Today status from latest video/history
    const todayIso = new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Paris" }).format(new Date());
    const hasTodayPub = (data.videos || []).some((v) => {
      const dt = v.published_at ? new Date(v.published_at) : null;
      return dt && new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Paris" }).format(dt) === todayIso;
    });
    const pill = document.getElementById("today-status");
    if (hasTodayPub) {
      pill.textContent = "Publié aujourd’hui";
      pill.className = "status-pill ok";
    } else {
      pill.textContent = "En attente";
      pill.className = "status-pill pending";
    }

    // Rotation & next episode
    const rot = data.rotation || { styles: [], history: [] };
    document.getElementById("rotation-meta").textContent =
      "Curseur " + rot.cursor + " · " + ((rot.next_index || 0) + 1) + "/" + (rot.styles.length || 11);
    const nextObj = rot.styles.find((s) => s.is_next) || rot.styles[0];
    if (nextObj) {
      document.getElementById("next-style-title").textContent = nextObj.slug;
      document.getElementById("next-style-img").src = nextObj.preview;
      document.getElementById("next-style-ribbon").textContent =
        "Suivant · #" + (nextObj.index + 1) + (nextObj.has_kit ? " · Kit CI" : "");
    }

    const histMini = document.getElementById("history-mini");
    histMini.replaceChildren();
    for (const h of (rot.history || []).slice(0, 4)) {
      histMini.appendChild(el("div", { text: h.style + " — " + h.result + " (" + h.at.slice(0, 10) + ")" }));
    }

    const wheel = document.getElementById("style-wheel");
    wheel.replaceChildren();
    const dispatchStyle = document.getElementById("dispatch-style");
    while (dispatchStyle.options.length > 1) dispatchStyle.remove(1);

    for (const st of rot.styles) {
      wheel.appendChild(
        el("div", { className: "wheel-item" + (st.is_next ? " is-next" : "") }, [
          el("img", { src: st.preview, alt: st.slug, loading: "lazy" }),
          el("span", { text: (st.index + 1) + ". " + st.slug }),
        ])
      );
      dispatchStyle.appendChild(el("option", { value: st.slug, text: st.slug }));
    }

    // Catalogue
    const grid = document.getElementById("video-grid");
    grid.replaceChildren();
    document.getElementById("catalogue-count").textContent =
      (data.videos || []).length + " vidéo(s)";
    for (const v of data.videos || []) {
      const badgeLabel =
        v.status === "scheduled" ? "Programmée" : v.status === "published" ? "Publiée" : v.status === "unlisted" ? "Non répertoriée" : "Privée";
      const children = [];
      if (v.thumbnail_url) {
        children.push(el("img", { className: "video-thumb", src: v.thumbnail_url, alt: v.title, loading: "lazy" }));
      }
      const detailsBody = [
        "Run : " + (v.run_id || "—"),
        "Voix : " + (v.voice ? v.voice.voice + " (" + v.voice.model + ", x" + (v.voice.speed || "?") + ")" : "—"),
        "ASR : " + (v.asr_score != null ? v.asr_score : "—") + " · Loudness : " + (v.loudness_lufs != null ? v.loudness_lufs + " LUFS" : "—"),
      ];
      const detailsEl = el("details", {}, [
        el("summary", { text: "Détails techniques & sources" }),
        ...detailsBody.map((line) => el("div", { text: line })),
      ]);
      for (const s of v.sources || []) {
        detailsEl.appendChild(
          el("div", {}, [el("a", { className: "video-link", href: s, target: "_blank", rel: "noopener noreferrer", text: s })])
        );
      }

      children.push(
        el("div", { className: "video-body" }, [
          el("div", { className: "video-meta-row" }, [
            el("span", { className: "badge " + v.status, text: badgeLabel }),
            el("span", { className: "badge", text: v.style || "?" }),
            v.duration_s ? el("span", { className: "badge", text: v.duration_s + " s" }) : null,
          ]),
          el("strong", { text: v.title || v.topic_title || v.topic_key }),
          el("span", {
            className: "muted",
            text: v.publish_at ? "Programmée : " + formatParisDate(v.publish_at) : "Publiée : " + formatParisDate(v.published_at),
          }),
          v.youtube_url
            ? el("a", { className: "video-link", href: v.youtube_url, target: "_blank", rel: "noopener noreferrer", text: v.youtube_url + " ↗" })
            : null,
          detailsEl,
        ])
      );
      grid.appendChild(el("article", { className: "video-card" }, children));
    }

    // Analytics
    const an = data.analytics || { status: "scope_missing" };
    document.getElementById("analytics-status").textContent = an.status;
    const anWrap = document.getElementById("analytics-content");
    anWrap.replaceChildren();
    if (!an.totals || an.status !== "ok") {
      anWrap.appendChild(
        el("p", {
          className: "muted",
          text:
            "En attente d’activation du scope yt-analytics.readonly (statut actuel : " +
            an.status +
            "). Une fois activé, cette vue affichera vues, rétention moyenne, % regardé et swipe-away rate par style, voix et durée.",
        })
      );
    } else {
      anWrap.appendChild(el("strong", { text: "Vues (" + an.days + " j) : " + (an.totals.views ?? "—") }));
      for (const row of an.by_style || []) {
        const pct = Math.min(100, Number(row.avg_view_pct || 0));
        anWrap.appendChild(
          el("div", { className: "bar-row" }, [
            el("span", { text: row.style }),
            el("div", { className: "bar-track" }, [el("div", { className: "bar-fill", style: "width:" + pct + "%" })]),
            el("span", { text: pct.toFixed(0) + " %" }),
          ])
        );
      }
    }

    // Backlog
    const backlogWrap = document.getElementById("backlog-grid");
    backlogWrap.replaceChildren();
    document.getElementById("backlog-count").textContent = (data.backlog || []).length + " sujets prêts";
    for (const t of data.backlog || []) {
      const btn = el("button", { type: "button", className: "btn-secondary", text: "Pré-remplir le lancement" });
      btn.addEventListener("click", () => {
        document.getElementById("dispatch-topic").value = t.topic_title;
        if (t.recommended_style) document.getElementById("dispatch-style").value = t.recommended_style;
        document.getElementById("lancer").scrollIntoView({ behavior: "smooth" });
      });
      backlogWrap.appendChild(
        el("article", { className: "backlog-card" }, [
          el("div", { className: "video-meta-row" }, [
            t.year ? el("span", { className: "badge", text: String(t.year) }) : null,
            t.recommended_style ? el("span", { className: "badge", text: t.recommended_style }) : null,
          ]),
          el("h3", { text: t.topic_title }),
          el("p", { text: t.hook_angle }),
          btn,
        ])
      );
    }

    // Fetch live public GitHub status (non-blocking)
    fetchGitHubStatus(data.repo || "legralltitouan/Le-Grain-de-Sable");
  }

  async function fetchGitHubStatus(repo) {
    const syncLabel = document.getElementById("gh-sync-status");
    const banner = document.getElementById("pipeline-alert-banner");
    const runsWrap = document.getElementById("recent-runs");
    const dots = document.querySelectorAll("#safety-dots .dot");

    try {
      const [issuesRes, runsRes] = await Promise.all([
        fetch("https://api.github.com/repos/" + repo + "/issues?state=open&per_page=10"),
        fetch("https://api.github.com/repos/" + repo + "/actions/workflows/shorts.yml/runs?per_page=5"),
      ]);
      if (!issuesRes.ok || !runsRes.ok) throw new Error("HTTP " + runsRes.status + "/" + runsRes.status);

      const issues = await issuesRes.json();
      const runsData = await runsRes.json();
      const alertIssue = Array.isArray(issues) ? issues.find((i) => i.title === "pipeline-alert") : null;

      let alertKind = null;
      if (alertIssue) {
        const bodyText = String(alertIssue.body || "");
        if (/code\s*42|quota\s+freebuff/i.test(bodyText)) alertKind = "QUOTA (42)";
        else if (/code\s*43|timeout\s+agent/i.test(bodyText)) alertKind = "TIMEOUT (43)";
        else alertKind = "ERREUR";
        banner.classList.remove("hidden");
        banner.replaceChildren(
          el("span", { className: "badge err", text: alertKind }),
          el("span", { text: " " + bodyText.slice(0, 220) })
        );
      } else {
        banner.classList.add("hidden");
      }

      runsWrap.replaceChildren();
      const runs = (runsData && Array.isArray(runsData.workflow_runs) ? runsData.workflow_runs : []).slice(0, 5);
      const todayParis = new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Paris" }).format(new Date());
      const todayRuns = runs
        .filter((r) => new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Paris" }).format(new Date(r.created_at)) === todayParis)
        .slice(0, 3)
        .reverse();
      dots.forEach((dot) => { dot.className = "dot"; });
      todayRuns.forEach((r, idx) => {
        if (dots[idx]) {
          dots[idx].className = "dot " + (r.conclusion === "success" ? "ok" : r.status === "in_progress" ? "warn" : "err");
        }
      });

      runs.forEach((r, idx) => {
        const isFail = r.conclusion && r.conclusion !== "success";
        const cls = r.conclusion === "success" ? "published" : r.status === "in_progress" ? "scheduled" : "private";
        let label =
          r.conclusion === "success"
            ? "OK"
            : r.status === "in_progress"
              ? "EN COURS"
              : r.conclusion
                ? r.conclusion.toUpperCase()
                : r.status.toUpperCase();
        if (isFail && idx === 0 && alertKind) label = alertKind;
        runsWrap.appendChild(
          el("div", { className: "run-chip" }, [
            el("div", { className: "run-chip-head" }, [
              el("a", { href: r.html_url, target: "_blank", rel: "noopener noreferrer", text: "Run #" + r.run_number }),
              el("span", { className: "badge " + cls, text: label }),
            ]),
            el("span", { className: "muted", text: (r.event || "") + " · " + formatParisDate(r.created_at) }),
          ])
        );
      });
      syncLabel.textContent = "Synchronisé (API publique GitHub)";
    } catch {
      syncLabel.textContent = "API GitHub indisponible (hors-ligne ou rate limit)";
    }
  }

  function updatePatUi() {
    const hasPat = Boolean(localStorage.getItem(PAT_STORAGE_KEY));
    document.getElementById("pat-status").textContent = hasPat
      ? "Token enregistré localement dans ce navigateur."
      : "Aucun token enregistré.";
  }

  document.getElementById("pat-save").addEventListener("click", () => {
    const val = document.getElementById("pat-input").value.trim();
    if (!val) return;
    localStorage.setItem(PAT_STORAGE_KEY, val);
    document.getElementById("pat-input").value = "";
    updatePatUi();
  });

  document.getElementById("pat-forget").addEventListener("click", () => {
    localStorage.removeItem(PAT_STORAGE_KEY);
    document.getElementById("pat-input").value = "";
    updatePatUi();
  });

  document.getElementById("dispatch-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const feedback = document.getElementById("dispatch-feedback");
    const pat = localStorage.getItem(PAT_STORAGE_KEY);
    if (!pat) {
      feedback.textContent = "Enregistrez un GitHub PAT localement (ou utilisez le lien GitHub ci-dessus).";
      return;
    }
    const fd = new FormData(e.target);
    const repo = (dashboard && dashboard.repo) || "legralltitouan/Le-Grain-de-Sable";
    const inputs = {
      style: String(fd.get("style") || "auto"),
      topic: String(fd.get("topic") || ""),
      dry_run: String(Boolean(fd.get("dry_run"))),
      schedule_mode: String(fd.get("schedule_mode") || "demain-16h"),
      custom_publish_at: String(fd.get("custom_publish_at") || ""),
      privacy: String(fd.get("privacy") || "private"),
      force_run: String(Boolean(fd.get("force_run"))),
      agent_provider: String(fd.get("agent_provider") || "freebuff"),
    };
    feedback.textContent = "Envoi workflow_dispatch…";
    try {
      const res = await fetch("https://api.github.com/repos/" + repo + "/actions/workflows/shorts.yml/dispatches", {
        method: "POST",
        headers: {
          Accept: "application/vnd.github+json",
          Authorization: "Bearer " + pat,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ ref: "main", inputs }),
      });
      if (res.status === 204) {
        feedback.textContent = "Workflow déclenché avec succès (HTTP 204).";
      } else {
        feedback.textContent = "Échec dispatch (HTTP " + res.status + "). Vérifiez les droits Actions: write du PAT.";
      }
    } catch {
      feedback.textContent = "Erreur réseau lors de l’appel GitHub API.";
    }
  });

  async function boot() {
    updatePatUi();
    // Try encrypted dataset first (when DASHBOARD_PASSWORD was configured at build time).
    try {
      const encRes = await fetch("./data/dashboard.enc.json", { cache: "no-store" });
      if (encRes.ok) {
        const envelope = await encRes.json();
        const overlay = document.getElementById("lock-overlay");
        const shell = document.getElementById("app-shell");
        overlay.classList.remove("hidden");
        shell.classList.add("hidden");

        document.getElementById("unlock-form").addEventListener("submit", async (e) => {
          e.preventDefault();
          const errEl = document.getElementById("unlock-error");
          const pwd = document.getElementById("unlock-password").value;
          try {
            const plain = await decryptEnvelope(envelope, pwd);
            overlay.classList.add("hidden");
            shell.classList.remove("hidden");
            renderDashboard(plain);
          } catch {
            errEl.textContent = "Mot de passe invalide (échec d’authentification AES-GCM).";
            errEl.classList.remove("hidden");
          }
        });
        return;
      }
    } catch {
      // fall through to public filtered JSON
    }

    const res = await fetch("./data/dashboard.json", { cache: "no-store" });
    const data = await res.json();
    renderDashboard(data);
  }

  boot().catch((err) => {
    console.error("Pilotage boot error:", err);
  });
})();
