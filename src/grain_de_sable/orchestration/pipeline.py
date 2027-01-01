#!/usr/bin/env python3
"""Orchestrateur du pipeline Shorts.

Sous-commandes :
  prepare  --mode ci|local [--style SLUG] [--topic "Sujet"] [--run-id ID]
           Cree work/<run_id>/, rend TASK.md depuis prompts/freebuff_task.md, ecrit run.json et
           published_summary.txt (depuis state/published.json).
  publish  --run-dir work/<run_id> [--privacy public|unlisted|private] [--dry-run] [--publish-at ISO]
           [--advance-rotation]
           Valide le livrable, publie sur YouTube (ou simule avec --dry-run), met a jour le registre.
           Le curseur de rotation n'avance qu'apres un upload reussi (jamais en dry-run sans
           --advance-rotation).
  status   Affiche le registre et les derniers runs.
  doctor   Preflight : config/schema, state JSON, binaires et bibliotheque Lemo-Opuscar.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import uuid
from pathlib import Path

from ..common.config import load_config
from ..common.fs import gh_output, sha256_file
from ..common.paths import MissingBinaryError, find_bin, find_lemo_lib, repo_root
from ..qc.deliverable import validate
from ..state import registry
from ..state.rotation import (
    choose_style,
    load_rotation,
    now_utc,
    record_rotation,
    style_rotation,
)
from . import task_builder

ROOT = repo_root()


def py_cmd() -> str:
    return task_builder.py_cmd()


def render_task(run_id: str, run_dir: Path, cfg: dict, mode: str, style: str, topic: str | None) -> str:
    return task_builder.render_task(run_id, run_dir, cfg, mode, style, topic, root=ROOT)


def cmd_prepare(args) -> int:
    cfg = load_config()
    state = registry.load_state(ROOT)
    rotation = load_rotation(ROOT)
    style, style_idx, style_src = choose_style(cfg, state, args.style or None, rotation, ROOT)
    if not (
        Path(os.environ.get("LEMO_LIB") or str(Path.home() / "lemo-opuscar")) / "styles" / style / "STYLE.md"
    ).exists():
        print(f"prepare: attention, {style}/STYLE.md introuvable dans la lib (sera telechargee en CI)", file=sys.stderr)
    run_id = args.run_id or (dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4])
    run_dir = ROOT / "work" / run_id
    if run_dir.exists() and any(run_dir.iterdir()):
        sys.exit(f"prepare: {run_dir} existe deja et n'est pas vide")
    (run_dir / "deliverable").mkdir(parents=True, exist_ok=True)
    (run_dir / "logs").mkdir(parents=True, exist_ok=True)
    (run_dir / "voice").mkdir(parents=True, exist_ok=True)
    task_builder.write_published_summary(run_dir, ROOT)
    task = task_builder.render_task(run_id, run_dir, cfg, args.mode, style, args.topic, root=ROOT)
    task_path = run_dir / "TASK.md"
    task_path.write_text(task, encoding="utf-8", newline="\n")
    voice_cfg = cfg.get("voice", {})
    run_info = {
        "run_id": run_id,
        "mode": args.mode,
        "style": style,
        "style_index": style_idx,
        "style_source": style_src,
        "topic_override": args.topic or None,
        "created_at": now_utc(),
        "status": "prepared",
        "channel": cfg.get("channel", {}).get("name"),
        "voice": {
            "engine": "qwen",
            "model": voice_cfg.get("model", "qwen3-tts-1.7b"),
            "voice": voice_cfg.get("voice", "ryan"),
            "language": voice_cfg.get("language", "fr"),
            "speed": voice_cfg.get("speed", 1.0),
            "rate": voice_cfg.get("rate", 0),
            "gap_s": voice_cfg.get("gap_s", 0.3),
            "cast": voice_cfg.get("cast", {}),
        },
        "format": cfg.get("format", {}),
    }
    (run_dir / "run.json").write_text(json.dumps(run_info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"RUN_ID={run_id}")
    print(f"RUN_DIR=work/{run_id}")
    print(f"STYLE={style} ({style_src})")
    print(f"TASK_FILE=work/{run_id}/TASK.md")
    gh_output(run_id=run_id, run_dir=f"work/{run_id}", task_file=f"work/{run_id}/TASK.md", style=style)
    return 0


def _published_metrics(deliver: Path, validation: dict) -> tuple[float | None, float | None, float | None]:
    """Lit asr_score, loudness_lufs et true_peak_dbfs depuis deliverable/validation.json."""
    validation_info = validation.get("info")
    info: dict = validation_info if isinstance(validation_info, dict) else {}
    try:
        payload = json.loads((deliver / "validation.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        payload = None
    if isinstance(payload, dict):
        payload_info = payload.get("info")
        if isinstance(payload_info, dict):
            info = payload_info

    def metric(value: object) -> float | None:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        return float(value)

    raw_voice_asr = info.get("voice_asr")
    voice_asr = raw_voice_asr if isinstance(raw_voice_asr, dict) else {}
    return (
        metric(voice_asr.get("min_similarity")),
        metric(info.get("lufs")),
        metric(info.get("true_peak_dbfs")),
    )


def cmd_publish(args) -> int:
    cfg = load_config()
    run_dir = Path(args.run_dir)
    if not run_dir.is_absolute():
        run_dir = (ROOT / run_dir).resolve()
    if not run_dir.is_dir():
        sys.exit(f"publish: dossier de run introuvable : {run_dir}")
    deliver = run_dir / "deliverable"
    run_info_path = run_dir / "run.json"
    run_info = json.loads(run_info_path.read_text(encoding="utf-8")) if run_info_path.exists() else {}

    res = validate(run_dir, root=ROOT)
    if not res["ok"]:
        print("VALIDATION: FAIL", file=sys.stderr)
        for e in res["errors"]:
            print(f"  - {e}", file=sys.stderr)
        return 1
    print("VALIDATION: PASS")
    asr_score, loudness_lufs, true_peak_dbfs = _published_metrics(deliver, res)

    meta = json.loads((deliver / "meta.json").read_text(encoding="utf-8"))
    short = deliver / "short.mp4"
    thumb = deliver / "thumbnail.jpg"
    privacy = args.privacy or cfg.get("youtube", {}).get("privacy", "public")
    publish_at = args.publish_at or None
    if publish_at:
        privacy = "private"

    from ..publish import youtube_client as upload_youtube  # import tardif (depend des libs Google)
    from ..publish.journal import PublishJournal

    if args.dry_run:
        preview = upload_youtube.dry_run(short, thumb, meta, cfg, privacy=privacy, publish_at=publish_at)
        (deliver / "publish_preview.json").write_text(
            json.dumps(preview, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        run_info.update({"status": "dry-run-ok", "checked_at": now_utc()})
        run_info_path.write_text(json.dumps(run_info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if run_info and args.advance_rotation:
            record_rotation(run_info, ROOT, cfg, dry_run=True, advance=True)
        print("DRY-RUN: aucune publication, registre inchange, rotation inchangee.")
        gh_output(video_id="", video_url="", title=meta.get("title", ""), topic_key=meta.get("topic_key", ""))
        return 0

    journal = PublishJournal.load(run_dir)
    if journal.state == "REGISTERED" and journal.video_id:
        existing_url = f"https://youtu.be/{journal.video_id}"
        print(f"PUBLISHED: {existing_url} — {meta.get('title')} (journal REGISTERED : aucun nouvel upload)")
        gh_output(
            video_id=journal.video_id,
            video_url=existing_url,
            title=meta.get("title", ""),
            topic_key=meta.get("topic_key", ""),
        )
        return 0
    result = upload_youtube.upload_video(
        short,
        thumb,
        meta,
        cfg,
        privacy=privacy,
        publish_at=publish_at,
        require_thumbnail=args.require_thumbnail,
        journal=journal,
        thumbnail_delay_s=getattr(args, "thumbnail_delay_s", None),
    )
    (deliver / "upload_result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    entry = {
        "run_id": run_info.get("run_id", run_dir.name),
        "topic_key": meta.get("topic_key"),
        "topic_title": meta.get("topic_title"),
        "title": meta.get("title"),
        "youtube_video_id": result["video_id"],
        "youtube_url": result["url"],
        "privacy": result.get("privacy", privacy),
        "publish_at": result.get("publish_at") or publish_at,
        "published_at": result["uploaded_at"],
        "thumbnail_set": result.get("thumbnail_set", False),
        "thumbnail_mode": result.get("thumbnail_mode", ""),
        "sha256": res["info"].get("sha256"),
        "duration_s": res["info"].get("duration_s"),
        "asr_score": asr_score,
        "loudness_lufs": loudness_lufs,
        "true_peak_dbfs": true_peak_dbfs,
        "style": run_info.get("style") or meta.get("style"),
        "voice": run_info.get("voice"),
        "thumbnail_sha256": sha256_file(thumb),
        "sources": meta.get("sources", []),
    }
    registry.record_published(entry, ROOT)
    journal.mark_registered(video_id=result["video_id"], topic_key=meta.get("topic_key"))
    # La rotation n'avance qu'apres un upload YouTube et un enregistrement reussis.
    if run_info:
        record_rotation(run_info, ROOT, cfg, dry_run=False)
    run_info.update(
        {
            "status": "published",
            "published_at": result["uploaded_at"],
            "video_id": result["video_id"],
            "video_url": result["url"],
        }
    )
    run_info_path.write_text(json.dumps(run_info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"PUBLISHED: {result['url']} — {meta.get('title')}")
    print(f"REGISTRY: state/published.json mis a jour ({entry['topic_key']})")
    gh_output(
        video_id=result["video_id"],
        video_url=result["url"],
        title=meta.get("title", ""),
        topic_key=meta.get("topic_key", ""),
    )
    return 0


def cmd_status(_args) -> int:
    cfg = load_config()
    state = registry.load_state(ROOT)
    print(f"Videos publiees : {len(state.get('videos', []))}")
    rot = style_rotation(cfg)
    if rot:
        rs = load_rotation(ROOT)
        nxt, idx, _ = choose_style(cfg, state, None, rs, ROOT)
        pos = (idx if idx is not None else 0) + 1
        print(f"Rotation des styles : {' -> '.join(rot)}")
        print(f"Prochain style : {nxt} (position {pos}/{len(rot)}, curseur state/rotation.json)")
        raw_hist = rs.get("history")
        hist: list = raw_hist if isinstance(raw_hist, list) else []
        if hist:
            last = hist[-1]
            print(f"Dernier run enregistre : {last.get('run_id')} — {last.get('style')} ({last.get('result')})")
    print(registry.render_summary(state))
    work = ROOT / "work"
    if work.is_dir():
        runs = sorted([p for p in work.iterdir() if p.is_dir()], reverse=True)[:10]
        print("Derniers runs :")
        for r in runs:
            status = "?"
            try:
                status = json.loads((r / "run.json").read_text(encoding="utf-8")).get("status", "?")
            except Exception:
                pass
            flags = ("DONE" if (r / "DONE").exists() else "") + (" FAILED" if (r / "FAILED").exists() else "")
            print(f"  {r.name}  {status} {flags}".rstrip())
    return 0


def cmd_doctor(_args) -> int:
    """Preflight local/CI : config, schema, state JSON, binaires, Lemo-Opuscar."""
    failures = 0
    warnings = 0

    def report(level: str, label: str, detail: str = "") -> None:
        nonlocal failures, warnings
        if level == "FAIL":
            failures += 1
        elif level == "WARN":
            warnings += 1
        suffix = f" — {detail}" if detail else ""
        print(f"[{level}] {label}{suffix}")

    try:
        cfg = load_config(ROOT)
        rot = style_rotation(cfg)
        report("OK", "config/channel.json + schema", f"{len(rot)} styles en rotation")
    except Exception as exc:  # noqa: BLE001
        report("FAIL", "config/channel.json + schema", str(exc))

    for name in ("published.json", "rotation.json"):
        path = ROOT / "state" / name
        if not path.is_file():
            report("FAIL" if name == "published.json" else "WARN", f"state/{name}", "absent")
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            report("FAIL", f"state/{name}", f"JSON invalide : {exc}")
            continue
        if name == "published.json":
            ok = (
                isinstance(data, dict) and isinstance(data.get("version"), int) and isinstance(data.get("videos"), list)
            )
        else:
            ok = (
                isinstance(data, dict) and isinstance(data.get("cursor"), int) and isinstance(data.get("history"), list)
            )
        report("OK" if ok else "FAIL", f"state/{name}", "lisible" if ok else "structure inattendue")

    for tool in ("ffmpeg", "ffprobe", "node"):
        try:
            report("OK", f"binaire {tool}", find_bin(tool, f"{tool}.exe"))
        except MissingBinaryError as exc:
            report("FAIL", f"binaire {tool}", str(exc))
    for tool in ("git", "tmux", "speech"):
        try:
            report("OK", f"binaire {tool}", find_bin(tool, f"{tool}.exe"))
        except MissingBinaryError as exc:
            report("WARN", f"binaire {tool}", str(exc))

    lemo = find_lemo_lib()
    if lemo:
        report("OK", "bibliotheque Lemo-Opuscar", str(lemo))
    else:
        report("WARN", "bibliotheque Lemo-Opuscar", "LEMO_LIB / ~/lemo-opuscar introuvable (requise pour le rendu)")

    if failures:
        print(f"DOCTOR: FAIL ({failures} erreur(s), {warnings} avertissement(s))")
        return 1
    print(f"DOCTOR: OK ({warnings} avertissement(s))")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("prepare")
    p.add_argument("--mode", choices=["ci", "local"], default="local")
    p.add_argument("--style", default="")
    p.add_argument("--topic", default="")
    p.add_argument("--run-id", default="")
    p.set_defaults(func=cmd_prepare)

    p = sub.add_parser("publish")
    p.add_argument("--run-dir", required=True)
    p.add_argument("--privacy", choices=["public", "unlisted", "private"], default="")
    p.add_argument("--publish-at", default="", help="date ISO 8601 (le statut passe a private + publishAt)")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--require-thumbnail", action="store_true")
    p.add_argument(
        "--thumbnail-delay-s",
        type=float,
        default=None,
        help="attente en secondes avant la miniature si youtube.readonly est absent (defaut 90, env YOUTUBE_THUMB_DELAY_S)",
    )
    p.add_argument(
        "--advance-rotation",
        action="store_true",
        help="en dry-run uniquement : avancer quand meme le curseur state/rotation.json",
    )
    p.set_defaults(func=cmd_publish)

    p = sub.add_parser("status")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("doctor")
    p.set_defaults(func=cmd_doctor)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
