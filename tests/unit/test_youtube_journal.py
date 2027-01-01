"""Publication YouTube idempotente (Lot 8) : mocks HTTP uniquement, aucune requete reseau."""

from __future__ import annotations

import datetime as dt
import json
import random
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PIL import Image

from grain_de_sable.common.fs import sha256_file
from grain_de_sable.orchestration import pipeline, schedule
from grain_de_sable.publish import oauth, youtube_client
from grain_de_sable.publish.journal import PublishJournal

REPO_ROOT = Path(__file__).resolve().parents[2]

META = {
    "title": "Le mystere de test",
    "description": "Une description detaillee pour le test de publication YouTube. " * 6 + "\n#Shorts #Histoire",
    "hashtags": ["#Shorts"],
    "tags": ["mystere", "histoire"],
    "language": "fr",
    "topic_key": "mystere-test",
    "topic_title": "Le mystere de test",
}
CFG: dict[str, Any] = {
    "youtube": {
        "privacy": "public",
        "made_for_kids": False,
        "license": "youtube",
        "shorts_hashtag": "#Shorts",
        "default_tags": ["Shorts"],
        "category_id": "24",
        "contains_synthetic_media": True,
    }
}


class FakeHttpError(Exception):
    def __init__(self, status: int, content: bytes = b'{"error":"test"}') -> None:
        super().__init__(f"HTTP {status}")
        self.resp = SimpleNamespace(status=status)
        self.content = content


class FakeChunkRequest:
    def __init__(self, outcomes: list[Any]) -> None:
        self.outcomes = list(outcomes)
        self.calls = 0

    def next_chunk(self):
        self.calls += 1
        outcome = self.outcomes.pop(0) if len(self.outcomes) > 1 else self.outcomes[0]
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


class FakeThumbRequest:
    def __init__(self, service: FakeService, media: Any) -> None:
        self.service = service
        self.media = media

    def execute(self):
        self.service.thumb_calls += 1
        outcome = self.service.thumb_outcomes.pop(0) if self.service.thumb_outcomes else None
        if isinstance(outcome, BaseException):
            raise outcome
        return {"ok": True}


class FakeService:
    def __init__(
        self,
        *,
        video_id: str = "vid-123",
        chunk_outcomes: list[Any] | None = None,
        thumb_outcomes: list[Any] | None = None,
        search_items: list[dict[str, Any]] | None = None,
        processing_statuses: list[str] | None = None,
        videos_list_error: BaseException | None = None,
    ) -> None:
        self.video_id = video_id
        self.chunk_outcomes = chunk_outcomes or [(None, {"id": video_id, "status": {"privacyStatus": "private"}})]
        self.thumb_outcomes = list(thumb_outcomes or [])
        self.search_items = search_items or []
        self.processing_statuses = list(processing_statuses) if processing_statuses is not None else None
        self.videos_list_error = videos_list_error
        self.insert_calls = 0
        self.insert_bodies: list[dict[str, Any]] = []
        self.thumb_calls = 0
        self.search_calls = 0
        self.videos_list_calls = 0
        self.chunk_requests: list[FakeChunkRequest] = []

    def videos(self):
        return SimpleNamespace(insert=self._insert, list=self._list)

    def _list(self, *, part: str, id: str):
        self.videos_list_calls += 1
        self.videos_list_kwargs = {"part": part, "id": id}

        def execute():
            if self.videos_list_error is not None:
                raise self.videos_list_error
            statuses = self.processing_statuses if self.processing_statuses else ["succeeded"]
            status = statuses.pop(0) if len(statuses) > 1 else statuses[0]
            return {"items": [{"id": id, "processingDetails": {"processingStatus": status}}]}

        return SimpleNamespace(execute=execute)

    def _insert(self, *, part: str, body: dict[str, Any], media_body: Any) -> FakeChunkRequest:
        self.insert_calls += 1
        self.insert_bodies.append(body)
        req = FakeChunkRequest(self.chunk_outcomes)
        self.chunk_requests.append(req)
        return req

    def thumbnails(self):
        return SimpleNamespace(set=self._set_thumb)

    def _set_thumb(self, *, videoId: str, media_body: Any) -> FakeThumbRequest:
        return FakeThumbRequest(self, media_body)

    def search(self):
        def _list(**kwargs: Any):
            self.search_calls += 1
            self.search_kwargs = kwargs
            return SimpleNamespace(execute=lambda: {"items": self.search_items})

        return SimpleNamespace(list=_list)


@pytest.fixture
def media_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    video = tmp_path / "short.mp4"
    video.write_bytes(b"fake-video-bytes")
    thumb = tmp_path / "thumbnail.jpg"
    Image.new("RGB", (108, 192), (120, 60, 30)).save(thumb)

    def fake_media(path: Path, mimetype: str, *, resumable: bool = False) -> Any:
        return SimpleNamespace(path=str(path), mimetype=mimetype, resumable=resumable)

    monkeypatch.setattr(youtube_client, "_media_file", fake_media)
    return video, thumb


def test_build_payload_synthetic_media_and_exact_tags(media_files: tuple[Path, Path], capsys) -> None:
    video, thumb = media_files
    payload = youtube_client.build_payload(META, CFG)
    assert payload["status"]["containsSyntheticMedia"] is True
    cfg_off = {"youtube": {**CFG["youtube"], "contains_synthetic_media": False}}
    assert youtube_client.build_payload(META, cfg_off)["status"]["containsSyntheticMedia"] is False
    tags = payload["snippet"]["tags"]
    assert youtube_client.tags_length(tags) == len(",".join(tags))
    preview = youtube_client.dry_run(video, thumb, META, CFG)
    assert preview["checks"]["tags_chars"] == len(",".join(preview["payload"]["snippet"]["tags"]))
    _ = capsys


def test_publish_at_shared_constant_20_minutes() -> None:
    assert youtube_client.PUBLISH_AT_MIN_LEAD_MINUTES == schedule.PUBLISH_AT_MIN_LEAD_MINUTES == 20
    now = dt.datetime.now(dt.timezone.utc)
    too_soon = (now + dt.timedelta(minutes=10)).isoformat()
    with pytest.raises(ValueError, match="20 min"):
        youtube_client.build_payload(META, CFG, "private", too_soon)
    future = (now + dt.timedelta(minutes=25)).replace(microsecond=0).isoformat()
    payload = youtube_client.build_payload(META, CFG, "private", future)
    assert payload["status"]["privacyStatus"] == "private"
    assert payload["status"]["publishAt"].endswith("Z")


def test_truncate_description_never_breaks_url_or_hashtag() -> None:
    long_desc = ("Phrase complete et lisible. " * 300) + "https://example.com/" + ("a" * 200) + " #Shorts #LongTag"
    out = youtube_client.truncate_description(long_desc, 4900)
    assert len(out) <= 4900
    tokens = set(long_desc.split())
    assert all(tok in tokens for tok in out.split())
    assert "https://example.com/" in long_desc
    desc = ("x" * 30) + " https://example.com/abc #Shorts"
    out_short = youtube_client.truncate_description(desc, 35)
    assert len(out_short) <= 35
    assert out_short.startswith("x" * 27)
    assert out_short.endswith(" #Shorts")
    short = "Texte court\n#Shorts"
    assert youtube_client.truncate_description(short, 100) == short


def test_backoff_delay_exponential_and_jitter() -> None:
    d1 = youtube_client.backoff_delay(1, random.Random(0))
    d2 = youtube_client.backoff_delay(1, random.Random(1))
    assert 2.0 <= d1 < 3.0
    assert d1 != d2  # jitter
    assert youtube_client.backoff_delay(10, random.Random(0)) <= 61.0


def test_upload_resumes_after_connection_reset(media_files: tuple[Path, Path], tmp_path: Path) -> None:
    video, thumb = media_files
    run_dir = tmp_path / "run1"
    run_dir.mkdir()
    journal = PublishJournal(run_dir)
    sleeps: list[float] = []
    success = (SimpleNamespace(progress=lambda: 0.5), {"id": "vid-1", "status": {"privacyStatus": "public"}})
    svc = FakeService(video_id="vid-1", chunk_outcomes=[ConnectionResetError("reset"), success])
    res = youtube_client.upload_video(
        video, thumb, META, CFG, journal=journal, service=svc, sleep=sleeps.append, thumbnail_delay_s=0
    )
    assert res["video_id"] == "vid-1"
    assert res["resumed_upload"] is False
    assert svc.insert_calls == 1
    assert len(svc.chunk_requests) == 1
    assert svc.chunk_requests[0].calls == 2  # echec reseau puis reprise du meme upload
    assert len(sleeps) == 1 and 2.0 <= sleeps[0] < 3.0
    assert journal.state == "THUMBNAIL_SET"
    assert journal.video_id == "vid-1"
    saved = json.loads((run_dir / "publish_journal.json").read_text(encoding="utf-8"))
    assert [h["event"] for h in saved["history"]] == ["PENDING", "VIDEO_UPLOADED", "THUMBNAIL_SET"]


def test_thumbnail_set_retries_network_error(media_files: tuple[Path, Path]) -> None:
    video, thumb = media_files
    sleeps: list[float] = []
    svc = FakeService(thumb_outcomes=[BrokenPipeError("pipe"), None])
    res = youtube_client.upload_video(video, thumb, META, CFG, service=svc, sleep=sleeps.append, thumbnail_delay_s=0)
    assert res["thumbnail_set"] is True
    assert res["thumbnail_verified"] is True
    assert svc.thumb_calls == 2
    assert len(sleeps) == 1


def test_thumbnail_400_fallback_uses_tempdir_and_cleans_it(
    media_files: tuple[Path, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    video, thumb = media_files
    run_dir = tmp_path / "run2"
    run_dir.mkdir()
    recorded: dict[str, Path] = {}
    orig = youtube_client._make_16x9_fallback

    def spy(thumbnail_path: Path, workdir: Path) -> Path:
        out = orig(thumbnail_path, workdir)
        recorded["path"] = out
        return out

    monkeypatch.setattr(youtube_client, "_make_16x9_fallback", spy)
    svc = FakeService(thumb_outcomes=[FakeHttpError(400), None])
    res = youtube_client.upload_video(
        video,
        thumb,
        META,
        CFG,
        journal=PublishJournal(run_dir),
        service=svc,
        sleep=lambda _s: None,
        thumbnail_delay_s=0,
    )
    assert res["thumbnail_set"] is True
    assert res["thumbnail_mode"] == "16:9 (fallback)"
    assert recorded["path"].exists() is False  # TemporaryDirectory supprime tout
    assert any("16:9" in w for w in res["warnings"])
    assert svc.thumb_calls == 2


def test_fallback_image_is_1280x720(media_files: tuple[Path, Path], tmp_path: Path) -> None:
    _video, thumb = media_files
    out = youtube_client._make_16x9_fallback(thumb, tmp_path / "fallback")
    with Image.open(out) as img:
        assert img.size == (1280, 720)
    assert out.parent == tmp_path / "fallback"


def test_precheck_duplicate_uses_readonly_search_and_blocks_upload(media_files: tuple[Path, Path]) -> None:
    video, thumb = media_files
    cfg = {"youtube": {**CFG["youtube"], "precheck_duplicates": True}}
    svc = FakeService(
        search_items=[
            {
                "id": {"videoId": "old-999"},
                "snippet": {"title": META["title"], "publishedAt": "2026-12-25T10:00:00Z"},
            }
        ]
    )
    with pytest.raises(youtube_client.DuplicateUploadError):
        youtube_client.upload_video(video, thumb, META, cfg, service=svc, sleep=lambda _s: None, thumbnail_delay_s=0)
    assert svc.search_calls == 1
    assert svc.insert_calls == 0
    assert youtube_client.scopes_for(cfg) == youtube_client.SCOPES_READONLY
    assert youtube_client.scopes_for(CFG) == youtube_client.SCOPES

    svc2 = FakeService()
    youtube_client.upload_video(video, thumb, META, CFG, service=svc2, sleep=lambda _s: None, thumbnail_delay_s=0)
    assert svc2.search_calls == 0
    assert svc2.insert_calls == 1


def test_journal_load_corrupted_starts_pending(tmp_path: Path) -> None:
    (tmp_path / "publish_journal.json").write_text("{bad json", encoding="utf-8")
    j = PublishJournal.load(tmp_path)
    assert j.state == "PENDING"
    assert j.video_id is None
    assert j.registered is False


def test_oauth_optional_scopes() -> None:
    assert oauth.SCOPES == [oauth.UPLOAD_SCOPE]
    assert oauth.READONLY_SCOPE in oauth.SCOPES_READONLY
    assert oauth.ANALYTICS_SCOPE in oauth.SCOPES_READONLY
    assert oauth.UPLOAD_SCOPE in oauth.SCOPES_READONLY


def test_crash_after_video_uploaded_resume_never_reinserts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path
    (root / "state").mkdir()
    (root / "state" / "rotation.json").write_text(json.dumps({"cursor": 0, "history": []}), encoding="utf-8")
    (root / "state" / "published.json").write_text(json.dumps({"version": 2, "videos": []}) + "\n", encoding="utf-8")
    run_dir = root / "work" / "run-test"
    deliver = run_dir / "deliverable"
    deliver.mkdir(parents=True)
    (run_dir / "run.json").write_text(
        json.dumps({"run_id": "run-test", "style": "style-a", "mode": "ci"}), encoding="utf-8"
    )
    video = deliver / "short.mp4"
    video.write_bytes(b"fake-video")
    thumb = deliver / "thumbnail.jpg"
    Image.new("RGB", (108, 192), (90, 120, 60)).save(thumb)
    meta = {
        "title": META["title"],
        "description": META["description"],
        "hashtags": META["hashtags"],
        "tags": META["tags"],
        "language": "fr",
        "topic_key": "mystere-test",
        "topic_title": META["topic_title"],
        "sources": ["https://a.example/x", "https://b.example/y"],
    }
    (deliver / "meta.json").write_text(json.dumps(meta), encoding="utf-8")

    monkeypatch.setattr(pipeline, "ROOT", root)
    monkeypatch.setattr(
        pipeline,
        "load_config",
        lambda root=None: {"style_rotation": ["style-a", "style-b"], "youtube": {"privacy": "public"}},
    )
    monkeypatch.setattr(
        pipeline,
        "validate",
        lambda run_dir, root=None, **kw: {
            "ok": True,
            "errors": [],
            "info": {"sha256": "deadbeef", "duration_s": 55.0},
        },
    )
    monkeypatch.setattr(
        youtube_client,
        "_media_file",
        lambda path, mimetype, **kw: SimpleNamespace(path=str(path), mimetype=mimetype),
    )

    # 1er passage : l'upload video reussit, le journal passe VIDEO_UPLOADED, puis crash brutal
    # pendant thumbnails.set (KeyboardInterrupt simule un processus tue).
    svc = FakeService(video_id="vid-abc", thumb_outcomes=[KeyboardInterrupt()])
    monkeypatch.setattr(youtube_client, "get_service", lambda scopes=None: svc)
    args = SimpleNamespace(
        run_dir=str(run_dir),
        privacy="",
        publish_at="",
        dry_run=False,
        require_thumbnail=False,
        advance_rotation=False,
        thumbnail_delay_s=0,
    )
    with pytest.raises(KeyboardInterrupt):
        pipeline.cmd_publish(args)

    journal = PublishJournal.load(run_dir)
    assert journal.state == "VIDEO_UPLOADED"
    assert journal.video_id == "vid-abc"
    assert svc.insert_calls == 1
    published = json.loads((root / "state" / "published.json").read_text(encoding="utf-8"))
    assert published["videos"] == []

    # 2e passage : reprise sans videos.insert, thumbnails.set termine, registre ecrit une fois.
    assert pipeline.cmd_publish(args) == 0
    assert svc.insert_calls == 1  # 0 second appel videos.insert
    assert svc.thumb_calls == 2  # 1 crash + 1 reussite
    journal2 = PublishJournal.load(run_dir)
    assert journal2.state == "REGISTERED"
    assert journal2.thumbnail_set is True
    published2 = json.loads((root / "state" / "published.json").read_text(encoding="utf-8"))
    rows = [v for v in published2["videos"] if v.get("run_id") == "run-test"]
    assert len(rows) == 1
    assert rows[0]["youtube_video_id"] == "vid-abc"
    assert rows[0]["sha256"] == "deadbeef"

    # 3e passage : journal REGISTERED -> aucun appel YouTube, registre toujours une seule ligne.
    assert pipeline.cmd_publish(args) == 0
    assert svc.insert_calls == 1
    assert svc.thumb_calls == 2
    published3 = json.loads((root / "state" / "published.json").read_text(encoding="utf-8"))
    assert len([v for v in published3["videos"] if v.get("run_id") == "run-test"]) == 1
    assert sha256_file(thumb) == rows[0]["thumbnail_sha256"]


def test_empty_video_id_from_insert_raises(media_files: tuple[Path, Path]) -> None:
    video, thumb = media_files
    svc = FakeService(chunk_outcomes=[(None, {"id": "   ", "status": {"privacyStatus": "private"}})])
    with pytest.raises(youtube_client.YouTubeError, match="video_id vide retourne par videos.insert"):
        youtube_client.upload_video(video, thumb, META, CFG, service=svc, sleep=lambda _s: None, thumbnail_delay_s=0)
    assert svc.thumb_calls == 0


def test_thumbnail_polls_processing_until_succeeded(media_files: tuple[Path, Path]) -> None:
    video, thumb = media_files
    sleeps: list[float] = []
    svc = FakeService(
        video_id="vid-poll",
        processing_statuses=["processing", "processing", "succeeded"],
    )
    res = youtube_client.upload_video(video, thumb, META, CFG, service=svc, sleep=sleeps.append, thumbnail_delay_s=0)
    assert res["video_id"] == "vid-poll"
    assert res["processing_status"] == "succeeded"
    assert res["thumbnail_verified"] is True
    assert res["thumbnail_set"] is True
    assert svc.videos_list_calls == 3
    assert svc.videos_list_kwargs == {"part": "processingDetails,status", "id": "vid-poll"}
    assert sleeps == [10.0, 10.0]
    assert svc.thumb_calls == 1


def test_thumbnail_poll_capped_at_300s(media_files: tuple[Path, Path]) -> None:
    video, thumb = media_files
    sleeps: list[float] = []
    svc = FakeService(processing_statuses=["processing"])
    res = youtube_client.upload_video(video, thumb, META, CFG, service=svc, sleep=sleeps.append, thumbnail_delay_s=0)
    assert res["processing_status"] == "processing"
    assert len(sleeps) == 30
    assert sum(sleeps) == 300.0
    assert svc.thumb_calls == 1
    assert res["thumbnail_set"] is True
    assert res["thumbnail_verified"] is False


def test_thumbnail_403_scope_missing_falls_back_to_delay(media_files: tuple[Path, Path]) -> None:
    video, thumb = media_files
    sleeps: list[float] = []
    svc = FakeService(videos_list_error=FakeHttpError(403))
    res = youtube_client.upload_video(video, thumb, META, CFG, service=svc, sleep=sleeps.append, thumbnail_delay_s=90)
    assert res["processing_status"] is None
    assert res["thumbnail_set"] is True
    assert res["thumbnail_verified"] is False
    assert sleeps == [90.0]
    assert svc.thumb_calls == 1


def test_thumbnail_delay_resolution_env_and_default(
    media_files: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    video, thumb = media_files
    monkeypatch.delenv("YOUTUBE_THUMB_DELAY_S", raising=False)
    assert youtube_client.resolve_thumbnail_delay() == 90.0
    monkeypatch.setenv("YOUTUBE_THUMB_DELAY_S", "0")
    assert youtube_client.resolve_thumbnail_delay() == 0.0
    assert youtube_client.resolve_thumbnail_delay(12) == 12.0
    sleeps: list[float] = []
    svc = FakeService(videos_list_error=FakeHttpError(403))
    res = youtube_client.upload_video(video, thumb, META, CFG, service=svc, sleep=sleeps.append)
    assert sleeps == []  # YOUTUBE_THUMB_DELAY_S=0 en test
    assert res["thumbnail_set"] is True
    assert res["thumbnail_verified"] is False
