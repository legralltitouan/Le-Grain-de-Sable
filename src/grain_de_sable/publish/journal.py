"""Journal d'upload YouTube idempotent : work/<run_id>/publish_journal.json.

Cycle : PENDING -> VIDEO_UPLOADED(video_id) -> THUMBNAIL_SET -> REGISTERED.
En cas de crash (processus tue, erreur apres l'upload, echec miniature), le journal
conserve l'etat atteint : la relance ne refait jamais `videos.insert`.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

from ..common.fs import atomic_write_text

STATES = ("PENDING", "VIDEO_UPLOADED", "THUMBNAIL_SET", "REGISTERED")
JOURNAL_NAME = "publish_journal.json"


def now_utc() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def journal_path(run_dir: Path | str) -> Path:
    return Path(run_dir) / JOURNAL_NAME


class PublishJournal:
    def __init__(self, run_dir: Path | str, data: dict[str, Any] | None = None) -> None:
        self.run_dir = Path(run_dir)
        self.path = journal_path(self.run_dir)
        if data is None:
            stamp = now_utc()
            data = {
                "version": 1,
                "run_id": self.run_dir.name,
                "state": "PENDING",
                "video_id": None,
                "thumbnail_set": False,
                "thumbnail_mode": "",
                "registered": False,
                "created_at": stamp,
                "updated_at": stamp,
                "history": [],
            }
        self.data = data

    @classmethod
    def load(cls, run_dir: Path | str) -> PublishJournal:
        p = journal_path(run_dir)
        if p.is_file():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                data = None
            if isinstance(data, dict) and data.get("state") in STATES:
                return cls(run_dir, data)
        return cls(run_dir)

    @property
    def state(self) -> str:
        return str(self.data.get("state") or "PENDING")

    @property
    def video_id(self) -> str | None:
        val = self.data.get("video_id")
        return str(val) if val else None

    @property
    def thumbnail_set(self) -> bool:
        return bool(self.data.get("thumbnail_set"))

    @property
    def registered(self) -> bool:
        return bool(self.data.get("registered"))

    def save(self, event: str = "", details: dict[str, Any] | None = None) -> None:
        stamp = now_utc()
        self.data["updated_at"] = stamp
        if event:
            hist = self.data.get("history")
            if not isinstance(hist, list):
                hist = []
            entry: dict[str, Any] = {"at": stamp, "event": event}
            if details:
                entry["details"] = details
            hist.append(entry)
            self.data["history"] = hist
        atomic_write_text(self.path, json.dumps(self.data, ensure_ascii=False, indent=2) + "\n")

    def begin(self) -> None:
        if self.path.is_file() and self.state != "PENDING":
            return
        self.data["state"] = "PENDING"
        self.save("PENDING")

    def mark_video_uploaded(self, video_id: str, **details: Any) -> None:
        self.data["state"] = "VIDEO_UPLOADED"
        self.data["video_id"] = video_id
        self.data["thumbnail_set"] = False
        self.save("VIDEO_UPLOADED", {"video_id": video_id, **details})

    def mark_thumbnail_set(self, mode: str = "9:16") -> None:
        self.data["state"] = "THUMBNAIL_SET"
        self.data["thumbnail_set"] = True
        self.data["thumbnail_mode"] = mode
        self.save("THUMBNAIL_SET", {"mode": mode})

    def mark_registered(self, **details: Any) -> None:
        self.data["state"] = "REGISTERED"
        self.data["registered"] = True
        self.save("REGISTERED", details or None)
