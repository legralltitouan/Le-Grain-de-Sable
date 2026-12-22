#!/usr/bin/env python3
"""Controle qualite du livrable d'un run avant publication.

Usage : python3 scripts/validate_deliverable.py --run-dir work/<run_id> [--no-registry]
Code 0 = PASS, code 1 = au moins un echec (liste dans la sortie et dans deliverable/validation.json).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import audio_qc  # noqa: E402
import registry  # noqa: E402

URL_RE = re.compile(r"https?://[^\s)\]>\"']+")
HASHTAG_RE = re.compile(r"#[A-Za-z0-9_\u00C0-\u024F]+")
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run_cmd(cmd: list[str], timeout: int = 600) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)


def ffprobe(path: Path) -> dict:
    p = run_cmd(
        ["ffprobe", "-v", "error", "-show_entries",
         "format=duration,format_name,size:stream=index,codec_type,codec_name,width,height,"
         "avg_frame_rate,r_frame_rate,pix_fmt,sample_rate,channels,bit_rate", "-of", "json", str(path)]
    )
    if p.returncode != 0:
        raise RuntimeError(f"ffprobe a echoue sur {path.name}: {p.stderr.strip()[:300]}")
    return json.loads(p.stdout or "{}")


def parse_rate(rate: str) -> float:
    try:
        if "/" in rate:
            a, b = rate.split("/", 1)
            return float(a) / float(b) if float(b) else 0.0
        return float(rate)
    except Exception:
        return 0.0


def measure_loudness(path: Path) -> tuple[float | None, float | None]:
    p = run_cmd(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-map", "0:a:0",
                 "-af", "ebur128=peak=true", "-f", "null", "-"], timeout=600)
    text = p.stderr or ""
    lufs = None
    peak = None
    m = re.findall(r"I:\s*(-?\d+(?:\.\d+)?)\s*LUFS", text)
    if m:
        lufs = float(m[-1])
    m = re.findall(r"Peak:\s*(-?\d+(?:\.\d+)?)\s*dBFS", text)
    if m:
        peak = float(m[-1])
    return lufs, peak


def find_black_segments(path: Path, min_dur: float = 1.0) -> list[tuple[float, float]]:
    p = run_cmd(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-vf",
                 f"blackdetect=d={min_dur}:pix_th=0.06", "-an", "-f", "null", "-"], timeout=600)
    out = []
    for m in re.finditer(r"black_start:(\d+(?:\.\d+)?)\s+black_end:(\d+(?:\.\d+)?)\s+black_duration:(\d+(?:\.\d+)?)", p.stderr or ""):
        out.append((float(m.group(1)), float(m.group(3))))
    return out


def validate(run_dir: Path, root: Path | None = None, check_registry_flag: bool = True) -> dict:
    root = Path(root) if root else ROOT
    run_dir = Path(run_dir)
    if not run_dir.is_absolute():
        run_dir = (root / run_dir).resolve()
    cfg = json.loads((root / "config" / "channel.json").read_text(encoding="utf-8"))
    fmt = cfg.get("format", {})
    limits = cfg.get("limits", {})
    W, H = int(fmt.get("width", 1080)), int(fmt.get("height", 1920))
    allowed_fps = [float(x) for x in fmt.get("allowed_fps", [24, 30])]
    dmin = float(limits.get("duration_min_s", fmt.get("duration_min_s", 48)))
    dmax = float(limits.get("duration_max_s", fmt.get("duration_max_s", 63)))
    min_sources = int(limits.get("min_sources", 2))
    tcfg = cfg.get("thumbnail", {})
    thumb_w, thumb_h = int(tcfg.get("width", 1080)), int(tcfg.get("height", 1920))

    errors: list[str] = []
    warnings: list[str] = []
    info: dict = {}
    deliver = run_dir / "deliverable"

    def err(msg: str) -> None:
        errors.append(msg)

    def warn(msg: str) -> None:
        warnings.append(msg)

    # --- 1. fichiers attendus -------------------------------------------------
    short = deliver / "short.mp4"
    thumb = deliver / "thumbnail.jpg"
    meta_path = deliver / "meta.json"
    film = deliver / "film"
    for f in (short, thumb, meta_path):
        if not f.is_file():
            err(f"fichier manquant : {f.relative_to(root) if f.is_relative_to(root) else f}")
    if not film.is_dir():
        err("dossier manquant : deliverable/film/")
    else:
        for name in ("index.html", "TREATMENT.md", "CREDITS", "FACTS.md", "build.sh", "events.json"):
            if not (film / name).is_file():
                err(f"fichier manquant dans film/ : {name}")
        if not list(film.glob("*.srt")):
            err("sous-titres manquants : deliverable/film/*.srt")
        final_in_film = film / "final.mp4"
        if not final_in_film.is_file():
            err("fichier manquant : deliverable/film/final.mp4")
        elif short.is_file() and sha256_file(final_in_film) != sha256_file(short):
            err("deliverable/short.mp4 doit etre la copie exacte de deliverable/film/final.mp4")

    # --- 2. video -------------------------------------------------------------
    duration = None
    video_sha = None
    if short.is_file():
        try:
            pr = ffprobe(short)
            streams = pr.get("streams", [])
            v = next((s for s in streams if s.get("codec_type") == "video"), None)
            a = next((s for s in streams if s.get("codec_type") == "audio"), None)
            info["format"] = pr.get("format", {})
            info["video"] = v
            info["audio"] = a
            if not v:
                err("aucun flux video dans short.mp4")
            else:
                if v.get("codec_name") != "h264":
                    err(f"codec video {v.get('codec_name')} != h264")
                if (v.get("width"), v.get("height")) != (W, H):
                    err(f"resolution {v.get('width')}x{v.get('height')} != {W}x{H}")
                if v.get("pix_fmt") != "yuv420p":
                    err(f"pix_fmt {v.get('pix_fmt')} != yuv420p")
                fps = parse_rate(v.get("avg_frame_rate") or v.get("r_frame_rate") or "0/1")
                info["fps"] = round(fps, 3)
                if not any(abs(fps - af) <= 0.15 for af in allowed_fps):
                    err(f"fps {fps:.2f} hors {allowed_fps}")
            if not a:
                err("aucun flux audio dans short.mp4")
            else:
                if a.get("codec_name") != "aac":
                    err(f"codec audio {a.get('codec_name')} != aac")
                if int(a.get("channels") or 0) > 2:
                    err(f"audio {a.get('channels')} canaux (> 2)")
                if int(a.get("sample_rate") or 0) not in (44100, 48000):
                    warn(f"sample_rate audio {a.get('sample_rate')} (44100/48000 recommande)")
            duration = float(pr.get("format", {}).get("duration") or 0)
            info["duration_s"] = round(duration, 3)
            if not (dmin <= duration <= dmax):
                err(f"duree {duration:.2f} s hors de [{dmin}, {dmax}]")
            video_sha = sha256_file(short)
            info["sha256"] = video_sha
            info["size_bytes"] = short.stat().st_size
            lufs, peak = measure_loudness(short)
            info["lufs"] = lufs
            info["true_peak_dbfs"] = peak
            if lufs is None:
                err("loudness illisible (ebur128)")
            elif not (-17.5 <= lufs <= -11.0):
                err(f"loudness {lufs} LUFS hors [-17.5, -11.0] (cible -14)")
            if peak is not None and peak > -0.3:
                err(f"true peak {peak} dBFS > -0.3 dBFS")
            blacks = find_black_segments(short, min_dur=1.0)
            info["black_segments"] = blacks
            if blacks:
                err(f"segments noirs >= 1 s : {blacks}")
            # --- 2b. sante du son : pas de coupure totale, pas de longue fin sans voix
            aq = audio_qc.analyze(short, film / "events.json", duration)
            info["audio_gaps"] = aq["info"]["gaps"]
            info["last_line_end_s"] = aq["info"]["last_line_end_s"]
            info["speech_tail_s"] = aq["info"]["speech_tail_s"]
            for msg in aq["errors"]:
                err(msg)
            if (film / "events.json").is_file() and aq["info"]["last_line_end_s"] is None:
                err("events.json : aucun evenement 'line' (start/end des lignes de voix) — requis pour le controle du son")
        except Exception as exc:  # noqa: BLE001
            err(f"analyse video impossible : {exc}")

    # --- 3. miniature ---------------------------------------------------------
    if thumb.is_file():
        try:
            if thumb.stat().st_size > 2 * 1024 * 1024:
                err(f"thumbnail.jpg fait {thumb.stat().st_size/1024:.0f} Ko (> 2 Mo)")
            pr = ffprobe(thumb)
            iv = next((s for s in pr.get("streams", []) if s.get("codec_type") == "video"), None)
            tw, th = (iv.get("width"), iv.get("height")) if iv else (None, None)
            info["thumbnail"] = {"width": tw, "height": th, "codec": iv.get("codec_name") if iv else None,
                                 "bytes": thumb.stat().st_size}
            if (tw, th) != (thumb_w, thumb_h):
                err(f"thumbnail {tw}x{th} != {thumb_w}x{thumb_h} (format vertical 9:16 du short)")
            if iv and iv.get("codec_name") not in ("mjpeg", "jpeg"):
                warn(f"thumbnail codec {iv.get('codec_name')} (mjpeg attendu)")
        except Exception as exc:  # noqa: BLE001
            err(f"analyse miniature impossible : {exc}")

    # --- 4. metadonnees -------------------------------------------------------
    meta: dict = {}
    if meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            err(f"meta.json invalide : {exc}")
        if meta:
            title = str(meta.get("title") or "").strip()
            if not (10 <= len(title) <= 100):
                err(f"meta.title : {len(title)} caracteres (10–100 attendus)")
            if re.search(r"[<>]", title):
                err("meta.title contient < ou >")
            desc = str(meta.get("description") or "")
            if not (40 <= len(desc) <= 4900):
                err(f"meta.description : {len(desc)} caracteres (40–4900 attendus)")
            hashtags = HASHTAG_RE.findall(desc)
            if len(set(h.lower() for h in hashtags)) < 3:
                err("meta.description : au moins 3 hashtags distincts attendus")
            if not any(h.lower() == "#shorts" for h in hashtags + [str(x) for x in meta.get("hashtags", [])]):
                err("meta.description doit contenir #Shorts")
            tags = meta.get("tags")
            if not isinstance(tags, list) or not tags or not all(isinstance(t, str) for t in tags):
                err("meta.tags doit etre une liste de chaines non vide")
            else:
                total = sum(len(t) + 1 for t in tags)
                if total > 500:
                    err(f"meta.tags : {total} caracteres avec virgules (> 500)")
            sources = meta.get("sources") or []
            urls = [s for s in sources if isinstance(s, str) and URL_RE.match(s)]
            if len(urls) < min_sources:
                err(f"meta.sources : {len(urls)} URL(s) valides, {min_sources} minimum")
            tkey = str(meta.get("topic_key") or "")
            if not SLUG_RE.match(tkey) or len(tkey) < 4:
                err("meta.topic_key invalide (minuscules, chiffres, tirets)")
            if len(str(meta.get("topic_title") or "")) < 8:
                err("meta.topic_title manquant ou trop court")
            if str(meta.get("language") or "fr").lower() not in ("fr", "fr-fr"):
                warn(f"meta.language = {meta.get('language')} (fr attendu)")
            if duration and meta.get("duration_s") is not None:
                try:
                    if abs(float(meta["duration_s"]) - duration) > 1.5:
                        err(f"meta.duration_s {meta['duration_s']} != duree reelle {duration:.2f}")
                except (TypeError, ValueError):
                    err("meta.duration_s non numerique")
            if not str(meta.get("credits") or "").strip():
                warn("meta.credits vide")
            info["meta"] = {"topic_key": tkey, "title": title, "duration_s": meta.get("duration_s")}
        info["meta_keys"] = sorted(meta.keys())

    # --- 5. registre anti-doublon --------------------------------------------
    if meta and check_registry_flag:
        state = registry.load_state(root)
        dup = registry.find_duplicate(
            state,
            topic_key=meta.get("topic_key"),
            topic_title=meta.get("topic_title"),
            title=meta.get("title"),
            sha256=video_sha,
        )
        if dup:
            err(f"DOUBLON avec une video publiee ({dup['reason']}) : {dup['video'].get('title')} [{dup['video'].get('topic_key')}]")

    ok = not errors
    result = {"ok": ok, "errors": errors, "warnings": warnings, "info": info,
              "checked_at": registry._dt.datetime.now(registry._dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    if deliver.is_dir():
        try:
            (deliver / "validation.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        except OSError:
            pass
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--no-registry", action="store_true")
    args = ap.parse_args()
    res = validate(Path(args.run_dir), check_registry_flag=not args.no_registry)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    if res["ok"]:
        print("VALIDATION: PASS")
        return 0
    print(f"VALIDATION: FAIL ({len(res['errors'])} erreur(s))", file=sys.stderr)
    for e in res["errors"]:
        print(f"  - {e}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
