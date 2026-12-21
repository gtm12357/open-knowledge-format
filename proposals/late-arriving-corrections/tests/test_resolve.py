"""Tests for the late-arriving correction fixture: the same valid_at gives different correct answers by known_at."""

import json
import shutil
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from resolve import UNDECIDABLE, answer, load_assertions, read_frontmatter  # noqa: E402

BUNDLE = HERE / "bundle"
CASES = json.loads((HERE / "expected.json").read_text())


@pytest.mark.parametrize("case", CASES, ids=[f"{c['valid_at']}@{c['known_at'][:10]}" for c in CASES])
def test_expected_answers(case):
    """Every row of expected.json resolves to its expected concept."""
    assert answer(BUNDLE, "return-window", case["valid_at"], case["known_at"]) == case["expected"]


def test_same_date_two_correct_answers():
    """The core claim: one real-world date, two answers that are each right for what was known."""
    before = answer(BUNDLE, "return-window", "2026-02-20", "2026-03-20T00:00:00Z")
    after = answer(BUNDLE, "return-window", "2026-02-20", "2026-04-03T00:00:00Z")
    assert (before, after) == ("return-window-a", "return-window-c")


def test_rewriting_in_place_loses_history(tmp_path):
    """Negative control: editing B's valid_from instead of adding C cannot reproduce the March 20 answer."""
    rewritten = tmp_path / "bundle"
    shutil.copytree(BUNDLE, rewritten)
    (rewritten / "policies" / "return-window-c.md").unlink()
    b = rewritten / "policies" / "return-window-b.md"
    b.write_text(b.read_text().replace('valid_from: "2026-03-01"', 'valid_from: "2026-02-15"'))
    assert answer(rewritten, "return-window", "2026-02-20", "2026-04-03T00:00:00Z") == "return-window-b"
    assert answer(rewritten, "return-window", "2026-02-20", "2026-03-20T00:00:00Z") != "return-window-a"


def test_answers_survive_export_without_git(tmp_path):
    """The meaning travels with the files: a copy with no repository history gives the same answers."""
    exported = tmp_path / "exported"
    shutil.copytree(BUNDLE, exported)
    assert not (exported / ".git").exists()
    for case in CASES:
        assert answer(exported, "return-window", case["valid_at"], case["known_at"]) == case["expected"]


def test_unreadable_time_is_undecidable(tmp_path):
    """A recorded_at that does not parse gives UNDECIDABLE, never a confident answer."""
    broken = tmp_path / "bundle"
    shutil.copytree(BUNDLE, broken)
    c = broken / "policies" / "return-window-c.md"
    c.write_text(c.read_text().replace('"2026-04-02T09:00:00Z"', '"April 2nd"'))
    assert answer(broken, "return-window", "2026-02-20", "2026-04-03T00:00:00Z") == UNDECIDABLE


def test_offsetless_datetime_is_undecidable(tmp_path):
    """OKF v0.3 §5: a date-time without an offset is invalid, so it cannot order assertions."""
    broken = tmp_path / "bundle"
    shutil.copytree(BUNDLE, broken)
    b = broken / "policies" / "return-window-b.md"
    b.write_text(b.read_text().replace('"2026-03-05T09:00:00Z"', '"2026-03-05T09:00:00"'))
    assert answer(broken, "return-window", "2026-03-10", "2026-03-20T00:00:00Z") == UNDECIDABLE


def test_bundle_is_plain_okf_v03():
    """Every concept has the required `type`; the root index declares v0.3; no lifecycle key is misused."""
    assert read_frontmatter(BUNDLE / "index.md")["okf_version"] == "0.3"
    concepts = [p for p in (BUNDLE / "policies").glob("*.md")]
    assert len(concepts) == 3
    for path in concepts:
        fm = read_frontmatter(path)
        assert fm.get("type")
        assert "status" not in fm and "superseded_by" not in fm
    assert len(load_assertions(BUNDLE)) == 3
