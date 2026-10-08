# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

from __future__ import annotations

import dataclasses
from datetime import date, datetime, timedelta, timezone

import pytest

from reference_agent.bundle.document import (
    OKFDocument,
    OKFDocumentError,
    Staleness,
    StalenessState,
    is_stale,
    normalize_verified,
    staleness,
    trust_tier,
)


def test_roundtrip_preserves_frontmatter_and_body():
    src = (
        "---\n"
        "type: BigQuery Table\n"
        "title: Sample\n"
        "description: A sample table.\n"
        "tags: [a, b]\n"
        "timestamp: 2026-05-27T00:00:00+00:00\n"
        "---\n"
        "\n"
        "# Sample\n"
        "\n"
        "Body text.\n"
    )
    doc = OKFDocument.parse(src)
    assert doc.frontmatter["type"] == "BigQuery Table"
    assert doc.frontmatter["tags"] == ["a", "b"]
    assert doc.body.startswith("# Sample")

    serialized = doc.serialize()
    reparsed = OKFDocument.parse(serialized)
    assert reparsed.frontmatter == doc.frontmatter
    assert reparsed.body.strip() == doc.body.strip()


def test_parse_no_frontmatter_treats_all_as_body():
    src = "# Hello\n\nNo frontmatter here.\n"
    doc = OKFDocument.parse(src)
    assert doc.frontmatter == {}
    assert "Hello" in doc.body


def test_unterminated_frontmatter_raises():
    src = "---\ntype: X\nstill in frontmatter\n"
    with pytest.raises(OKFDocumentError):
        OKFDocument.parse(src)


def test_validate_rejects_missing_type():
    doc = OKFDocument(frontmatter={"title": "Y"})
    with pytest.raises(OKFDocumentError) as exc:
        doc.validate()
    assert "type" in str(exc.value)


def test_validate_accepts_type_only():
    # OKF v0.2 §11: `type` is the only always-required key.
    OKFDocument(frontmatter={"type": "X"}).validate()


def test_normalize_verified_treats_bare_mapping_as_list():
    fm = {"verified": {"by": "human:ahormati", "at": "2026-06-25T09:00:00Z"}}
    assert normalize_verified(fm) == [
        {"by": "human:ahormati", "at": "2026-06-25T09:00:00Z"}
    ]
    assert normalize_verified({}) == []


def test_trust_tier():
    assert trust_tier({}) == "unverified"
    assert trust_tier(
        {"verified": [{"by": "process:finance-nightly", "at": "x"}]}
    ) == "machine-confirmed"
    assert trust_tier(
        {"verified": [
            {"by": "process:finance-nightly", "at": "x"},
            {"by": "human:ahormati", "at": "y"},
        ]}
    ) == "human-reviewed"
    # A bare mapping is treated as a one-element list.
    assert trust_tier({"verified": {"by": "human:ahormati", "at": "z"}}) == "human-reviewed"


def test_is_stale():
    ref = datetime(2026, 9, 23, 12, 0, tzinfo=timezone.utc)
    assert is_stale({"stale_after": "2026-09-23T00:00:00Z"}, now=ref) is True
    assert is_stale({"stale_after": "2026-09-24T00:00:00Z"}, now=ref) is False
    assert is_stale({}, now=ref) is False
    assert is_stale({"stale_after": "not-a-date"}, now=ref) is False
    # A date-only value is ignored rather than read as midnight in whichever
    # zone the consumer happens to run in.
    assert is_stale({"stale_after": "2026-09-23"}, now=ref) is False
    assert is_stale({"stale_after": "2026-09-23T00:00:00"}, now=ref) is False


# Every value below is six years before NOW, so any value that names an
# instant is stale; the rest are undecidable. These are the nine values from
# the #24 comment: eight parametrized rows plus the absent case. (Issue #24.)
_NOW = datetime(2026, 10, 8, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    ("raw", "state"),
    [
        ("2020-01-01T00:00:00Z", "stale"),  # §5 form
        ("2020-01-01T00:00:00+00:00", "stale"),  # §5 form, numeric offset
        ("2020-01-01", "undecidable"),  # date-only, the pre-#6 form
        ("2020-01-01T00:00:00", "undecidable"),  # datetime, no offset
        ("2020-01-01 00:00:00+00:00", "undecidable"),  # PyYAML safe_dump form
        ("not-a-date", "undecidable"),  # malformed
        ("2020-13-45T00:00:00Z", "undecidable"),  # malformed, T present
        ("", "undecidable"),  # empty
    ],
)
def test_staleness_states(raw, state):
    result = staleness({"stale_after": raw}, now=_NOW)
    assert isinstance(result, Staleness)
    assert result.state == state
    assert isinstance(result.state, StalenessState)
    assert result.reason
    assert result.decidable is (state != "undecidable")
    # The boolean form only ever reports a decided "stale".
    assert is_stale({"stale_after": raw}, now=_NOW) is (state == "stale")


def test_staleness_missing_key_is_not_declared_and_null_is_undecidable():
    # A missing key means no date-based staleness gate was declared (§5.5,
    # optional). A present null (`stale_after:` with no value) was written
    # and says nothing, which is a different case.
    missing = staleness({}, now=_NOW)
    assert missing.state is StalenessState.NOT_DECLARED
    assert missing.decidable
    null = staleness({"stale_after": None}, now=_NOW)
    assert null.state is StalenessState.UNDECIDABLE
    assert "null" in null.reason
    assert staleness({"stale_after": ""}, now=_NOW).state is StalenessState.UNDECIDABLE


def test_staleness_reasons_distinguish_the_undecidable_forms():
    reasons = {
        raw: staleness({"stale_after": raw}, now=_NOW).reason
        for raw in (
            "2020-01-01",
            "2020-01-01T00:00:00",
            "2020-01-01 00:00:00+00:00",
            "not-a-date",
            "2020-13-45T00:00:00Z",
            "",
            "abcd-ef-gh",
        )
    }
    assert "date-only" in reasons["2020-01-01"]
    assert "offset" in reasons["2020-01-01T00:00:00"]
    # No 'T': the spec's separator is missing, whatever else the value is.
    assert "no 'T' separator" in reasons["not-a-date"]
    assert "no 'T' separator" in reasons["2020-01-01 00:00:00+00:00"]
    assert "no 'T' separator" in reasons["abcd-ef-gh"]
    assert "date-only; names no instant" not in reasons["abcd-ef-gh"]
    # 'T' present but fromisoformat rejects it.
    assert "fromisoformat" in reasons["2020-13-45T00:00:00Z"]
    assert "empty" in reasons[""]


def test_staleness_boundary_and_future():
    at = "2026-10-08T00:00:00Z"
    assert staleness({"stale_after": at}, now=_NOW).state is StalenessState.STALE  # now == stale_after
    before = datetime(2026, 10, 7, 23, 59, 59, tzinfo=timezone.utc)
    assert staleness({"stale_after": at}, now=before).state is StalenessState.FRESH
    assert staleness({"stale_after": "2030-01-01T00:00:00Z"}, now=_NOW).state is StalenessState.FRESH
    # A non-UTC offset names an instant and compares as one.
    assert staleness({"stale_after": "2026-10-08T05:00:00+05:00"}, now=_NOW).state is StalenessState.STALE
    assert staleness({"stale_after": "2026-10-07T19:00:00-05:00"}, now=before).state is StalenessState.FRESH
    assert staleness({"stale_after": "2026-10-07T19:00:00-05:00"}, now=_NOW).state is StalenessState.STALE


def test_staleness_through_the_document_parser():
    def fm(frontmatter: str) -> dict:
        return OKFDocument.parse(f"---\n{frontmatter}\n---\nbody\n").frontmatter

    assert staleness(fm("type: Note"), now=_NOW).state is StalenessState.NOT_DECLARED
    # `stale_after:` with no value parses to None: present, says nothing.
    assert staleness(fm("type: Note\nstale_after:"), now=_NOW).state is StalenessState.UNDECIDABLE
    assert staleness(fm("type: Note\nstale_after: null"), now=_NOW).state is StalenessState.UNDECIDABLE
    assert staleness(fm("type: Note\nstale_after: 2020-01-01"), now=_NOW).state is StalenessState.UNDECIDABLE
    assert staleness(fm("type: Note\nstale_after: 2020-01-01T00:00:00Z"), now=_NOW).state is StalenessState.STALE
    assert staleness(fm("type: Note\nstale_after: 2030-01-01T00:00:00Z"), now=_NOW).state is StalenessState.FRESH


def test_staleness_is_frozen_and_rejects_unknown_states():
    result = staleness({"stale_after": "2020-01-01T00:00:00Z"}, now=_NOW)
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.state = StalenessState.FRESH  # type: ignore[misc]
    with pytest.raises(ValueError):
        Staleness("banana", "")
    assert Staleness("stale", "x").state is StalenessState.STALE


@pytest.mark.parametrize(
    "value",
    [
        None,
        date(2020, 1, 1),
        datetime(2020, 1, 1, tzinfo=timezone.utc),
        datetime(2020, 1, 1),
        datetime(2020, 1, 1, tzinfo=timezone(timedelta(hours=-5))),
        0,
        1,
        True,
        False,
        [],
        {},
    ],
)
def test_is_stale_legacy_matrix_over_yaml_native_values(value):
    # is_stale() keeps its historical answer for every non-string value:
    # only a string with a `T`, parseable, with an offset, can be stale.
    assert is_stale({"stale_after": value}, now=_NOW) is False
    assert staleness({"stale_after": value}, now=_NOW).state is not StalenessState.STALE


def test_is_stale_legacy_matrix_aware_past_string_is_true():
    assert is_stale({"stale_after": "2020-01-01T00:00:00Z"}, now=_NOW) is True


def test_is_stale_legacy_guard_falsey_object_with_timestamp_str():
    # ad30107 computed `str(frontmatter.get("stale_after") or "")`, so a
    # falsey object was never stale even if its __str__ is a valid aware
    # timestamp. is_stale() keeps that answer; staleness() reads the string.
    class _FalseyStamp:
        def __bool__(self) -> bool:
            return False

        def __str__(self) -> str:
            return "2020-01-01T00:00:00+00:00"

    fm = {"stale_after": _FalseyStamp()}
    assert is_stale(fm, now=_NOW) is False
    assert staleness(fm, now=_NOW).state is StalenessState.STALE
