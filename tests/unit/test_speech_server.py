"""speech_server / vad hors-ligne (Lot 5) : serveur loopback simule + repli CLI."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

from grain_de_sable.voice import speech_server, vad


def test_parse_asr_output_json_and_text() -> None:
    assert speech_server._parse_asr_output('{"text": "bonjour tout le monde"}\n') == "bonjour tout le monde"
    assert speech_server._parse_asr_output("texte brut\n") == "texte brut"


def test_session_falls_back_to_cli_when_disabled(tmp_path: Path, monkeypatch: Any) -> None:
    calls: dict[str, Any] = {}

    def fake_tts_cli(speech, model, voice, language, instruct, seed, text, out_tmp, **kw):
        calls["tts"] = {
            "speech": speech,
            "model": model,
            "voice": voice,
            "language": language,
            "instruct": instruct,
            "seed": seed,
            "text": text,
            "device": kw.get("device"),
            "threads": kw.get("threads"),
        }
        Path(out_tmp).write_bytes(b"RIFF" + b"\0" * 2000)

    def fake_asr_cli(speech, model, wav, **kw):
        calls["asr"] = {"speech": speech, "model": model, "wav": str(wav), "device": kw.get("device")}
        return {"text": "bonjour", "returncode": 0, "error": "", "source": "cli"}

    monkeypatch.setattr(speech_server, "tts_cli", fake_tts_cli)
    monkeypatch.setattr(speech_server, "asr_cli", fake_asr_cli)
    out = tmp_path / "l01.wav"
    with speech_server.SpeechSession(
        "speech", tts_model="qwen3-tts-1.7b", asr_model="qwen3-asr-0.6b", device="cpu", threads=2, enabled=False
    ) as session:
        src = session.synthesize(text="Bonjour.", voice="ryan", language="fr", instruct="calm", seed=42, out_wav=out)
        assert src == "cli"
        assert out.is_file()
        res = session.transcribe(out)
        assert res["source"] == "cli"
        assert res["text"] == "bonjour"
    assert calls["tts"]["device"] == "cpu"
    assert calls["tts"]["threads"] == 2
    assert calls["tts"]["seed"] == 42
    assert calls["asr"]["device"] == "cpu"


def test_session_uses_loopback_server_without_real_speech(tmp_path: Path, monkeypatch: Any) -> None:
    received: dict[str, Any] = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: Any) -> None:  # silence
            return

        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/health":
                body = b'{"status":"ok"}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_response(404)
                self.end_headers()

        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length)
            if self.path == "/v1/audio/speech":
                received["speech"] = json.loads(body.decode("utf-8"))
                data = b"RIFF" + b"\1" * 2000
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            elif self.path == "/v1/audio/transcriptions":
                received["transcription_raw"] = body
                data = json.dumps({"text": "bonjour"}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            else:
                self.send_response(404)
                self.end_headers()

    server = HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    class FakeProc:
        returncode = None

        def poll(self) -> int | None:
            return None

        def terminate(self) -> None:
            received["terminated"] = True

        def wait(self, timeout: float | None = None) -> int:
            return 0

        def kill(self) -> None:
            pass

    monkeypatch.setattr(speech_server, "_free_port", lambda: port)
    monkeypatch.setattr(speech_server.subprocess, "Popen", lambda *a, **k: FakeProc())
    monkeypatch.setattr(
        speech_server.subprocess,
        "run",
        lambda *a, **k: speech_server.subprocess.CompletedProcess(a[0], 0, "usage: speech serve", ""),
    )
    try:
        out = tmp_path / "l02.wav"
        wav_in = tmp_path / "l02_in.wav"
        wav_in.write_bytes(b"RIFF" + b"\0" * 100)
        with speech_server.SpeechSession(
            "speech", tts_model="qwen3-tts-1.7b", asr_model="qwen3-asr-0.6b", device="cpu", threads=2
        ) as session:
            assert (
                session.synthesize(text="Bonjour.", voice="ryan", language="fr", instruct="calm", seed=7, out_wav=out)
                == "server"
            )
            res = session.transcribe(wav_in)
            assert res["source"] == "server"
            assert res["text"] == "bonjour"
            assert session.served_tts == 1 and session.served_asr == 1
        assert received["terminated"] is True
        assert received["speech"]["input"] == "Bonjour."
        assert received["speech"]["voice"] == "ryan"
        assert received["speech"]["response_format"] == "wav"
        assert received["speech"]["seed"] == 7
        assert b'name="file"' in received["transcription_raw"]
        assert b'name="response_format"' in received["transcription_raw"]
    finally:
        server.shutdown()
        server.server_close()


def test_vad_internal_pauses_from_regions(monkeypatch: Any) -> None:
    monkeypatch.setattr(vad, "speech_regions", lambda *a, **k: [(0.0, 1.0), (1.5, 2.5), (4.0, 5.0)])
    pauses = vad.detect_internal_pauses(Path("x.wav"), 5.0)
    # 1.0->1.5 (0.5 s) interne, 2.5->4.0 partiellement hors bord (end < dur - 0.12 = 4.88) => 1.5 s
    assert pauses == [[1.0, 0.5], [2.5, 1.5]]


def test_vad_fallback_uses_silencedetect(monkeypatch: Any) -> None:
    monkeypatch.setattr(vad, "speech_regions", lambda *a, **k: None)
    monkeypatch.setattr(vad, "silencedetect_regions", lambda *a, **k: ([(1.0, 1.4), (3.0, 4.0)], []))
    pauses = vad.detect_internal_pauses(Path("x.wav"), 5.0)
    assert pauses == [[1.0, 0.4], [3.0, 1.0]]


def test_http_error_body_in_warning_for_tts_and_asr(tmp_path: Path, monkeypatch: Any, capsys: Any) -> None:
    import io
    import urllib.error
    from email.message import Message

    def fake_tts_cli(*args: Any, **kwargs: Any) -> None:
        Path(args[7]).write_bytes(b"RIFF" + b"\0" * 2000)

    monkeypatch.setattr(speech_server, "tts_cli", fake_tts_cli)
    monkeypatch.setattr(
        speech_server,
        "asr_cli",
        lambda *a, **k: {"text": "", "returncode": 1, "error": "cli", "source": "cli"},
    )
    session = speech_server.SpeechSession(
        "speech", tts_model="qwen3-tts-1.7b", asr_model="qwen3-asr-0.6b", enabled=True
    )
    monkeypatch.setattr(session, "_ensure_available", lambda: True)

    def raise_tts(*args: Any, **kwargs: Any) -> bytes:
        raise urllib.error.HTTPError(
            "http://127.0.0.1/v1/audio/speech",
            400,
            "Bad Request",
            Message(),
            io.BytesIO(b'{"error":"modele TTS inconnu"}'),
        )

    monkeypatch.setattr(session, "_post_json", raise_tts)
    out = tmp_path / "l01.wav"
    assert session.synthesize(text="Bonjour.", voice="ryan", language="fr", instruct="", seed=1, out_wav=out) == "cli"
    err = capsys.readouterr().err
    assert "HTTP 400" in err and "modele TTS inconnu" in err

    def raise_asr(*args: Any, **kwargs: Any) -> bytes:
        raise urllib.error.HTTPError(
            "http://127.0.0.1/v1/audio/transcriptions",
            500,
            "Server Error",
            Message(),
            io.BytesIO(b"modele ASR absent"),
        )

    monkeypatch.setattr(session, "_post_multipart", raise_asr)
    res = session.transcribe(out)
    assert res["source"] == "cli"
    err2 = capsys.readouterr().err
    assert "HTTP 500" in err2 and "modele ASR absent" in err2


def test_tts_mode_label_reports_fallback_reason(tmp_path: Path, monkeypatch: Any) -> None:
    def fake_tts_cli(speech, model, voice, language, instruct, seed, text, out_tmp, **kw):
        Path(out_tmp).write_bytes(b"RIFF" + b"\0" * 2000)

    monkeypatch.setattr(speech_server, "tts_cli", fake_tts_cli)
    session = speech_server.SpeechSession("speech", tts_model="qwen3-tts-1.7b", enabled=False)
    out = tmp_path / "l01.wav"
    assert session.synthesize(text="Bonjour.", voice="ryan", language="fr", instruct="", seed=1, out_wav=out) == "cli"
    label = session.tts_mode_label("cli")
    assert label.startswith("cli (")
    assert "serve desactive" in label or "SPEECH_SERVE=0" in label
    assert session.tts_mode_label("server") == "serve"
