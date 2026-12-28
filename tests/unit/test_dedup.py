"""Anti-doublon (Lot 4) : faux positifs exclus, doublons reformules et recoupements bloques."""

from __future__ import annotations

from pathlib import Path

from grain_de_sable.orchestration import task_builder
from grain_de_sable.state import dedup, registry

REPO_ROOT = Path(__file__).resolve().parents[2]


def _state(*videos: dict) -> dict:
    return {"version": 2, "videos": list(videos)}


def test_exact_topic_key_and_sha256_blocked() -> None:
    state = _state({"topic_key": "incendie-chicago", "title": "Chicago", "sha256": "abc123"})
    dup_key = dedup.find_duplicate(state, topic_key="incendie-chicago")
    assert dup_key is not None and dup_key["reason"] == "same_topic_key"
    dup_sha = dedup.find_duplicate(state, sha256="abc123")
    assert dup_sha is not None and dup_sha["reason"] == "same_video_sha256"


def test_reformulated_duplicate_is_blocked() -> None:
    state = _state(
        {
            "topic_key": "incendie-chicago-1871",
            "topic_title": "Le grand incendie de Chicago",
            "title": "Chicago 1871 : le grand incendie",
        }
    )
    dup = dedup.find_duplicate(
        state,
        topic_key="grand-incendie-chicago",
        topic_title="Le grand incendie de Chicago",
        title="Le grand incendie de Chicago",
    )
    assert dup is not None
    assert dup["reason"].startswith(("topic_", "title_"))


def test_alcatraz_affaire_garde_vs_alcatraz_evasion_passes() -> None:
    state = _state(
        {
            "topic_key": "alcatraz-evasion-1962",
            "topic_title": "L'evasion d'Alcatraz de 1962",
            "title": "Alcatraz : l'evasion de 1962",
        }
    )
    assert (
        dedup.find_duplicate(
            state,
            topic_key="affaire-alcatraz-garde",
            topic_title="La garde d'Alcatraz",
            title="La garde d'Alcatraz",
        )
        is None
    )


def test_short_slugs_vol_19_vs_vol_191_pass() -> None:
    state = _state({"topic_key": "vol-19", "topic_title": "Vol 19", "title": "Vol 19"})
    assert dedup.find_duplicate(state, topic_key="vol-191", topic_title="Vol 191", title="Vol 191") is None


def test_old_one_token_title_does_not_block_new_title() -> None:
    state = _state({"topic_key": "alcatraz", "topic_title": "Alcatraz", "title": "Alcatraz"})
    assert (
        dedup.find_duplicate(
            state,
            topic_key="autre-cle",
            topic_title="Alcatraz, evasion 1962",
            title="Alcatraz evasion 1962",
        )
        is None
    )


def test_same_year_and_place_blocks() -> None:
    state = _state({"topic_key": "naufrage-x", "topic_title": "Naufrage X", "place": "Bretagne", "year": 1912})
    dup = dedup.find_duplicate(state, topic_key="autre-cle", topic_title="Un autre recit", place="Bretagne", year=1912)
    assert dup is not None
    assert dup["reason"].startswith("same_year_place")


def test_same_year_and_two_entities_block() -> None:
    state = _state({"topic_key": "grand-incendie-chicago", "topic_title": "Grand incendie de Chicago", "year": 1871})
    dup = dedup.find_duplicate(
        state,
        topic_key="autre-cle",
        topic_title="Chicago en flammes",
        entities=["incendie", "chicago"],
        year=1871,
    )
    assert dup is not None
    assert dup["reason"].startswith("same_year_entities")


def test_shared_source_domains_and_entity_block() -> None:
    state = _state(
        {
            "topic_key": "paquebot-waratah",
            "topic_title": "Disparition du paquebot Waratah",
            "sources": [
                "https://www.bbc.com/news/story",
                "https://en.wikipedia.org/wiki/SS_Waratah",
            ],
        }
    )
    dup = dedup.find_duplicate(
        state,
        topic_key="autre-cle",
        topic_title="Le Waratah a disparu",
        sources=[
            "https://bbc.com/other-page",
            "https://en.wikipedia.org/wiki/Another_page",
        ],
    )
    assert dup is not None
    assert dup["reason"].startswith("shared_sources_entity")


def test_shared_source_domains_alone_do_not_block() -> None:
    state = _state(
        {
            "topic_key": "paquebot-waratah",
            "topic_title": "Disparition du paquebot Waratah",
            "sources": ["https://www.bbc.com/a", "https://en.wikipedia.org/wiki/A"],
        }
    )
    dup = dedup.find_duplicate(
        state,
        topic_key="autre-cle",
        topic_title="Un mystere polynesien sans rapport",
        sources=["https://bbc.com/b", "https://en.wikipedia.org/wiki/B"],
    )
    assert dup is None


def test_domain_helpers() -> None:
    assert dedup.domain_of("https://www.BBC.com:443/path") == "bbc.com"
    assert dedup.domains_from_urls(["https://en.wikipedia.org/x", "https://www.bbc.co.uk/y"]) == {
        "en.wikipedia.org",
        "bbc.co.uk",
    }


def test_registry_record_is_idempotent_and_writes_json_only(tmp_path: Path) -> None:
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    root_published = REPO_ROOT / "state" / "published.json"
    state_dir.joinpath("published.json").write_text(root_published.read_text(encoding="utf-8"), encoding="utf-8")

    entry = {
        "run_id": "20261226-120000-abcd",
        "topic_key": "Affaire Test",
        "topic_title": "Affaire test",
        "title": "Affaire test : le mystere",
        "youtube_video_id": "VID123",
        "youtube_url": "https://youtu.be/VID123",
    }
    registry.record_published(entry, tmp_path)
    registry.record_published(entry, tmp_path)
    registry.record_published({**entry, "run_id": "autre-run"}, tmp_path)

    state = registry.load_state(tmp_path)
    assert state["version"] == registry.SCHEMA_VERSION == 2
    assert len(state["videos"]) == 1
    assert state["videos"][0]["topic_key"] == "affaire-test"
    assert not (state_dir / "published.txt").exists()

    summary = task_builder.write_published_summary(tmp_path / "work" / "run1", tmp_path)
    text = summary.read_text(encoding="utf-8")
    assert "affaire-test" in text
    assert "https://youtu.be/VID123" in text
