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

from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import StrEnum
from typing import Any

import yaml

# OKF v0.2 §11: `type` is the only always-required frontmatter key.
REQUIRED_FRONTMATTER_KEYS = ("type",)

_FRONTMATTER_DELIM = "---"


class _Loader(yaml.SafeLoader):
    """SafeLoader that leaves timestamps as the text the author wrote.

    PyYAML implements YAML 1.1, whose implicit resolvers turn a value like
    `2026-06-30T14:00:00Z` into a `datetime`. Dumping it back yields
    `2026-06-30 14:00:00+00:00`, so a parse/serialize round-trip silently
    rewrites the author's frontmatter. Dropping the resolver keeps every
    value a string, matching the YAML 1.2 core schema.
    """


_Loader.yaml_implicit_resolvers = {
    ch: [(tag, regexp) for tag, regexp in resolvers if tag != "tag:yaml.org,2002:timestamp"]
    for ch, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}


class OKFDocumentError(ValueError):
    pass


@dataclass
class OKFDocument:
    frontmatter: dict[str, Any] = field(default_factory=dict)
    body: str = ""

    @classmethod
    def parse(cls, text: str) -> "OKFDocument":
        lines = text.splitlines()
        if not lines or lines[0].strip() != _FRONTMATTER_DELIM:
            return cls(frontmatter={}, body=text)

        end_idx = None
        for i in range(1, len(lines)):
            if lines[i].strip() == _FRONTMATTER_DELIM:
                end_idx = i
                break
        if end_idx is None:
            raise OKFDocumentError("Unterminated YAML frontmatter block")

        fm_text = "\n".join(lines[1:end_idx])
        try:
            fm = yaml.load(fm_text, Loader=_Loader) or {}
        except yaml.YAMLError as e:
            raise OKFDocumentError(f"Invalid YAML in frontmatter: {e}") from e
        if not isinstance(fm, dict):
            raise OKFDocumentError("Frontmatter must be a YAML mapping")

        body = "\n".join(lines[end_idx + 1:])
        if body.startswith("\n"):
            body = body[1:]
        return cls(frontmatter=fm, body=body)

    def serialize(self) -> str:
        fm_text = yaml.safe_dump(
            self.frontmatter, sort_keys=False, allow_unicode=True
        ).rstrip()
        body = self.body if self.body.endswith("\n") else self.body + "\n"
        return f"{_FRONTMATTER_DELIM}\n{fm_text}\n{_FRONTMATTER_DELIM}\n\n{body}"

    def validate(self) -> None:
        missing = [k for k in REQUIRED_FRONTMATTER_KEYS if not self.frontmatter.get(k)]
        if missing:
            raise OKFDocumentError(
                f"Missing required frontmatter keys: {', '.join(missing)}"
            )


def normalize_verified(frontmatter: dict[str, Any]) -> list[dict[str, Any]]:
    """Return the `verified` events as a list (OKF v0.2 §5.2).

    A single verifier MAY be written as one `{ by, at }` mapping without the
    list dash; consumers MUST treat a bare mapping as a one-element list.
    """
    verified = frontmatter.get("verified")
    if verified is None:
        return []
    if isinstance(verified, dict):
        return [verified]
    if isinstance(verified, list):
        return [v for v in verified if isinstance(v, dict)]
    return []


def trust_tier(frontmatter: dict[str, Any]) -> str:
    """Derive a concept's trust tier from `verified` (OKF v0.2 §5.3).

    - No `verified` key ⇒ "unverified".
    - `verified` by non-`human:` actors only ⇒ "machine-confirmed".
    - `verified` by a `human:<id>` actor ⇒ "human-reviewed".
    """
    events = normalize_verified(frontmatter)
    if not events:
        return "unverified"
    for event in events:
        by = str(event.get("by") or "")
        if by.startswith("human:"):
            return "human-reviewed"
    return "machine-confirmed"


class StalenessState(StrEnum):
    """The four outcomes of evaluating `stale_after` (OKF v0.2 §5.5)."""

    STALE = "stale"
    FRESH = "fresh"
    UNDECIDABLE = "undecidable"
    NOT_DECLARED = "not_declared"


@dataclass(frozen=True)
class Staleness:
    """The result of evaluating `stale_after` (OKF v0.2 §5.5).

    `state` is one of:

    - `stale`: `stale_after` names an instant and `now >= stale_after`.
    - `fresh`: `stale_after` names an instant and `now < stale_after`.
    - `undecidable`: `stale_after` is present but does not name an instant
      (null, empty, date-only, offset-less, or not parseable), so staleness
      cannot be decided from the bundle.
    - `not_declared`: the `stale_after` key is missing; §5.5 makes it
      optional, so no date-based staleness gate was declared.

    `reason` says why, in a few words, so a consumer can surface it.
    """

    state: StalenessState
    reason: str

    def __post_init__(self) -> None:
        if not isinstance(self.state, StalenessState):
            # Coerce a plain string; anything else (or an unknown string)
            # raises ValueError from the enum.
            object.__setattr__(self, "state", StalenessState(self.state))

    @property
    def decidable(self) -> bool:
        return self.state != StalenessState.UNDECIDABLE


def staleness(frontmatter: dict[str, Any], now: datetime | None = None) -> Staleness:
    """Evaluate `stale_after` (OKF v0.2 §5.5) without collapsing the cases.

    §5 requires every timestamp to be an ISO 8601 datetime with an explicit
    UTC offset. Parsing is `datetime.fromisoformat` (with the extensions it
    accepts), after the same `T` check `is_stale()` has always applied. A
    value that does not name an instant is reported as `undecidable` rather
    than as fresh, so a consumer applying §10.5's gate can tell "no expiry
    declared" (`not_declared`) from "an expiry was declared that I could not
    read" and surface the latter instead of silently passing it. A date-only
    `2026-12-31` is a different instant in every timezone, so it is not
    guessed at.
    """
    if "stale_after" not in frontmatter:
        return Staleness(StalenessState.NOT_DECLARED, "stale_after not declared")
    value = frontmatter["stale_after"]
    if value is None:
        return Staleness(StalenessState.UNDECIDABLE, "stale_after is null")
    raw = str(value)
    if raw == "":
        return Staleness(StalenessState.UNDECIDABLE, "stale_after is empty")
    unparseable = "stale_after is not parseable as a datetime (datetime.fromisoformat)"
    if "T" not in raw:
        try:
            date.fromisoformat(raw)
        except ValueError:
            return Staleness(
                StalenessState.UNDECIDABLE,
                "stale_after has no 'T' separator and is not a date-only value",
            )
        return Staleness(StalenessState.UNDECIDABLE, "stale_after is date-only; names no instant")
    try:
        stale_after = datetime.fromisoformat(raw)
    except ValueError:
        return Staleness(StalenessState.UNDECIDABLE, unparseable)
    if stale_after.tzinfo is None:
        return Staleness(StalenessState.UNDECIDABLE, "stale_after has no UTC offset")
    if (now or datetime.now(timezone.utc)) >= stale_after:
        return Staleness(StalenessState.STALE, "now >= stale_after")
    return Staleness(StalenessState.FRESH, "now < stale_after")


def is_stale(frontmatter: dict[str, Any], now: datetime | None = None) -> bool:
    """Whether a concept is stale per `stale_after` (OKF v0.2 §5.5).

    A concept is stale when `now >= stale_after`. Returns False when
    `stale_after` is not declared, falsey, or undecidable; see `staleness()`
    for the form that keeps those cases apart.
    """
    if not frontmatter.get("stale_after"):
        # Legacy guard: ad30107 stringified `frontmatter.get("stale_after") or ""`,
        # so any falsey value was never stale, whatever its `__str__` says.
        return False
    return staleness(frontmatter, now).state is StalenessState.STALE
