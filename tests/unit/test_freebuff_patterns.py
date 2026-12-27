from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

import pytest

from grain_de_sable.agents import base, freebuff_creds, freebuff_tmux, runner
from grain_de_sable.agents.kilo_provider import KiloProvider
from grain_de_sable.agents.opencode_provider import OpencodeProvider

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "tmux_captures"


def fx(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


class FakeTUI:
    def __init__(self, panes: list[str]) -> None:
        self.panes = panes
        self.i = 0
        self.sent: list[tuple[str, Any]] = []
        self.session = "fb-test"
        self._alive = True

    def alive(self) -> bool:
        return self._alive

    def capture(self) -> str:
        pane = self.panes[min(self.i, len(self.panes) - 1)]
        self.i += 1
        return pane

    def keys(self, *keys: str) -> None:
        self.sent.append(("keys", keys))

    def send_line(self, text: str) -> None:
        self.sent.append(("line", text))

    def paste(self, text: str, buf: str = "fb") -> None:
        self.sent.append(("paste", text))

    def type_literal(self, text: str, **kwargs: Any) -> None:
        self.sent.append(("type", text))


def test_patterns_json_is_externalized() -> None:
    pat = freebuff_tmux.load_patterns()
    for key in (
        "quota_re",
        "model_prefer",
        "admission_labels",
        "ad_banners",
        "boot_ready",
        "boot_login",
        "busy_re",
        "idle_welcome_re",
    ):
        assert key in pat
    assert "admission_labels" in pat and len(pat["admission_labels"]) >= 4


def test_quota_detection_strict_000_only() -> None:
    assert freebuff_tmux.quota_exhausted(fx("quota_exhausted.txt"))
    assert freebuff_tmux.quota_exhausted("00:00 / 5:00 hours remaining")
    # 0:09 = 9 minutes restantes : PAS un quota epuise (B15/B16)
    assert not freebuff_tmux.quota_exhausted(fx("quota_remaining_009.txt"))
    assert not freebuff_tmux.quota_exhausted(fx("boot_ready.txt"))


def test_wait_boot_normal_login_and_quota(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(freebuff_tmux.time, "sleep", lambda _s: None)
    log = freebuff_tmux.Log(tmp_path / "t.log", verbose=False)
    try:
        tui = FakeTUI([fx("boot_ready.txt")])
        pane = freebuff_tmux.wait_boot(cast(freebuff_tmux.TUI, tui), log, timeout=5)
        assert "DeepSeek V4.1 Flash" in pane

        tui_login = FakeTUI([fx("boot_login.txt")])
        with pytest.raises(RuntimeError, match="pas connecte"):
            freebuff_tmux.wait_boot(cast(freebuff_tmux.TUI, tui_login), log, timeout=5)

        tui_quota = FakeTUI([fx("quota_exhausted.txt")])
        with pytest.raises(base.QuotaExhaustedError) as excinfo:
            freebuff_tmux.wait_boot(cast(freebuff_tmux.TUI, tui_quota), log, timeout=5)
        assert excinfo.value.exit_code == 42
    finally:
        log.close()


def test_admission_box_parsed_from_fixture() -> None:
    box = freebuff_tmux.admission_box(fx("admission_box.txt"))
    assert box["label"] == "Enter: retry"
    assert "Session limit reached" in box["text"]
    assert freebuff_tmux.pane_admission(fx("admission_box.txt")) == "Enter: retry"


def test_ad_banner_filtered_from_activity() -> None:
    pane = fx("ad_banner.txt")
    banner_lines = [line for line in pane.splitlines() if freebuff_tmux.is_ad_banner(line)]
    assert banner_lines
    act = freebuff_tmux.pane_activity(pane)
    assert "Upgrade to Freebuff" not in act
    assert act


def test_resume_continue_footer_and_model_match() -> None:
    pane = fx("resume_continue.txt")
    foot = freebuff_tmux.chat_footer(pane)
    assert foot["model"] == "DeepSeek V4.1 Flash"
    assert foot["effort"] == "Max"
    assert freebuff_tmux.model_match(foot["head"], freebuff_tmux.DEFAULT_MODEL_PREFER)
    eff = "DeepSeek V4.1 Flash Efficient • Max · ~/repo · /model to change · Chat: 2 messages"
    assert not freebuff_tmux.model_match(freebuff_tmux.chat_footer(eff)["head"], freebuff_tmux.DEFAULT_MODEL_PREFER)


def test_done_pane_is_idle_turn_ended() -> None:
    pane = fx("done.txt")
    assert not freebuff_tmux.pane_is_busy(pane)
    assert freebuff_tmux.pane_turn_ended(pane)


def test_log_redacts_secrets_in_snapshots_and_messages(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FREEBUFF_AUTH_TOKEN", "raw-token-ultra-secret-98765")
    log_path = tmp_path / "freebuff-transcript.log"
    log = freebuff_tmux.Log(log_path, verbose=False)
    log.snapshot("capture brute", fx("secrets_capture.txt"))
    log("token = raw-token-ultra-secret-98765")
    log.close()
    text = log_path.read_text(encoding="utf-8")
    assert "agent.factice@example.com" not in text
    assert "ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ1234567890" not in text
    assert "sk-1234567890abcdefghijklmnop" not in text
    assert "rawtoken-super-secret-12345" not in text
    assert "raw-token-ultra-secret-98765" not in text
    assert "***" in text


def test_prompts_point_to_gds_qc(tmp_path: Path) -> None:
    repo = tmp_path
    run = repo / "work" / "r1"
    run.mkdir(parents=True)
    task = run / "TASK.md"
    task.write_text("BRIEF-SECRET-CONTENT " * 50, encoding="utf-8")
    kickoff = freebuff_tmux.build_kickoff(run, task, repo)
    nudge = freebuff_tmux.build_nudge(run, task, repo)
    resume = freebuff_tmux.build_resume(run, task, repo, 2)
    assert "gds qc --run-dir work/r1" in kickoff
    assert "gds qc --run-dir work/r1" in nudge
    assert "gds qc --run-dir work/r1" in resume
    assert "scripts/validate_deliverable.py" not in nudge
    assert "scripts/validate_deliverable.py" not in resume
    assert "scripts/review_sheets.py" not in resume
    assert "BRIEF-SECRET-CONTENT" not in kickoff and len(kickoff) < 900


class SubmitTUI:
    """Faux terminal : accepte la frappe (type_literal) et/ou le collage (paste) selon les modes donnes."""

    def __init__(self, accepted: set[str]) -> None:
        self.accepted = accepted
        self.pane = "Freebuff\nEnter a coding task\n"
        self.sent: list[tuple[str, Any]] = []

    def capture(self) -> str:
        return self.pane

    def keys(self, *keys: str) -> None:
        self.sent.append(("keys", keys))
        if keys == ("Enter",) and "Add to the current task" not in self.pane:
            self.pane = "Freebuff\n■ Esc to interrupt\nDeepSeek V4.1 Flash • Max · Chat: 2 messages\n"

    def _fill(self, mode: str, text: str) -> None:
        if mode in self.accepted:
            # La saisie affiche le texte (plus de placeholder) : le marqueur de fin est visible.
            self.pane = "Freebuff\n" + text + "\n"

    def type_literal(self, text: str, **kwargs: Any) -> None:
        self.sent.append(("type", text))
        self._fill("type", text)

    def paste(self, text: str, buf: str = "fb") -> None:
        self.sent.append(("paste", text))
        self._fill("paste", text)


def test_submit_prompt_tries_direct_typing_first_then_paste(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(freebuff_tmux.time, "sleep", lambda _s: None)
    # Sauter l'attente de 8 s / 20 s : un seul capture par verification.
    monkeypatch.setattr(
        freebuff_tmux, "_wait_for", lambda tui, predicate, timeout, interval=0.5: bool(predicate(tui.capture()))
    )
    prompt = "Lis work/r1/TASK.md et poursuis la mission jusqu'au bout (DONE)."

    # Essai 1 : la frappe directe est acceptee, aucun collage n'est tente.
    tui_type = SubmitTUI(accepted={"type"})
    log = freebuff_tmux.Log(tmp_path / "type.log", verbose=False)
    try:
        freebuff_tmux.submit_prompt(cast(freebuff_tmux.TUI, tui_type), log, prompt)
    finally:
        log.close()
    assert [kind for kind, _ in tui_type.sent] == ["keys", "type", "keys"]
    assert tui_type.sent[0] == ("keys", ("C-u",))
    assert tui_type.sent[1] == ("type", prompt)
    assert tui_type.sent[2] == ("keys", ("Enter",))
    assert "soumission essai 1 (frappe)" in (tmp_path / "type.log").read_text(encoding="utf-8")

    # Runner reel : la frappe est ignoree -> essai 2 en collage, qui reussit.
    tui_paste = SubmitTUI(accepted={"paste"})
    log2 = freebuff_tmux.Log(tmp_path / "paste.log", verbose=False)
    try:
        freebuff_tmux.submit_prompt(cast(freebuff_tmux.TUI, tui_paste), log2, prompt)
    finally:
        log2.close()
    seq = [(kind, value if kind != "type" and kind != "paste" else value) for kind, value in tui_paste.sent]
    assert seq[:4] == [
        ("keys", ("C-u",)),
        ("type", prompt),
        ("keys", ("C-u",)),
        ("paste", prompt),
    ]
    assert seq[4] == ("keys", ("Enter",))
    text_log = (tmp_path / "paste.log").read_text(encoding="utf-8")
    assert "soumission essai 1 (frappe) : le texte n'apparait pas dans la saisie" in text_log
    assert "soumission essai 2 (collage) : texte visible dans la saisie" in text_log


RESUME_NEW_CHAT_PANE = (
    "Resumed conversation (--continue)\n"
    "DeepSeek V4.1 Flash • High · ~/repo · /model to change · Chat: New chat (10/17 • High)\n"
)
RESUME_RESTORED_PANE = (
    "Resumed conversation (--continue)\n"
    "DeepSeek V4.1 Flash Fast • Max · ~/repo · /model to change · Chat: Exécution Et Validation Du Task (Flash Fast • Max)\n"
)
RESUME_REASONING_PANE = (
    "╭────────────────────────╮\n│ • Reasoning            │\n│ › Max                  │\n╰────────────────────────╯\n"
)


def test_resume_waits_for_restored_footer_before_reading_model(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(freebuff_tmux.time, "sleep", lambda _s: None)
    tui = FakeTUI([RESUME_NEW_CHAT_PANE, RESUME_NEW_CHAT_PANE, RESUME_RESTORED_PANE])
    log = freebuff_tmux.Log(tmp_path / "resume.log", verbose=False)
    try:
        pane = freebuff_tmux.wait_resume_ready(cast(freebuff_tmux.TUI, tui), log, timeout=5.0, settle=1.0)
        assert tui.i >= 3  # a attendu le pied de page restaure (plus de 'Chat: New chat')
        assert "Chat: New chat" not in freebuff_tmux.footer_line(pane)
        assert "Exécution Et Validation Du Task" in freebuff_tmux.footer_line(pane)
        assert "Flash Fast • Max" in freebuff_tmux.footer_line(pane)

        # Apres l'attente, force_effort lit le modele deja restaure (Fast + Max) : aucun faux arret.
        tui_restored = FakeTUI([RESUME_RESTORED_PANE])
        freebuff_tmux.force_effort(
            cast(freebuff_tmux.TUI, tui_restored),
            log,
            require=False,
            prefer_model=freebuff_tmux.DEFAULT_MODEL_PREFER,
            target="Max",
            require_model=True,
        )
        assert [kind for kind, _ in tui_restored.sent] == []  # ni /model ni /reasoning deja au niveau Max
    finally:
        log.close()
    text = (tmp_path / "resume.log").read_text(encoding="utf-8")
    assert "modele actif (avant reglage) : DeepSeek V4.1 Flash Fast • Max" in text
    assert "le choix du raisonnement a change le modele" not in text


def test_resume_wait_settles_when_still_new_chat_after_timeout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Session sans titre : apres le court timeout, attend la stabilisation puis poursuit."""
    clock = {"t": 100.0}

    def fake_sleep(sec: float) -> None:
        clock["t"] += max(0.1, sec)

    monkeypatch.setattr(freebuff_tmux.time, "sleep", fake_sleep)
    monkeypatch.setattr(freebuff_tmux.time, "time", lambda: clock["t"])
    tui = FakeTUI([RESUME_NEW_CHAT_PANE])
    log = freebuff_tmux.Log(tmp_path / "settle.log", verbose=False)
    try:
        pane = freebuff_tmux.wait_resume_ready(cast(freebuff_tmux.TUI, tui), log, timeout=2.0, settle=1.0, interval=0.5)
    finally:
        log.close()
    assert "Chat: New chat (10/17 • High)" in freebuff_tmux.footer_line(pane)
    text = (tmp_path / "settle.log").read_text(encoding="utf-8")
    assert "encore sur 'New chat' apres 2s, stabilisation (1s)" in text
    assert "pied de page stabilise" in text
    assert clock["t"] >= 103.0


class ReasoningTUI:
    """Simule la transition du run reel : New chat (Flash High) -> /reasoning Max -> Flash Fast Max."""

    def __init__(self, start_pane: str = RESUME_NEW_CHAT_PANE) -> None:
        self.start_pane = start_pane
        self.phase = "new_chat"
        self.sent: list[tuple[str, Any]] = []

    def capture(self) -> str:
        if self.phase == "picker":
            return RESUME_REASONING_PANE
        if self.phase == "restored":
            return RESUME_RESTORED_PANE
        return self.start_pane

    def keys(self, *keys: str) -> None:
        self.sent.append(("keys", keys))
        if keys == ("Enter",) and self.phase == "picker":
            self.phase = "restored"

    def send_line(self, text: str) -> None:
        self.sent.append(("line", text))
        if text == "/reasoning":
            self.phase = "picker"

    def paste(self, text: str, buf: str = "fb") -> None:
        self.sent.append(("paste", text))

    def type_literal(self, text: str, **kwargs: Any) -> None:
        self.sent.append(("type", text))


def test_reasoning_switch_during_resume_does_not_false_stop_flash_to_flash_fast(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(freebuff_tmux.time, "sleep", lambda _s: None)
    tui = ReasoningTUI()
    log = freebuff_tmux.Log(tmp_path / "reasoning.log", verbose=False)
    try:
        # Meme si le pied de page est encore transitoirement 'New chat' (timeout court), le
        # changement Flash -> Flash Fast au reglage du raisonnement ne doit pas declencher d'arret.
        freebuff_tmux.force_effort(
            cast(freebuff_tmux.TUI, tui),
            log,
            require=False,
            prefer_model=freebuff_tmux.DEFAULT_MODEL_PREFER,
            target="Max",
            require_model=True,
        )
    finally:
        log.close()
    text = (tmp_path / "reasoning.log").read_text(encoding="utf-8")
    assert (
        "modele actif (avant reglage) : DeepSeek V4.1 Flash • High · ~/repo · /model to change · Chat: New chat (10/17 • High)"
        in text
    )
    assert "raisonnement force : Max" in text
    assert "le choix du raisonnement a change le modele" not in text
    assert ("line", "/reasoning") in tui.sent
    assert ("keys", ("Enter",)) in tui.sent
    # La comparaison reste tolerante uniquement au suffixe 'Fast' (meme modele).
    assert freebuff_tmux.same_model("DeepSeek V4.1 Flash", "DeepSeek V4.1 Flash Fast")
    assert not freebuff_tmux.same_model("DeepSeek V4.1 Flash", "Beam 1.0")
    assert not freebuff_tmux.same_model("DeepSeek V4.1 Flash", "DeepSeek V4.1 Flash Efficient")
    # Tolerance 'Fast' et suffixe de date '10/17' reserves a la famille DeepSeek V4.1 Flash hors Efficient.
    assert not freebuff_tmux.same_model("Beam 1.0", "Beam 1.0 Fast")
    assert not freebuff_tmux.same_model("Beam 1.0 10/17", "Beam 1.0")
    assert not freebuff_tmux.same_model("DeepSeek V4.1 Flash Efficient", "DeepSeek V4.1 Flash Efficient Fast")
    assert not freebuff_tmux.same_model("DeepSeek V4.1 Flash Efficient 10/17", "DeepSeek V4.1 Flash")
    assert freebuff_tmux.same_model("DeepSeek V4.1 Flash 10/17", "DeepSeek V4.1 Flash Fast")
    assert freebuff_tmux.canonical_model("DeepSeek V4.1 Flash 10/17").casefold() == "deepseek v4.1 flash"
    assert freebuff_tmux.canonical_model("DeepSeek V4.1 Flash Fast").casefold() == "deepseek v4.1 flash"
    assert freebuff_tmux.same_model("DeepSeek V4.1 Flash Fast", "deepseek v4.1 flash fast")


def test_new_chat_10_17_to_flash_fast_is_allowed_and_logged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(freebuff_tmux.time, "sleep", lambda _s: None)
    date_pane = (
        "Resumed conversation (--continue)\n"
        "DeepSeek V4.1 Flash 10/17 • High · ~/repo · /model to change · Chat: New chat (10/17 • High)\n"
    )
    tui = ReasoningTUI(start_pane=date_pane)
    log = freebuff_tmux.Log(tmp_path / "date.log", verbose=False)
    try:
        freebuff_tmux.force_effort(
            cast(freebuff_tmux.TUI, tui),
            log,
            require=False,
            prefer_model=freebuff_tmux.DEFAULT_MODEL_PREFER,
            target="Max",
            require_model=True,
        )
    finally:
        log.close()
    text = (tmp_path / "date.log").read_text(encoding="utf-8")
    assert "raisonnement force : Max" in text
    assert "le choix du raisonnement a change le modele" not in text
    assert "libelle de modele mis a jour" in text
    assert "DeepSeek V4.1 Flash 10/17 -> DeepSeek V4.1 Flash Fast" in text
    # Refus net vers Efficient ou vers un autre modele.
    assert not freebuff_tmux.same_model("DeepSeek V4.1 Flash 10/17", "DeepSeek V4.1 Flash Efficient")
    assert not freebuff_tmux.same_model("DeepSeek V4.1 Flash 10/17", "Beam 1.0")
    assert not freebuff_tmux.same_model("DeepSeek V4.1 Flash 10/17", "GPT-6 Luna")


def test_exit_codes_distincts() -> None:
    assert (base.EXIT_DONE, base.EXIT_FAILED, base.EXIT_QUOTA, base.EXIT_TIMEOUT) == (0, 1, 42, 43)
    assert base.QuotaExhaustedError("x").exit_code == 42
    assert base.AgentTimeoutError("x").exit_code == 43
    assert base.AgentFailedError("x").exit_code == 1


def test_gds_help_lists_produce() -> None:
    from grain_de_sable import __main__ as cli

    assert "produce" in cli.HELP


class FakeProc:
    def __init__(self, rc: int = 0, stdout: str = "", stderr: str = "") -> None:
        self.returncode = rc
        self.stdout = stdout
        self.stderr = stderr


def test_opencode_and_kilo_receive_short_prompt_and_detect_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path
    run = repo / "work" / "r1"
    run.mkdir(parents=True)
    task = run / "TASK.md"
    task.write_text("X" * 40000, encoding="utf-8")
    captured: dict[str, list[str]] = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = list(cmd)
        return FakeProc(0, "ok", "")

    for provider, module in (
        (OpencodeProvider(binary="opencode-fake"), "grain_de_sable.agents.opencode_provider"),
        (KiloProvider(binary="kilo-fake"), "grain_de_sable.agents.opencode_provider"),
    ):
        monkeypatch.setattr(provider, "available", lambda: True)
        captured.clear()
        monkeypatch.setattr(f"{module}.subprocess.run", fake_run)
        res = runner.run_agent(provider.name, run, repo=repo, providers={provider.name: provider})
        assert res.ok is False
        cmd = captured["cmd"]
        prompt = cmd[-1]
        assert len(prompt) < 1200
        assert "TASK.md" in prompt
        assert "XXXX" not in prompt

        # FAILED ecrit pendant l'execution : detecte comme echec explicite.
        def fake_failed(cmd, _run=run, _module=module, **kwargs):
            (_run / "FAILED").write_text("quota modele", encoding="utf-8")
            return FakeProc(0, "", "")

        monkeypatch.setattr(f"{module}.subprocess.run", fake_failed)
        res2 = runner.run_agent(provider.name, run, repo=repo, providers={provider.name: provider})
        assert not res2.ok
        assert "FAILED" in res2.message and "quota modele" in res2.message
        (run / "FAILED").unlink()
        (run / "DONE").unlink(missing_ok=True)


def test_auto_falls_back_to_opencode_short_prompt_and_stops_on_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path
    run = repo / "work" / "r1"
    run.mkdir(parents=True)
    (run / "TASK.md").write_text("Y" * 40000, encoding="utf-8")
    kilo_calls: list[str] = []

    class Unavailable:
        name = "freebuff"

        def available(self) -> bool:
            return False

        def run(self, *args, **kwargs):
            raise AssertionError("freebuff ne doit pas etre appele")

    class FakeKilo:
        name = "kilo"

        def available(self) -> bool:
            return True

        def run(self, *args, **kwargs):
            kilo_calls.append("called")
            return base.AgentResult("kilo", True)

    oc = OpencodeProvider(binary="oc-fake")
    monkeypatch.setattr(oc, "available", lambda: True)
    seen: dict[str, list[str]] = {}

    def fake_run(cmd, **kwargs):
        seen["cmd"] = list(cmd)
        (run / "DONE").write_text("ok", encoding="utf-8")
        return FakeProc(0, "", "")

    monkeypatch.setattr("grain_de_sable.agents.opencode_provider.subprocess.run", fake_run)
    providers: dict[str, Any] = {"freebuff": Unavailable(), "opencode": oc, "kilo": FakeKilo()}
    res = runner.run_agent("auto", run, repo=repo, providers=providers)
    assert res.ok and res.provider == "opencode"
    assert len(seen["cmd"][-1]) < 1200
    assert not kilo_calls

    # FAILED explicite : arret immediat, pas de fallback kilo.
    (run / "DONE").unlink()
    monkeypatch.setattr(
        "grain_de_sable.agents.opencode_provider.subprocess.run",
        lambda cmd, **kwargs: ((run / "FAILED").write_text("stop"), FakeProc(0))[1],
    )
    res2 = runner.run_agent("auto", run, repo=repo, providers=providers)
    assert not res2.ok
    assert res2.exit_code == base.EXIT_FAILED
    assert "FAILED" in res2.message
    assert not kilo_calls


def test_freebuff_creds_guard_null_efforts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FREEBUFF_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("FREEBUFF_AUTH_TOKEN", "tok-123456")
    monkeypatch.setenv("FREEBUFF_PRESET_EFFORTS", '{"deepseek/deepseek-v4.1-flash":"high"}')
    (tmp_path / "settings.json").write_text('{"freebuffReasoningEfforts": null}', encoding="utf-8")
    assert freebuff_creds.seed_main() == 0
    settings = json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))
    assert settings["freebuffReasoningEfforts"] == {"deepseek/deepseek-v4.1-flash": "high"}


def test_freebuff_creds_export_json_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FREEBUFF_CONFIG_DIR", str(tmp_path))
    cred = tmp_path / "credentials.json"
    cred.write_text("{not json", encoding="utf-8")
    with pytest.raises(SystemExit) as ei:
        freebuff_creds.export_main([])
    assert "illisible" in str(ei.value)
    cred.write_text('{"default": {}}', encoding="utf-8")
    with pytest.raises(SystemExit) as ei2:
        freebuff_creds.export_main([])
    assert "vide ou invalide" in str(ei2.value)
