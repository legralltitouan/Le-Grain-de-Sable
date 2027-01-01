"""Generateur du dashboard GitHub Pages : liste blanche, chiffrement, resilience."""

from __future__ import annotations

import base64
import datetime as dt
import json
from pathlib import Path
from typing import Any

import pytest

from grain_de_sable.site import build_site as bs

NOW = dt.datetime(2027, 1, 1, 9, 0, tzinfo=dt.timezone.utc)
ALL_STYLES = [
    "urban-sketch",
    "impasto",
    "halftone-dossier",
    "flat-space-explainer",
    "crayon-book",
    "paper-lantern",
    "silkscreen-poster",
    "vintage-collage",
    "spy-titles",
    "assembly-line-diagram",
    "rubber-hose",
]
FORBIDDEN_FRAGMENTS = ("token", "secret", "email", "authtoken", "credential")
# Faux jetons construits par concatenation (aucun motif de jeton reel dans le code).
FAKE_PAT = "ghp_" + "FAKE" * 9
FAKE_AUTH_PAT = "ghp_" + "AUTHTOKEN" * 4
FAKE_REFRESH = "1//0" + "fake-refresh-token-value"


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def _make_root(
    tmp_path: Path, *, analytics: dict[str, Any] | None = None, previews: tuple[str, ...] = ("urban-sketch", "impasto")
) -> Path:
    root = tmp_path
    _write_json(
        root / "config" / "channel.json",
        {
            "channel": {
                "name": "Le Grain de Sable",
                "tone": "Mysteres documentes.",
                "language": "fr",
                "genre": "documentaire",
                "audience": "curieux",
            },
            "style_rotation": ALL_STYLES,
            "format": {
                "width": 1080,
                "height": 1920,
                "fps": 24,
                "duration_target_s": 48,
                "duration_min_s": 40,
                "duration_max_s": 55,
            },
            "voice": {
                "voice": "ryan",
                "engine": "qwen3-tts",
                "model": "qwen3-tts-1.7b",
                "language": "fr",
                "speed": 1.1,
                "gap_s": 0.3,
            },
            "youtube": {"privacy": "private", "api_key": "fake-youtube-api-key-value"},
            "limits": {"min_sources": 2, "agent_timeout_minutes": 300},
            "style": "urban-sketch",
        },
    )
    _write_json(
        root / "state" / "published.json",
        {
            "videos": [
                {
                    "run_id": "run-20270101-001",
                    "topic_key": "affaire-test",
                    "topic_title": "L'affaire du phare",
                    "title": "L'affaire du phare",
                    "youtube_video_id": "AbCdEfGhIjK",
                    "youtube_url": "https://youtu.be/AbCdEfGhIjK",
                    "privacy": "private",
                    "publish_at": "2027-01-02T15:00:00Z",
                    "published_at": "2027-01-01T07:30:00Z",
                    "thumbnail_set": True,
                    "thumbnail_mode": "editorial",
                    "duration_s": 47.2,
                    "style": "urban-sketch",
                    "voice": {
                        "voice": "ryan",
                        "engine": "qwen3-tts",
                        "model": "qwen3-tts-1.7b",
                        "language": "fr",
                        "speed": 1.1,
                        "rate": 0,
                        "gap_s": 0.3,
                        "cast": {"narrateur": "ryan", "femme": "vivian"},
                    },
                    "sources": [
                        "https://example.org/source-1",
                        "https://example.org/source-2",
                        "javascript:alert(1)",
                    ],
                    "asr_score": 0.97,
                    "loudness_lufs": -14.2,
                    "true_peak_dbfs": -1.8,
                    # Champs sensibles qui ne doivent JAMAIS fuiter.
                    "token": FAKE_PAT,
                    "authToken": FAKE_AUTH_PAT,
                    "secret": "top-secret-value",
                    "credentials": {"refresh": FAKE_REFRESH},
                    "email": "auteur@example.com",
                    "local_path": "C:\\Users\\Alice\\projet\\state",
                    "raw_log": "freebuff-transcript.log",
                },
                {
                    "run_id": "run-20261231-002",
                    "topic_key": "mystere-2",
                    "topic_title": "Contact avec auteur@example.com depuis C:\\Users\\Alice\\work",
                    "title": "Mystere au large (voir auteur@example.com)",
                    "youtube_video_id": "ZzYyXxWwVvU",
                    "privacy": "public",
                    "published_at": "2026-12-31T15:00:00Z",
                    "duration_s": 52.0,
                    "style": "impasto",
                    "voice": {"voice": "ryan"},
                    "sources": ["https://example.org/source-3"],
                    "token": FAKE_PAT,
                },
            ],
            "token": FAKE_PAT,
            "email": "auteur@example.com",
        },
    )
    _write_json(
        root / "state" / "rotation.json",
        {
            "cursor": 7,
            "history": [
                {
                    "run_id": "run-1",
                    "style": "silkscreen-poster",
                    "mode": "demain-16h",
                    "result": "published",
                    "at": "2026-12-30T07:30:00Z",
                },
                {
                    "run_id": "run-2",
                    "style": "paper-lantern",
                    "mode": "immediat",
                    "result": "dry-run",
                    "at": "2026-12-31T07:30:00Z",
                    "token": "x",
                },
            ],
            "updated_at": "2026-12-31T08:00:00Z",
        },
    )
    site_dir = root / "site"
    site_dir.mkdir(parents=True, exist_ok=True)
    (site_dir / "index.html").write_text("<!doctype html><title>GDS</title>", encoding="utf-8")
    (site_dir / "styles.css").write_text("body{}", encoding="utf-8")
    (site_dir / "app.js").write_text("// shell", encoding="utf-8")
    preview_dir = root / "docs" / "style-previews" / "current"
    preview_dir.mkdir(parents=True, exist_ok=True)
    for slug in previews:
        (preview_dir / f"style-{slug}.jpg").write_bytes(b"\xff\xd8\xff\xe0FAKEJPEG-" + slug.encode())
    if analytics is not None:
        _write_json(root / "state" / "analytics" / "latest.json", analytics)
    return root


def _walk_keys(obj: Any) -> list[str]:
    keys: list[str] = []
    if isinstance(obj, dict):
        for key, value in obj.items():
            keys.append(str(key))
            keys.extend(_walk_keys(value))
    elif isinstance(obj, list):
        for item in obj:
            keys.extend(_walk_keys(item))
    return keys


def test_build_dashboard_whitelist_no_leak(tmp_path: Path) -> None:
    root = _make_root(tmp_path)
    preview_paths = bs.copy_previews(root, root / "out", ALL_STYLES)
    dashboard = bs.build_dashboard(root, now=NOW, preview_paths=preview_paths, repo="owner/repo")
    text = json.dumps(dashboard, ensure_ascii=False)

    # Aucune cle interdite (token, secret, email, authToken, credentials, ...).
    for key in _walk_keys(dashboard):
        lowered = key.lower()
        assert not any(fragment in lowered for fragment in FORBIDDEN_FRAGMENTS), f"cle interdite : {key}"

    # Aucune valeur sensible ni chemin local ni transcript.
    for needle in (
        "ghp_",
        "auteur@example.com",
        "top-secret-value",
        "1//0fake-refresh",
        "fake-youtube-api-key-value",
        "C:\\\\Users",
        "C:\\Users",
        "freebuff-transcript.log",
        "javascript:alert",
    ):
        assert needle not in text, f"fuite detectee : {needle}"

    # Les valeurs texte contenant un email ou un chemin sont masquees, pas copiees.
    videos = dashboard["videos"]
    assert [v["youtube_video_id"] for v in videos] == ["AbCdEfGhIjK", "ZzYyXxWwVvU"]
    second = videos[1]
    assert "auteur@example.com" not in second["title"]
    assert "[email masque]" in second["title"]
    assert "C:\\Users" not in second["topic_title"]
    assert "[chemin masque]" in second["topic_title"]

    first = videos[0]
    assert first["status"] == "programmee"
    assert first["thumbnail_url"] == "https://i.ytimg.com/vi/AbCdEfGhIjK/hqdefault.jpg"
    assert first["youtube_url"] == "https://youtu.be/AbCdEfGhIjK"
    assert first["asr_score"] == pytest.approx(0.97)
    assert first["loudness_lufs"] == pytest.approx(-14.2)
    assert first["true_peak_dbfs"] == pytest.approx(-1.8)
    assert first["sources"] == ["https://example.org/source-1", "https://example.org/source-2"]
    assert first["sources_count"] == 2
    assert "token" not in first and "email" not in first and "local_path" not in first
    assert videos[1]["status"] == "publiee"

    # Configuration : seuls les champs whitelistes sont conserves.
    assert "api_key" not in json.dumps(dashboard["youtube"])
    assert dashboard["channel"]["name"] == "Le Grain de Sable"
    assert dashboard["rotation"]["next_style"] == "vintage-collage"
    assert dashboard["rotation"]["cursor"] == 7
    assert len(dashboard["rotation"]["styles"]) == 11
    assert dashboard["rotation"]["history"][0]["style"] == "paper-lantern"
    assert dashboard["repo"] == {
        "full_name": "owner/repo",
        "workflow_file": "shorts.yml",
        "workflow_name": "Shorts Factory",
    }
    assert [c["cron"] for c in dashboard["crons"]] == ["17 6 * * *", "23 10 * * *", "19 13 * * *"]
    assert len(dashboard["securite"]) == 2


@pytest.mark.parametrize(
    ("privacy", "publish_at", "expected"),
    [
        ("private", "2026-12-31T15:00:00Z", "publiee"),
        ("private", "2027-01-02T15:00:00Z", "programmee"),
        ("private", None, "privee"),
        ("public", None, "publiee"),
    ],
)
def test_extract_video_status_follows_publish_at(privacy: str, publish_at: str | None, expected: str) -> None:
    video = bs._extract_video(
        {"youtube_video_id": "AbCdEfGhIjK", "privacy": privacy, "publish_at": publish_at},
        NOW,
    )
    assert video is not None
    assert video["status"] == expected


def test_build_dashboard_resilient_without_analytics(tmp_path: Path) -> None:
    root = _make_root(tmp_path, analytics=None)
    dashboard = bs.build_dashboard(root, now=NOW)
    assert dashboard["analytics"] == {"available": False, "status": "absent"}


def test_build_dashboard_keeps_only_analytics_aggregates(tmp_path: Path) -> None:
    analytics = {
        "status": "ok",
        "generated_at": "2026-12-31T06:40:00Z",
        "message": f"token={FAKE_PAT} contact auteur@example.com",
        "window": {"start_date": "2026-12-01", "end_date": "2026-12-31", "days": 30},
        "duration_buckets": {"min_s": 40, "max_s": 55},
        "published_videos": 4,
        "matched_videos": 3,
        "totals": {
            "videos": 3,
            "matched_videos": 3,
            "views": 1200,
            "minutes_watched": 640.5,
            "avg_view_duration_s": 32.1,
            "avg_view_percentage": 68.4,
        },
        "by_style": {
            "urban-sketch": {
                "videos": 1,
                "matched_videos": 1,
                "views": 800,
                "minutes_watched": 420.0,
                "avg_view_duration_s": 31.5,
                "avg_view_percentage": 66.0,
            }
        },
        "by_voice": {
            "ryan": {
                "videos": 3,
                "matched_videos": 3,
                "views": 1200,
                "minutes_watched": 640.5,
                "avg_view_duration_s": 32.1,
                "avg_view_percentage": 68.4,
            }
        },
        "by_duration_bucket": {"cible": {"videos": 3, "matched_videos": 3, "views": 1200, "minutes_watched": 640.5}},
        "groups": [{"email": "auteur@example.com", "token": "x"}],
        "raw_log_path": "C:\\Users\\Alice\\analytics.log",
    }
    root = _make_root(tmp_path, analytics=analytics)
    dashboard = bs.build_dashboard(root, now=NOW)
    data = dashboard["analytics"]
    assert data["available"] is True
    assert data["status"] == "ok"
    assert data["totals"]["views"] == 1200
    assert data["by_style"]["urban-sketch"]["views"] == 800
    assert data["by_voice"]["ryan"]["videos"] == 3
    assert data["by_duration_bucket"]["cible"]["minutes_watched"] == pytest.approx(640.5)
    text = json.dumps(dashboard, ensure_ascii=False)
    assert "message" not in data
    assert "groups" not in data
    assert "raw_log_path" not in data
    assert "ghp_" not in text and "auteur@example.com" not in text


def test_encrypt_decrypt_roundtrip_random_salt_iv_and_wrong_password() -> None:
    payload = {
        "schema": 1,
        "videos": [{"title": "Secret de fabrication", "views": 12}],
        "channel": {"name": "Le Grain de Sable"},
    }
    password = "MotDePasse-Factice-2027!"

    blob1 = bs.encrypt_dashboard(payload, password)
    blob2 = bs.encrypt_dashboard(payload, password)
    assert blob1["version"] == 1
    assert blob1["alg"] == "AES-256-GCM"
    assert blob1["kdf"]["name"] == "PBKDF2"
    assert blob1["kdf"]["hash"] == "SHA-256"
    assert blob1["kdf"]["iterations"] == bs.PBKDF2_ITERATIONS
    assert blob1["kdf"]["key_length"] == 256

    salt1 = base64.b64decode(blob1["kdf"]["salt"])
    iv1 = base64.b64decode(blob1["iv"])
    assert len(salt1) == 16
    assert len(iv1) == 12
    assert blob1["kdf"]["salt"] != blob2["kdf"]["salt"]
    assert blob1["iv"] != blob2["iv"]
    assert blob1["ciphertext"] != blob2["ciphertext"]

    serialized = json.dumps(blob1, ensure_ascii=False)
    assert password not in serialized
    assert "Secret de fabrication" not in serialized
    assert "videos" not in serialized

    assert bs.decrypt_dashboard(blob1, password) == payload
    assert bs.decrypt_dashboard(blob2, password) == payload

    with pytest.raises(ValueError):
        bs.decrypt_dashboard(blob1, "mauvais-mot-de-passe")

    tampered = dict(blob1)
    raw = bytearray(base64.b64decode(tampered["ciphertext"]))
    raw[0] ^= 0xFF
    tampered["ciphertext"] = base64.b64encode(bytes(raw)).decode("ascii")
    with pytest.raises(ValueError):
        bs.decrypt_dashboard(tampered, password)

    with pytest.raises(ValueError):
        bs.encrypt_dashboard(payload, "")


def test_build_site_public_copies_only_needed_previews(tmp_path: Path) -> None:
    root = _make_root(tmp_path, previews=("urban-sketch", "impasto"))
    out = tmp_path / "out"
    res = bs.build_site(out, root=root, repo="owner/repo", now=NOW)
    assert res["mode"] == "public"
    assert res["encrypted"] is False
    assert res["previews"] == 2
    assert res["styles"] == 11
    assert res["analytics_available"] is False

    assert (out / "index.html").is_file()
    assert (out / "styles.css").is_file()
    assert (out / "app.js").is_file()
    assert (out / "data" / "dashboard.json").is_file()
    assert not (out / "data" / "dashboard.enc.json").exists()

    copied = sorted(p.name for p in (out / "assets" / "styles").iterdir())
    assert copied == ["style-impasto.jpg", "style-urban-sketch.jpg"]
    assert not list(out.rglob("*transcript*"))

    dashboard = json.loads((out / "data" / "dashboard.json").read_text(encoding="utf-8"))
    assert dashboard["videos"][0]["title"] == "L'affaire du phare"
    assert dashboard["rotation"]["styles"][0]["preview"] == "assets/styles/style-urban-sketch.jpg"
    assert dashboard["rotation"]["styles"][2]["preview"] is None


def test_build_site_encrypted_mode_writes_only_encrypted_blob(tmp_path: Path) -> None:
    root = _make_root(tmp_path, previews=("urban-sketch",))
    out = tmp_path / "out"
    password = "Factice-Test-2027!"
    res = bs.build_site(out, root=root, password=password, now=NOW)
    assert res["mode"] == "encrypted"
    assert res["encrypted"] is True
    enc_path = out / "data" / "dashboard.enc.json"
    plain_path = out / "data" / "dashboard.json"
    assert enc_path.is_file()
    assert not plain_path.exists()

    raw = enc_path.read_text(encoding="utf-8")
    assert password not in raw
    assert "L'affaire du phare" not in raw
    assert "AbCdEfGhIjK" not in raw
    blob = json.loads(raw)
    assert blob["alg"] == "AES-256-GCM"
    assert blob["kdf"]["name"] == "PBKDF2"
    assert blob["kdf"]["iterations"] == 200_000

    dashboard = bs.decrypt_dashboard(blob, password)
    assert dashboard["repo"]["full_name"] == bs.DEFAULT_REPO
    assert len(dashboard["videos"]) == 2
    assert dashboard["rotation"]["next_style"] == "vintage-collage"

    # Retour en mode public : le blob chiffre est supprime, seul le JSON public reste.
    res_public = bs.build_site(out, root=root, password="", now=NOW)
    assert res_public["mode"] == "public"
    assert plain_path.is_file()
    assert not enc_path.exists()


def test_cli_env_password_encrypts_and_never_prints_password(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _make_root(tmp_path)
    monkeypatch.setattr(bs, "repo_root", lambda: root)
    monkeypatch.delenv("DASHBOARD_PASSWORD", raising=False)
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)

    out_public = tmp_path / "site_public"
    assert bs.main(["--out", str(out_public)]) == 0
    public_out = capsys.readouterr().out
    assert "DASHBOARD: public" in public_out
    assert (out_public / "data" / "dashboard.json").is_file()
    assert not (out_public / "data" / "dashboard.enc.json").exists()

    password = "Factice-CLI-Secret-987!"
    monkeypatch.setenv("DASHBOARD_PASSWORD", password)
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    out_enc = tmp_path / "site_enc"
    assert bs.main(["--out", str(out_enc)]) == 0
    enc_out = capsys.readouterr().out
    assert "DASHBOARD: chiffre" in enc_out
    assert password not in enc_out
    assert (out_enc / "data" / "dashboard.enc.json").is_file()
    assert not (out_enc / "data" / "dashboard.json").exists()
    blob = json.loads((out_enc / "data" / "dashboard.enc.json").read_text(encoding="utf-8"))
    assert password not in json.dumps(blob)
    assert bs.decrypt_dashboard(blob, password)["repo"]["full_name"] == "owner/repo"


def test_pages_workflow_triggers_manual_and_push_only() -> None:
    root = Path(__file__).resolve().parents[2]
    text = (root / ".github" / "workflows" / "pages.yml").read_text(encoding="utf-8")
    assert "workflow_run" not in text
    lines = [line.rstrip() for line in text.splitlines()]
    on_index = lines.index("on:")
    on_block: list[str] = []
    for line in lines[on_index + 1 :]:
        if line and not line.startswith(" "):
            break
        on_block.append(line)
    triggers = {
        line.strip()[:-1]
        for line in on_block
        if line.startswith("  ") and not line.startswith("    ") and line.strip().endswith(":")
    }
    assert triggers == {"workflow_dispatch", "push"}
    assert "    branches: [main]" in on_block
    for path in (
        "state/**",
        "site/**",
        "config/channel.json",
        "src/grain_de_sable/site/**",
        ".github/workflows/pages.yml",
    ):
        assert f'      - "{path}"' in on_block
    assert "  contents: read" in lines
    assert "  pages: write" in lines
    assert "  id-token: write" in lines
    assert "  actions: read" in lines
    assert "analytics-latest" in text
    assert "gh run download" in text
    assert "continue-on-error: true" in text
    assert text.index("analytics-latest") < text.rindex("gds site --out site")
    assert "  group: pages" in lines


def test_app_js_badge_ignores_closed_issues() -> None:
    root = Path(__file__).resolve().parents[2]
    text = (root / "site" / "app.js").read_text(encoding="utf-8")
    start = text.index("function badgeForRun")
    end = text.index("function renderDayStatus", start)
    body = text[start:end]
    assert '.filter((i) => i.state === "open")' in body
    assert "state.issues.map(" not in body


def test_build_dashboard_scope_missing_is_exploitable_and_safe(tmp_path: Path) -> None:
    analytics = {
        "status": "scope_missing",
        "generated_at": "2027-01-01T06:40:00Z",
        "message": f"scope absent token={FAKE_PAT} contact auteur@example.com",
        "window": {"start_date": "2026-12-26", "end_date": "2027-01-01", "days": 7},
        "duration_buckets": {"min_s": 40, "max_s": 55},
        "published_videos": 4,
        "matched_videos": 0,
        "totals": {
            "videos": 4,
            "matched_videos": 0,
            "views": 0,
            "minutes_watched": 0.0,
            "avg_view_duration_s": None,
            "avg_view_percentage": None,
        },
        "by_style": {},
        "by_voice": {},
        "by_duration_bucket": {},
        "groups": [{"email": "auteur@example.com", "token": FAKE_PAT}],
        "raw_log_path": "C:\\Users\\Alice\\analytics.log",
    }
    root = _make_root(tmp_path, analytics=analytics)
    dashboard = bs.build_dashboard(root, now=NOW)
    data = dashboard["analytics"]
    assert data["available"] is True
    assert data["status"] == "scope_missing"
    assert data["totals"]["views"] == 0
    text = json.dumps(dashboard, ensure_ascii=False)
    assert "message" not in data
    assert "groups" not in data
    assert "raw_log_path" not in data
    assert FAKE_PAT not in text and "auteur@example.com" not in text

    out = tmp_path / "site_scope_missing"
    res = bs.build_site(out, root=root, now=NOW)
    assert res["analytics_available"] is True
    built = json.loads((out / "data" / "dashboard.json").read_text(encoding="utf-8"))
    assert built["analytics"]["status"] == "scope_missing"
    assert built["analytics"]["available"] is True
