"""Supervision locale de ``speech serve`` (loopback) avec repli CLI transparent.

API reelle de speech.cpp 0.20.0 (docs/server.md) :
  - ``speech serve MODEL... --host 127.0.0.1 --port N [--device NAME] [--threads N]``
  - ``GET /health`` -> ``{"status":"ok"}``
  - ``POST /v1/audio/speech`` JSON ``{"input", "voice", "response_format":"wav", ...}`` -> WAV
  - ``POST /v1/audio/transcriptions`` multipart ``file`` + ``response_format=json`` -> ``{"text": ...}``

Le serveur garde les modeles TTS et ASR en RAM (zero cold-start entre lignes). S'il est
indisponible (binaire absent, ``SPEECH_SERVE=0``, demarrage ou requete en echec), chaque appel
reprend le CLI ``speech tts`` / ``speech asr`` sans erreur bloquante.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from ..common.paths import MissingBinaryError, find_bin


class SpeechServerUnavailable(RuntimeError):
    """Le serveur local n'a pas pu demarrer ou repondre."""


def find_speech_bin(explicit: str | None = None) -> str:
    fallback = [
        os.path.expanduser("~/.local/bin/speech"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "speech", "speech.exe"),
    ]
    try:
        return find_bin(
            "speech",
            "speech.exe",
            env_var="SPEECH_BIN",
            extra_candidates=[explicit] if explicit else None,
            fallback_candidates=fallback,
        )
    except MissingBinaryError:
        sys.exit(
            "gds voice: binaire `speech` introuvable.\n"
            "  Linux/macOS : bash scripts/install_speechcpp.sh\n"
            "  Windows     : telecharger speech-<version>-windows-x64-vulkan.zip (github.com/nyosegawa/speech.cpp/releases)\n"
            "  ou definir SPEECH_BIN=/chemin/vers/speech"
        )


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _http_error_detail(exc: urllib.error.HTTPError) -> str:
    """Message d'une HTTPError du serveur speech avec le corps de reponse (300 caracteres max)."""
    body = ""
    try:
        raw = exc.read()
    except Exception:  # noqa: BLE001
        raw = b""
    if isinstance(raw, (bytes, bytearray)):
        body = bytes(raw).decode("utf-8", errors="replace").strip()
    elif raw:
        body = str(raw).strip()
    detail = f"HTTP {exc.code}"
    if body:
        detail += f" : {body[:300]}"
    return detail


def _parse_asr_output(stdout: str) -> str:
    """Texte d'une sortie ``speech asr --format json`` (un objet JSON par fichier/ligne)."""
    lines = [ln.strip() for ln in (stdout or "").splitlines() if ln.strip()]
    for raw in reversed(lines):
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            if "text" in obj:
                return str(obj.get("text") or "")
            if isinstance(obj.get("segments"), list):
                return " ".join(str(s.get("text") or "") for s in obj["segments"] if isinstance(s, dict))
    return (stdout or "").strip()


def tts_cli(
    speech: str,
    model: str,
    voice: str,
    language: str,
    instruct: str,
    seed: int,
    text: str,
    out_tmp: Path,
    device: str | None = None,
    threads: int | None = None,
    timeout: float = 600.0,
) -> None:
    """Repli CLI : ``speech tts MODEL -o FILE ...`` (comportement historique)."""
    cmd = [speech, "tts", model, "--voice", voice, "--language", language, "--seed", str(seed), "-o", str(out_tmp)]
    if instruct:
        cmd += ["--instructions", instruct]
    if device:
        cmd += ["--device", device]
    if threads:
        cmd += ["--threads", str(threads)]
    cmd += ["--", text]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"speech tts a depasse {timeout:.0f}s") from exc
    if p.returncode != 0 or not out_tmp.is_file() or out_tmp.stat().st_size <= 1000:
        err = (p.stderr or p.stdout or "").strip()[-400:]
        raise RuntimeError(f"speech a echoue (code {p.returncode}) : {err}")


def asr_cli(
    speech: str,
    model: str,
    wav: Path,
    *,
    device: str | None = None,
    threads: int | None = None,
    timeout: float = 300.0,
) -> dict[str, Any]:
    """Repli CLI : ``speech asr MODEL --format json WAV`` avec timeout explicite."""
    cmd = [speech, "asr", model, "--format", "json"]
    if device:
        cmd += ["--device", device]
    if threads:
        cmd += ["--threads", str(threads)]
    cmd.append(str(wav))
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"text": "", "returncode": -1, "error": f"speech asr a depasse {timeout:.0f}s", "source": "cli"}
    except OSError as exc:
        return {"text": "", "returncode": -1, "error": str(exc), "source": "cli"}
    text = _parse_asr_output(p.stdout or "") if p.returncode == 0 else ""
    return {
        "text": text,
        "returncode": p.returncode,
        "error": "" if p.returncode == 0 else (p.stderr or "").strip()[-300:],
        "source": "cli",
    }


class SpeechSession:
    """Session TTS+ASR : tente ``speech serve`` une fois, sinon repli CLI par appel.

    Utilisable comme context manager ; le processus serveur est toujours arrete (``finally``).
    Le demarrage est paresseux : aucune ressource n'est chargee si toutes les lignes sont en cache.
    """

    def __init__(
        self,
        speech_bin: str,
        *,
        tts_model: str | None = None,
        asr_model: str | None = None,
        device: str | None = None,
        threads: int | None = None,
        startup_timeout: float = 120.0,
        request_timeout: float = 600.0,
        enabled: bool | None = None,
    ) -> None:
        self.speech = speech_bin
        self.tts_model = tts_model
        self.asr_model = asr_model
        self.device = device
        self.threads = threads
        self.startup_timeout = max(5.0, float(startup_timeout))
        self.request_timeout = max(5.0, float(request_timeout))
        if enabled is None:
            enabled = os.environ.get("SPEECH_SERVE", "1").strip() != "0"
        self.enabled = bool(enabled) and bool(tts_model or asr_model)
        self._checked = False
        self._available = False
        self._tts_server_ok = True
        self._asr_server_ok = True
        self._serve_reason = ""
        self.tts_cli_reason = ""
        self._proc: subprocess.Popen[bytes] | None = None
        self._log: Any = None
        self._base_url = ""
        self.served_tts = 0
        self.served_asr = 0
        self.cli_tts = 0
        self.cli_asr = 0

    # --- cycle de vie -------------------------------------------------------
    def __enter__(self) -> SpeechSession:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        proc = self._proc
        self._proc = None
        self._available = False
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=5)
            except Exception:  # noqa: BLE001
                try:
                    proc.kill()
                except Exception:  # noqa: BLE001
                    pass
        log = self._log
        self._log = None
        if log is not None:
            try:
                log.close()
            except Exception:  # noqa: BLE001
                pass

    def _warn_once(self, feature: str, reason: object) -> None:
        flag = f"_warned_{feature}"
        if not getattr(self, flag, False):
            setattr(self, flag, True)
            print(f"[speech] serve indisponible pour {feature} ({reason}) : repli CLI.", file=sys.stderr, flush=True)

    def _probe_supported(self) -> bool:
        try:
            p = subprocess.run(
                [self.speech, "serve", "--help"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15,
            )
            return p.returncode == 0
        except Exception:  # noqa: BLE001
            return False

    def _ensure_available(self) -> bool:
        if self._checked:
            return self._available
        self._checked = True
        if not self.enabled:
            self._serve_reason = (
                "SPEECH_SERVE=0" if os.environ.get("SPEECH_SERVE", "1").strip() == "0" else "serve desactive"
            )
            return False
        if not self._probe_supported():
            self._serve_reason = "sous-commande `serve` absente"
            self._warn_once("serve", self._serve_reason)
            return False
        try:
            self._start()
            self._available = True
        except Exception as exc:  # noqa: BLE001
            self._serve_reason = str(exc)
            self._warn_once("serve", exc)
            self.close()
            self._available = False
        return self._available

    def tts_mode_label(self, source: str) -> str:
        """Libelle de log du mode TTS : `serve` ou `cli (raison)`."""
        if source == "server":
            return "serve"
        return f"cli ({self.tts_cli_reason or self._serve_reason or 'serve indisponible'})"

    def _start(self) -> None:
        port = _free_port()
        models = [m for m in (self.tts_model, self.asr_model) if m]
        cmd = [self.speech, "serve", *models, "--host", "127.0.0.1", "--port", str(port)]
        if self.device:
            cmd += ["--device", self.device]
        if self.threads:
            cmd += ["--threads", str(self.threads)]
        log_file = tempfile.TemporaryFile(mode="w+t", encoding="utf-8", errors="replace")
        try:
            proc = subprocess.Popen(cmd, stdout=log_file, stderr=subprocess.STDOUT)
        except OSError as exc:
            log_file.close()
            raise SpeechServerUnavailable(f"lancement de speech serve impossible : {exc}") from exc
        self._proc = proc
        self._log = log_file
        self._base_url = f"http://127.0.0.1:{port}"
        deadline = time.monotonic() + self.startup_timeout
        last_err = ""
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                raise SpeechServerUnavailable(
                    f"speech serve s'est arrete (code {proc.returncode}) : {self._log_tail()}"
                )
            try:
                with urllib.request.urlopen(f"{self._base_url}/health", timeout=2) as resp:
                    payload = json.loads(resp.read().decode("utf-8", errors="replace"))
                if isinstance(payload, dict) and payload.get("status") == "ok":
                    return
                last_err = f"health inattendue : {payload}"
            except Exception as exc:  # noqa: BLE001
                last_err = str(exc)
            time.sleep(0.25)
        raise SpeechServerUnavailable(f"healthcheck /health en echec apres {self.startup_timeout:.0f}s ({last_err})")

    def _log_tail(self) -> str:
        log = self._log
        if log is None:
            return ""
        try:
            log.flush()
            log.seek(0)
            data = log.read()
            return data[-400:].replace("\n", " / ")
        except Exception:  # noqa: BLE001
            return ""

    # --- requetes -----------------------------------------------------------
    def _post_json(self, path: str, payload: dict[str, Any], timeout: float) -> bytes:
        req = urllib.request.Request(
            self._base_url + path,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return bytes(resp.read())

    def _post_multipart(
        self, path: str, fields: dict[str, str], file_field: str, file_path: Path, timeout: float
    ) -> bytes:
        boundary = "----gds" + uuid.uuid4().hex
        chunks: list[bytes] = []
        for name, value in fields.items():
            chunks.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
        chunks.append(
            (
                f'--{boundary}\r\nContent-Disposition: form-data; name="{file_field}"; '
                f'filename="{file_path.name}"\r\nContent-Type: audio/wav\r\n\r\n'
            ).encode()
        )
        chunks.append(file_path.read_bytes())
        chunks.append(b"\r\n")
        chunks.append(f"--{boundary}--\r\n".encode())
        body = b"".join(chunks)
        req = urllib.request.Request(
            self._base_url + path,
            data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return bytes(resp.read())

    def synthesize(
        self,
        *,
        text: str,
        voice: str,
        language: str,
        instruct: str,
        seed: int,
        out_wav: Path,
        timeout: float | None = None,
    ) -> str:
        """Genere une ligne WAV ; retourne ``server`` ou ``cli`` (repli transparent)."""
        if self._tts_server_ok and self._ensure_available():
            try:
                payload: dict[str, Any] = {
                    "input": text,
                    "voice": voice,
                    "response_format": "wav",
                    "seed": int(seed),
                }
                if language:
                    payload["language"] = language
                if instruct:
                    payload["instructions"] = instruct
                data = self._post_json("/v1/audio/speech", payload, timeout or self.request_timeout)
                if len(data) <= 1000:
                    raise SpeechServerUnavailable(f"WAV vide ({len(data)} octets)")
                out_wav.write_bytes(data)
                self.served_tts += 1
                return "server"
            except urllib.error.HTTPError as exc:
                self._tts_server_ok = False
                self.tts_cli_reason = _http_error_detail(exc)
                self._warn_once("tts", self.tts_cli_reason)
            except Exception as exc:  # noqa: BLE001
                self._tts_server_ok = False
                self.tts_cli_reason = str(exc)
                self._warn_once("tts", exc)
        if not self.tts_cli_reason:
            self.tts_cli_reason = self._serve_reason or "serve deja en echec"
        tts_cli(
            self.speech,
            self.tts_model or "",
            voice,
            language,
            instruct,
            seed,
            text,
            out_wav,
            device=self.device,
            threads=self.threads,
            timeout=timeout or self.request_timeout,
        )
        self.cli_tts += 1
        return "cli"

    def transcribe(self, wav: Path, *, timeout: float | None = None) -> dict[str, Any]:
        """Transcrit un WAV ; retourne ``{'text', 'returncode', 'error', 'source'}``."""
        if self._asr_server_ok and self._ensure_available():
            try:
                data = self._post_multipart(
                    "/v1/audio/transcriptions",
                    {"response_format": "json"},
                    "file",
                    Path(wav),
                    timeout or self.request_timeout,
                )
                obj = json.loads(data.decode("utf-8", errors="replace"))
                if not isinstance(obj, dict) or "text" not in obj:
                    raise SpeechServerUnavailable(f"reponse transcription inattendue : {str(obj)[:120]}")
                self.served_asr += 1
                return {"text": str(obj.get("text") or ""), "returncode": 0, "error": "", "source": "server"}
            except urllib.error.HTTPError as exc:
                self._asr_server_ok = False
                self._warn_once("asr", _http_error_detail(exc))
            except Exception as exc:  # noqa: BLE001
                self._asr_server_ok = False
                self._warn_once("asr", exc)
        res = asr_cli(
            self.speech,
            self.asr_model or "",
            Path(wav),
            device=self.device,
            threads=self.threads,
            timeout=timeout or self.request_timeout,
        )
        self.cli_asr += 1
        return res


def model_names_list(models: Sequence[str]) -> str:
    return " ".join(m for m in models if m)
