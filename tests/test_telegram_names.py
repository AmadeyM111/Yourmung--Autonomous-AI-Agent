from __future__ import annotations

import json
from pathlib import Path

from ouroboros.telegram_names import addressing_hit, latinize, load_aliases, name_matches, skeleton


def test_canonical_forms_share_a_skeleton():
    assert skeleton("yourmung") == skeleton("юрмунг") == skeleton("ёрмунг") == skeleton("йормунг")
    assert skeleton("yourmung") == "rmng"


def test_name_matches_speech_variants():
    for word in ("yourmung", "юрмунг", "ёрмунг", "йормунг", "ермунг", "yormung"):
        assert name_matches(word), word


def test_one_edit_still_matches():
    assert name_matches("юрмунк")
    assert name_matches("yourmunk")


def test_short_and_unrelated_do_not_match():
    assert not name_matches("your")
    assert not name_matches("привет")
    assert not name_matches("мур")


def test_addressing_hit_finds_name_in_sentence():
    assert addressing_hit("Юрмунг, сводка по почте") == "Юрмунг"
    assert addressing_hit("сделай сводку") == ""


def test_addressing_hit_joins_stt_split_name():
    assert addressing_hit("your mung, сводка") == "your mung"
    assert addressing_hit("юр мунг сделай сводку") == "юр мунг"
    assert addressing_hit("ер мунг, задачи") == "ер мунг"


def test_load_aliases_from_file(tmp_path: Path):
    path = tmp_path / "telegram_names.json"
    path.write_text(json.dumps({"canonical": "yourmung", "aliases": ["юрм"]}), encoding="utf-8")
    names = load_aliases(path)
    assert "yourmung" in names
    assert "юрм" in names


def test_latinize_maps_yo():
    assert latinize("ёрмунг") == latinize("ермунг")
