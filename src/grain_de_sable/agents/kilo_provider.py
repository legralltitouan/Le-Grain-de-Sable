"""Fournisseur d'agent Kilo Code (headless) — consigne courte pointant sur TASK.md."""

from __future__ import annotations

import os

from .opencode_provider import OpencodeProvider


class KiloProvider(OpencodeProvider):
    name = "kilo"

    def __init__(self, binary: str | None = None) -> None:
        super().__init__(binary or os.environ.get("KILO_BIN", "kilo"))

    def build_command(self, prompt: str) -> list[str]:
        model = os.environ.get("KILO_MODEL", "").strip() or "kilo-auto/free"
        return [self.binary, "run", "--auto", "--model", model, prompt]
