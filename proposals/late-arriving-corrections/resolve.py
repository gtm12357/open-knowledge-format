"""Answer "what applied at valid_at, as known at known_at?" over an OKF v0.3 bundle.

Each concept may carry an `x-denovo-assertion` extension mapping (OKF v0.3 §4.1 permits `x-` keys):

    subject      what the assertion is about; assertions compete only within one subject
    value        the asserted value (opaque to the resolver)
    valid_from   start of applicability, an OKF timestamp (RFC 3339 date-time or date)
    valid_until  optional end of applicability, exclusive
    recorded_at  when the bundle learned the assertion; never edited after the fact
    supersedes   optional list of concept ids whose applicability ends at this valid_from
    corrects     optional list of concept ids this assertion replaces, from its recorded_at on

Records are immutable. A late correction is a new record, so a query with an earlier known_at still
reconstructs what the bundle knew then. A timestamp that does not parse makes the answer UNDECIDABLE,
never a guess (the same rule OKF v0.3 §5.5 sets for stale_after).

Usage:  python resolve.py BUNDLE_DIR VALID_AT KNOWN_AT
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path

import yaml

EXTENSION_KEY = "x-denovo-assertion"
UNDECIDABLE = "UNDECIDABLE"


class Undecidable(ValueError):
    """Raised when an assertion's time cannot be read, so no answer can be given safely."""


def parse_timestamp(value: object, where: str) -> datetime:
    """Read an OKF v0.3 timestamp: an RFC 3339 date-time with offset, or a date meaning 00:00 UTC."""
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise Undecidable(f"{where}: date-time without an offset")
        return value
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
    if not isinstance(value, str):
        raise Undecidable(f"{where}: not a timestamp: {value!r}")
    text = value.strip()
    try:
        if len(text) == 10:
            d = date.fromisoformat(text)
            return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise Undecidable(f"{where}: unreadable timestamp {value!r}") from exc
    if parsed.tzinfo is None:
        raise Undecidable(f"{where}: date-time without an offset")
    return parsed


@dataclass(frozen=True)
class Assertion:
    """One immutable assertion read from a concept's frontmatter."""

    concept_id: str
    subject: str
    value: object
    valid_from: datetime
    recorded_at: datetime
    valid_until: datetime | None = None
    supersedes: tuple[str, ...] = field(default_factory=tuple)
    corrects: tuple[str, ...] = field(default_factory=tuple)


def read_frontmatter(path: Path) -> dict:
    """Return the YAML frontmatter mapping of an OKF concept file (OKF v0.3 §4)."""
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0] != "---":
        return {}
    end = lines.index("---", 1)
    data = yaml.safe_load("\n".join(lines[1:end])) or {}
    return data if isinstance(data, dict) else {}


def load_assertions(bundle: Path) -> list[Assertion]:
    """Read every concept that carries the extension; concepts without it are ignored, as OKF allows."""
    found = []
    for path in sorted(bundle.rglob("*.md")):
        if path.name in {"index.md", "log.md"}:
            continue
        ext = read_frontmatter(path).get(EXTENSION_KEY)
        if not isinstance(ext, dict):
            continue
        cid = path.stem
        until = ext.get("valid_until")
        found.append(Assertion(
            concept_id=cid,
            subject=str(ext["subject"]),
            value=ext.get("value"),
            valid_from=parse_timestamp(ext.get("valid_from"), f"{cid}.valid_from"),
            recorded_at=parse_timestamp(ext.get("recorded_at"), f"{cid}.recorded_at"),
            valid_until=parse_timestamp(until, f"{cid}.valid_until") if until is not None else None,
            supersedes=tuple(ext.get("supersedes") or ()),
            corrects=tuple(ext.get("corrects") or ()),
        ))
    return found


def resolve(assertions: list[Assertion], subject: str, valid_at: datetime, known_at: datetime) -> Assertion | None:
    """Pick the assertion that applied at valid_at, using only what was recorded by known_at."""
    known = [a for a in assertions if a.subject == subject and a.recorded_at <= known_at]
    corrected = {target for a in known for target in a.corrects}
    live = [a for a in known if a.concept_id not in corrected]

    def end_of(a: Assertion) -> datetime | None:
        """Applicability ends at valid_until or at the earliest valid_from of a live superseding assertion."""
        ends = [b.valid_from for b in live if a.concept_id in b.supersedes]
        if a.valid_until is not None:
            ends.append(a.valid_until)
        return min(ends) if ends else None

    in_force = [a for a in live if a.valid_from <= valid_at and (end_of(a) is None or valid_at < end_of(a))]
    if not in_force:
        return None
    in_force.sort(key=lambda a: (a.valid_from, a.recorded_at))
    return in_force[-1]


def answer(bundle: Path, subject: str, valid_at: str, known_at: str) -> str | None:
    """Return the winning concept id, None when nothing applies, or UNDECIDABLE when a time is unreadable."""
    try:
        chosen = resolve(load_assertions(bundle), subject,
                         parse_timestamp(valid_at, "valid_at"), parse_timestamp(known_at, "known_at"))
    except Undecidable:
        return UNDECIDABLE
    return chosen.concept_id if chosen else None


def main(argv: list[str]) -> int:
    """Command-line entry point."""
    if len(argv) != 4:
        print(__doc__.splitlines()[-1].strip(), file=sys.stderr)
        return 2
    bundle, valid_at, known_at = Path(argv[1]), argv[2], argv[3]
    print(json.dumps({"valid_at": valid_at, "known_at": known_at,
                      "answer": answer(bundle, "return-window", valid_at, known_at)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
