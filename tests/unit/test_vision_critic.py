"""Juge vision opt-in (P2) : skipped sans cle, JSON strict, erreurs capturees, issue high."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from grain_de_sable.qc import vision_critic

ENV = {
    "VISION_CRITIC_API_KEY": "sk-test",
    "VISION_CRITIC_BASE_URL": "https://vision.example/v1/",
    "VISION_CRITIC_MODEL": "vision-test",
}


def _make_run(tmp_path: Path) -> Path:
    run = tmp_path / "run"
    film = run / "deliverable" / "film"
    (film / "out" / "revue_video").mkdir(parents=True)
    (film / "out" / "revue_video" / "sheet_01.jpg").write_bytes(b"jpg-one")
    (run / "deliverable" / "thumbnail.jpg").write_bytes(b"thumb")
    (film / "voice").mkdir(parents=True)
    lines = [{"id": "l01", "text": "Bonjour"}, {"id": "l02", "text": "Salut"}]
    (film / "voice" / "lines.json").write_text(json.dumps(lines, ensure_ascii=False), encoding="utf-8")
    narration = {"lines": [{"id": "l01", "start": 0.1, "end": 1.2}, {"id": "l02", "start": 1.4, "end": 2.6}]}
    (film / "voice" / "narration.json").write_text(json.dumps(narration), encoding="utf-8")
    return run


def _response(content: str) -> dict[str, Any]:
    return {"choices": [{"message": {"content": content}}]}


def test_skipped_without_api_key_no_network(tmp_path: Path) -> None:
    run = _make_run(tmp_path)
    calls: list[str] = []

    def boom(*args: Any, **kwargs: Any) -> dict[str, Any]:
        calls.append("called")
        raise AssertionError("aucun appel reseau sans cle API")

    res = vision_critic.check_run(run, env={}, http_post=boom)
    assert res["status"] == "skipped"
    assert res["reason"] == "no_api_key"
    assert res["pass"] is None
    assert res["issues"] == []
    assert calls == []


def test_valid_json_with_high_issue(tmp_path: Path) -> None:
    run = _make_run(tmp_path)
    content = json.dumps(
        {
            "pass": False,
            "issues": [
                {"t": 12.5, "shot": "S02", "severity": "high", "reason": "bras detache du corps"},
                {"t": 20.0, "shot": "S03", "severity": "low", "reason": "cadrage proche du precedent"},
            ],
        },
        ensure_ascii=False,
    )
    seen: dict[str, Any] = {}

    def fake_post(url: str, headers: dict[str, str], payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        seen.update({"url": url, "headers": headers, "payload": payload, "timeout": timeout})
        return _response(content)

    res = vision_critic.check_run(run, env=ENV, http_post=fake_post)
    assert res["status"] == "ok"
    assert res["pass"] is False
    assert len(res["issues"]) == 2
    assert len(res["high_issues"]) == 1
    assert res["high_issues"][0]["severity"] == "high"
    assert res["high_issues"][0]["shot"] == "S02"
    assert res["high_count"] == 1
    assert any("bras detache du corps" in w for w in res["warnings"])
    assert seen["url"] == "https://vision.example/v1/chat/completions"
    assert seen["headers"]["Authorization"] == "Bearer sk-test"
    assert seen["payload"]["model"] == "vision-test"
    messages = seen["payload"]["messages"]
    assert messages[0]["role"] == "system"
    assert "safe zones" in messages[0]["content"]
    parts = messages[1]["content"]
    images = [p for p in parts if p["type"] == "image_url"]
    assert len(images) == 2  # 1 planche contact + miniature
    assert images[0]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    txt = "\n".join(str(p.get("text", "")) for p in parts if p["type"] == "text")
    assert '"start": 0.1' in txt and '"end": 2.6' in txt


def test_invalid_json_is_handled_cleanly(tmp_path: Path) -> None:
    run = _make_run(tmp_path)
    res = vision_critic.check_run(run, env=ENV, http_post=lambda *a, **k: _response("pas du json"))
    assert res["status"] == "invalid_json"
    assert res["pass"] is None
    assert res["issues"] == []
    assert res["high_issues"] == []
    assert "raw" in res

    bad_severity = json.dumps(
        {"pass": True, "issues": [{"t": 1.0, "shot": "S01", "severity": "critical", "reason": "x"}]}
    )
    res2 = vision_critic.check_run(run, env=ENV, http_post=lambda *a, **k: _response(bad_severity))
    assert res2["status"] == "invalid_json"

    fenced = "```json\n" + json.dumps({"pass": True, "issues": []}) + "\n```"
    ok = vision_critic.check_run(run, env=ENV, http_post=lambda *a, **k: _response(fenced))
    assert ok["status"] == "ok" and ok["pass"] is True and ok["issues"] == []


def test_http_error_is_captured_without_exception(tmp_path: Path) -> None:
    run = _make_run(tmp_path)

    def fail(*args: Any, **kwargs: Any) -> dict[str, Any]:
        raise RuntimeError("timeout du juge")

    res = vision_critic.check_run(run, env=ENV, http_post=fail)
    assert res["status"] == "error"
    assert "timeout du juge" in res["reason"]
    assert res["issues"] == []


def test_skipped_when_no_images(tmp_path: Path) -> None:
    run = tmp_path / "empty-run"
    run.mkdir()
    res = vision_critic.check_run(run, env=ENV, http_post=lambda *a, **k: _response("{}"))
    assert res["status"] == "skipped"
    assert res["reason"] == "no_images"


def test_cli_skipped_returns_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run = _make_run(tmp_path)
    monkeypatch.delenv("VISION_CRITIC_API_KEY", raising=False)
    rc = vision_critic.main(["--run-dir", str(run)])
    assert rc == 0
    captured = capsys.readouterr()
    assert "VISION: SKIPPED (no_api_key)" in captured.out
