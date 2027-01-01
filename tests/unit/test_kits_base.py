"""Kit CI : contrat _base, alignement impasto, champ declaratif kits et controle de parite (Lot 9)."""

from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
KITS = ROOT / "assets" / "kits"
PARITY_PATH = KITS / "_base" / "parity_check.py"


@pytest.fixture(scope="module")
def schema() -> dict[str, Any]:
    data: dict[str, Any] = json.loads((ROOT / "config" / "channel.schema.json").read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator.check_schema(data)
    return data


@pytest.fixture(scope="module")
def config() -> dict[str, Any]:
    data: dict[str, Any] = json.loads((ROOT / "config" / "channel.json").read_text(encoding="utf-8"))
    return data


def _load_parity() -> Any:
    spec = importlib.util.spec_from_file_location("kit_parity_check", PARITY_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _gray_image(path: Path, value: int, size: int = 64) -> None:
    Image.new("L", (size, size), value).save(path)


def test_base_kit_contract_files_exist() -> None:
    for name in ("KIT_SPEC.md", "cache.js", "textures.js", "paper.js", "index.js", "parity_check.py"):
        path = KITS / "_base" / name
        assert path.is_file(), f"{name} manquant dans assets/kits/_base"
    spec = (KITS / "_base" / "KIT_SPEC.md").read_text(encoding="utf-8")
    for needle in ("SSIM", "PSNR", "0,97", "plateKey", "bake", "drawBaked", "invalidation"):
        assert needle.lower() in spec.lower(), f"KIT_SPEC.md doit mentionner {needle}"


def test_impasto_kit_is_aligned_on_base_spec() -> None:
    doc = (KITS / "impasto" / "KIT.md").read_text(encoding="utf-8")
    assert "_base/KIT_SPEC.md" in doc
    assert "parity_check.py" in doc
    assert "2 vCPU" not in doc
    assert "4 vCPU" in doc
    engine = (KITS / "impasto" / "engine" / "impasto.js").read_text(encoding="utf-8")
    assert "2 vCPU" not in engine
    assert "Math.random" not in engine


def test_kits_field_points_to_existing_kit(config: dict[str, Any]) -> None:
    kits = config.get("kits")
    assert isinstance(kits, dict)
    assert kits.get("impasto") == "assets/kits/impasto"
    assert kits.get("crayon-book") == "assets/kits/crayon-book"
    assert kits.get("rubber-hose") == "assets/kits/rubber-hose"
    for style, rel in kits.items():
        assert style in config["style_rotation"]
        path = ROOT / rel
        assert path.is_dir(), f"kit {rel} absent"
        assert (path / "KIT.md").is_file()
        assert (ROOT / rel / "engine").is_dir()


def test_crayon_book_and_rubber_hose_kits_are_documented_and_deterministic() -> None:
    expected = {
        "crayon-book": ["engine/gl.js", "engine/crayon.js"],
        "rubber-hose": ["engine/film.js"],
    }
    for style, files in expected.items():
        kit_dir = KITS / style
        doc = (kit_dir / "KIT.md").read_text(encoding="utf-8")
        for needle in ("_base/KIT_SPEC.md", "parity_check.py", "render_budget", "SSIM", "PSNR", "ms/image"):
            assert needle.lower() in doc.lower(), f"KIT.md {style} doit mentionner {needle}"
        for rel in files:
            engine = (kit_dir / rel).read_text(encoding="utf-8")
            assert engine.strip(), f"{rel} vide dans assets/kits/{style}"
            assert "Math.random" not in engine, f"Math.random interdit dans {style}/{rel}"
            assert "Date.now" not in engine, f"Date.now interdit dans {style}/{rel}"


def test_schema_rejects_bad_kits_entries(schema: dict[str, Any], config: dict[str, Any]) -> None:
    validator = jsonschema.Draft202012Validator(schema)

    bad_style = copy.deepcopy(config)
    bad_style["kits"]["inconnu"] = "assets/kits/impasto"
    assert list(validator.iter_errors(bad_style))

    bad_path = copy.deepcopy(config)
    bad_path["kits"]["impasto"] = "/tmp/kit"
    assert list(validator.iter_errors(bad_path))

    no_kits = copy.deepcopy(config)
    del no_kits["kits"]
    assert list(validator.iter_errors(no_kits)) == []


def test_parity_check_accepts_identical_images(tmp_path: Path) -> None:
    parity = _load_parity()
    ref = tmp_path / "ref"
    kit = tmp_path / "kit"
    ref.mkdir()
    kit.mkdir()
    for i in range(5):
        _gray_image(ref / f"t_{i}.png", 40 + i * 30)
        _gray_image(kit / f"t_{i}.png", 40 + i * 30)
    assert parity.main(["--ref", str(ref), "--kit", str(kit), "--min-frames", "5"]) == 0


def test_parity_check_rejects_divergent_images(tmp_path: Path) -> None:
    parity = _load_parity()
    ref = tmp_path / "ref"
    kit = tmp_path / "kit"
    ref.mkdir()
    kit.mkdir()
    for i in range(5):
        _gray_image(ref / f"t_{i}.png", 30)
        _gray_image(kit / f"t_{i}.png", 220)
        assert parity.ssim([30] * (256 * 256), [220] * (256 * 256)) < 0.97
    assert parity.main(["--ref", str(ref), "--kit", str(kit), "--min-frames", "5"]) == 1


def test_parity_check_requires_five_frames(tmp_path: Path) -> None:
    parity = _load_parity()
    ref = tmp_path / "ref"
    kit = tmp_path / "kit"
    ref.mkdir()
    kit.mkdir()
    for i in range(4):
        _gray_image(ref / f"t_{i}.png", 128)
        _gray_image(kit / f"t_{i}.png", 128)
    assert parity.main(["--ref", str(ref), "--kit", str(kit)]) == 1


def test_channel_json_lists_validated_kits(config: dict[str, Any]) -> None:
    kits = config["kits"]
    assert kits == {
        "impasto": "assets/kits/impasto",
        "crayon-book": "assets/kits/crayon-book",
        "rubber-hose": "assets/kits/rubber-hose",
    }
    kit_json = json.loads((ROOT / "config" / "channel.json").read_text(encoding="utf-8"))
    assert kit_json["kits"] == kits
