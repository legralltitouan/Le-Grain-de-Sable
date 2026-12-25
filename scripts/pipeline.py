#!/usr/bin/env python3
"""Orchestrateur du pipeline Shorts.

Sous-commandes :
  prepare  --mode ci|local [--style SLUG] [--topic "Sujet"] [--run-id ID]
           Cree work/<run_id>/, rend TASK.md depuis prompts/freebuff_task.md et ecrit run.json.
  publish  --run-dir work/<run_id> [--privacy public|unlisted|private] [--dry-run] [--publish-at ISO]
           Valide le livrable, publie sur YouTube (ou simule avec --dry-run), met a jour le registre.
  status   Affiche le registre et les derniers runs.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shlex
import shutil
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import registry  # noqa: E402
from validate_deliverable import validate  # noqa: E402


def now_utc() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_config() -> dict:
    return json.loads((ROOT / "config" / "channel.json").read_text(encoding="utf-8"))


def gh_output(**kv) -> None:
    path = os.environ.get("GITHUB_OUTPUT")
    if not path:
        return
    with open(path, "a", encoding="utf-8") as fh:
        for k, v in kv.items():
            fh.write(f"{k}={v}\n")


def py_cmd() -> str:
    return "python" if os.name == "nt" else "python3"


def style_rotation(cfg: dict) -> list[str]:
    rot = [str(s).strip() for s in (cfg.get("style_rotation") or []) if str(s).strip()]
    if not rot:
        one = str(cfg.get("style", "")).strip()
        rot = [one] if one and one != "auto" else []
    return rot


ROTATION_JSON = ROOT / "state" / "rotation.json"


def load_rotation(root: Path | None = None) -> dict:
    """Curseur de la rotation des styles (state/rotation.json)."""
    path = (Path(root) if root else ROOT) / "state" / "rotation.json"
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_rotation(data: dict, root: Path | None = None) -> None:
    path = (Path(root) if root else ROOT) / "state" / "rotation.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    data["updated_at"] = now_utc()
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def choose_style(cfg: dict, state: dict, explicit: str | None = None,
                 rotation: dict | None = None) -> tuple[str, int | None, str]:
    """Style du prochain short : explicite, sinon suivant de la rotation.
    La rotation suit le curseur `state/rotation.json` (avance apres chaque run valide, dry-run
    compris) ; sans fichier de rotation, elle retombe sur le nombre de videos publiees.
    Retourne (style, index dans la rotation ou None, source)."""
    rot = style_rotation(cfg)
    if explicit and explicit != "auto":
        return explicit, (rot.index(explicit) if explicit in rot else None), "explicit"
    if not rot:
        sys.exit("prepare: aucun style defini. Passe --style <slug> ou renseigne style_rotation dans config/channel.json.")
    cur = rotation if rotation is not None else load_rotation()
    cursor = cur.get("cursor")
    if not isinstance(cursor, int):
        cursor = len(state.get("videos", []))
    idx = cursor % len(rot)
    return rot[idx], idx, "rotation"


def record_rotation(run_info: dict, dry_run: bool, root: Path | None = None) -> dict:
    """Apres un run valide (dry-run ou publication), avance le curseur apres le style produit."""
    cfg = load_config()
    rot = style_rotation(cfg)
    style = str(run_info.get("style") or "")
    run_id = str(run_info.get("run_id") or "")
    data = load_rotation(root)
    hist = data.get("history") if isinstance(data.get("history"), list) else []
    if run_id and any(isinstance(h, dict) and h.get("run_id") == run_id for h in hist):
        return data
    cursor = data.get("cursor")
    if not isinstance(cursor, int):
        cursor = 0
    if rot and style in rot:
        cursor = (rot.index(style) + 1) % len(rot)
    data["cursor"] = cursor
    hist.append({
        "run_id": run_id,
        "style": style,
        "mode": run_info.get("mode"),
        "result": "dry-run" if dry_run else "published",
        "at": now_utc(),
    })
    data["history"] = hist[-40:]
    save_rotation(data, root)
    if rot:
        print(f"ROTATION: prochain style = {rot[cursor]} (position {cursor + 1}/{len(rot)})")
    return data


def render_task(run_id: str, run_dir: Path, cfg: dict, mode: str, style: str, topic: str | None) -> str:
    fmt = cfg.get("format", {})
    voice = cfg.get("voice", {})
    limits = cfg.get("limits", {})
    workers = os.environ.get("PRODUCTION_WORKERS") or ("4" if mode == "ci" else "4")
    lib = os.environ.get("LEMO_LIB") or str(Path.home() / "lemo-opuscar")
    engine = "qwen"
    model = str(voice.get("model") or "qwen3-tts-1.7b")
    speaker = str(voice.get("voice") or "ryan")
    if topic:
        directive = (
            f"**Sujet impose par l'operateur : « {topic} ».** Traite exactement ce sujet "
            "(verifie les faits, les dates et les sources ; ne deforme pas l'histoire)."
        )
    else:
        directive = (
            "**Choisis toi-meme un sujet neuf** (aucune contrainte d'operateur). "
            "Pose-toi la question : quel fait divers ferait un film court inoubliable ?"
        )
    run_abs = str(run_dir.resolve()).replace("\\", "/")
    tts_argv = [
        py_cmd(), "scripts/qwen_tts.py",
        "--lines", f"{run_abs}/voice/lines.json",
        "--out", f"{run_abs}/voice",
        "--concat", f"{run_abs}/voice/narration.wav",
        "--model", model,
        "--voice", speaker,
        "--language", str(voice.get("language", "fr")),
        "--speed", str(voice.get("speed", 1.0)),
        "--rate", str(voice.get("rate", 4.8)),
        "--gap", str(voice.get("gap_s", 0.28)),
        "--seed", str(voice.get("seed", 42)),
        "--threads", str(workers),
    ]
    instruct = voice.get("instruct")
    if instruct:
        tts_argv += ["--instruct", str(instruct)]
    if os.environ.get("SPEECH_BIN"):
        tts_argv += ["--speech-bin", os.environ["SPEECH_BIN"]]
    if os.environ.get("SPEECH_DEVICE"):
        tts_argv += ["--device", os.environ["SPEECH_DEVICE"]]
    mapping = {
        "{{RUN_ID}}": run_id,
        "{{RUN_DIR}}": f"work/{run_id}",
        "{{RUN_DIR_ABS}}": str(run_dir.resolve()).replace("\\", "/"),
        "{{DATE}}": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d"),
        "{{MODE}}": mode,
        "{{STYLE}}": style,
        "{{CHANNEL_NAME}}": cfg.get("channel", {}).get("name", "Shorts"),
        "{{LIB}}": lib,
        "{{PY}}": py_cmd(),
        "{{FPS}}": str(fmt.get("fps", 24)),
        "{{WORKERS}}": str(workers),
        "{{DURATION_TARGET}}": str(fmt.get("duration_target_s", 60)),
        "{{DURATION_MIN}}": str(limits.get("duration_min_s", fmt.get("duration_min_s", 48))),
        "{{DURATION_MAX}}": str(limits.get("duration_max_s", fmt.get("duration_max_s", 63))),
        "{{SPEAKER}}": speaker,
        "{{VOICE_ENGINE}}": engine,
        "{{VOICE_MODEL}}": model,
        "{{VOICE_RATE}}": str(voice.get("rate", 4.8)),
        "{{GAP_S}}": str(voice.get("gap_s", 0.28)),
        "{{CAST_JSON}}": json.dumps(voice.get("cast", {}), ensure_ascii=False),
        "{{TOPIC_DIRECTIVE}}": directive,
        "{{CONFIG_JSON}}": json.dumps(cfg, ensure_ascii=False, indent=2),
        "{{REGISTRY_TXT}}": registry.registry_excerpt(ROOT).rstrip("\n"),
        "{{TTS_CMD}}": " ".join(shlex.quote(a) if " " in a or '"' in a else a for a in tts_argv),
    }
    template = (ROOT / "prompts" / "freebuff_task.md").read_text(encoding="utf-8")
    for key, value in mapping.items():
        template = template.replace(key, value)
    return template


def cmd_prepare(args) -> int:
    cfg = load_config()
    state = registry.load_state(ROOT)
    rotation = load_rotation()
    style, style_idx, style_src = choose_style(cfg, state, args.style or None, rotation)
    if not (Path(os.environ.get("LEMO_LIB") or str(Path.home() / "lemo-opuscar")) / "styles" / style / "STYLE.md").exists():
        print(f"prepare: attention, {style}/STYLE.md introuvable dans la lib (sera telechargee en CI)", file=sys.stderr)
    run_id = args.run_id or (dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4])
    run_dir = ROOT / "work" / run_id
    if run_dir.exists() and any(run_dir.iterdir()):
        sys.exit(f"prepare: {run_dir} existe deja et n'est pas vide")
    (run_dir / "deliverable").mkdir(parents=True, exist_ok=True)
    (run_dir / "logs").mkdir(parents=True, exist_ok=True)
    (run_dir / "voice").mkdir(parents=True, exist_ok=True)
    task = render_task(run_id, run_dir, cfg, args.mode, style, args.topic)
    task_path = run_dir / "TASK.md"
    task_path.write_text(task, encoding="utf-8", newline="\n")
    voice_cfg = cfg.get("voice", {})
    run_info = {
        "run_id": run_id, "mode": args.mode, "style": style, "style_index": style_idx,
        "style_source": style_src, "topic_override": args.topic or None,
        "created_at": now_utc(), "status": "prepared", "channel": cfg.get("channel", {}).get("name"),
        "voice": {
            "engine": "qwen",
            "model": voice_cfg.get("model", "qwen3-tts-1.7b"),
            "voice": voice_cfg.get("voice", "ryan"),
            "language": voice_cfg.get("language", "fr"),
            "speed": voice_cfg.get("speed", 1.0),
            "rate": voice_cfg.get("rate", 4.8),
            "gap_s": voice_cfg.get("gap_s", 0.28),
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

    res = validate(run_dir)
    if not res["ok"]:
        print("VALIDATION: FAIL", file=sys.stderr)
        for e in res["errors"]:
            print(f"  - {e}", file=sys.stderr)
        return 1
    print("VALIDATION: PASS")

    # la rotation avance pour tout run valide (simulation comprise) ; le registre anti-doublon,
    # lui, n'enregistre que les videos reellement publiees.
    if run_info:
        record_rotation(run_info, dry_run=args.dry_run)

    meta = json.loads((deliver / "meta.json").read_text(encoding="utf-8"))
    short = deliver / "short.mp4"
    thumb = deliver / "thumbnail.jpg"
    privacy = args.privacy or cfg.get("youtube", {}).get("privacy", "public")
    publish_at = args.publish_at or None
    if publish_at:
        privacy = "private"

    import upload_youtube  # import tardif (depend des libs Google)

    if args.dry_run:
        preview = upload_youtube.dry_run(short, thumb, meta, cfg, privacy=privacy, publish_at=publish_at)
        (deliver / "publish_preview.json").write_text(json.dumps(preview, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        run_info.update({"status": "dry-run-ok", "checked_at": now_utc()})
        run_info_path.write_text(json.dumps(run_info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print("DRY-RUN: aucune publication, registre inchange.")
        gh_output(video_id="", video_url="", title=meta.get("title", ""), topic_key=meta.get("topic_key", ""))
        return 0

    result = upload_youtube.upload_video(
        short, thumb, meta, cfg, privacy=privacy, publish_at=publish_at,
        require_thumbnail=args.require_thumbnail,
    )
    (deliver / "upload_result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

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
        "style": run_info.get("style") or meta.get("style"),
        "voice": run_info.get("voice"),
        "thumbnail_sha256": upload_youtube.sha256_file(thumb),
        "sources": meta.get("sources", []),
    }
    registry.record_published(entry)
    run_info.update({"status": "published", "published_at": result["uploaded_at"],
                     "video_id": result["video_id"], "video_url": result["url"]})
    run_info_path.write_text(json.dumps(run_info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"PUBLISHED: {result['url']} — {meta.get('title')}")
    print(f"REGISTRY: state/published.txt mis a jour ({entry['topic_key']})")
    gh_output(video_id=result["video_id"], video_url=result["url"], title=meta.get("title", ""),
              topic_key=meta.get("topic_key", ""))
    return 0


def cmd_status(_args) -> int:
    cfg = load_config()
    state = registry.load_state()
    print(f"Videos publiees : {len(state.get('videos', []))}")
    rot = style_rotation(cfg)
    if rot:
        rs = load_rotation()
        nxt, idx, _ = choose_style(cfg, state, None, rs)
        print(f"Rotation des styles : {' -> '.join(rot)}")
        print(f"Prochain style : {nxt} (position {idx + 1}/{len(rot)}, curseur state/rotation.json)")
        hist = rs.get("history") if isinstance(rs.get("history"), list) else []
        if hist:
            last = hist[-1]
            print(f"Dernier run enregistre : {last.get('run_id')} — {last.get('style')} ({last.get('result')})")
    print(registry.render_txt(state))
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
    p.set_defaults(func=cmd_publish)

    p = sub.add_parser("status")
    p.set_defaults(func=cmd_status)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
