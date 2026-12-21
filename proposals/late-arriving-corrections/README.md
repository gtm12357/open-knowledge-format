# Late-arriving corrections in OKF: applicability time vs. knowledge time

**Author:** Gennaro T. Maida, MS ([ORCID 0009-0000-3065-2550](https://orcid.org/0009-0000-3065-2550)), individual contributor
**Date:** 2026-12-21 · **Targets:** [OKF v0.3](https://github.com/open-knowledge-format/open-knowledge-format/blob/main/SPEC.md) · **Status:** proposal fixture, not a spec change
**Prior work:** comments on the previous repository, [#24](https://github.com/GoogleCloudPlatform/open-knowledge-format/issues/24#issuecomment-6067016028) and [#28](https://github.com/GoogleCloudPlatform/open-knowledge-format/issues/28#issuecomment-6067019969) (2026-10-08); on the same day, on this fork, [388fcfc](https://github.com/gtm12357/open-knowledge-format/commit/388fcfcc21f6afd96a498c5093b351ff451a81b6) implemented the rule v0.3 §5.5 now sets: an unparseable `stale_after` is never treated as fresh.

## The gap

OKF v0.3 records where knowledge came from (`sources`), how far to trust it (`generated`, `verified`), and whether it is current (`status`, `superseded_by`, `stale_after`). It has no way to say **when an assertion applied in the world** separately from **when the bundle learned it**.

That difference decides the answer whenever a correction arrives late.

## The case: three immutable records

| Record | Recorded | Says |
|---|---|---|
| A | 2026-01-10 | Return window is 30 days, from 2026-01-01 |
| B | 2026-03-05 | 14 days, from 2026-03-01; supersedes A |
| C | 2026-04-02 | Correction: the 14 days applied from **2026-02-15**; corrects B |

**What applied on 2026-02-20?**

- **As known on 2026-03-20:** 30 days (A). C did not exist yet, and B said March 1.
- **As known on 2026-04-03:** 14 days (C).

Both answers are correct. Rewriting B's start date in place makes today's answer right but destroys the March 20 answer. `test_rewriting_in_place_loses_history` shows exactly that.

## What this fixture does

- **`bundle/`:** a conforming OKF v0.3 bundle. Each concept carries an `x-denovo-assertion` mapping with `valid_from`, optional `valid_until`, an immutable `recorded_at`, `supersedes` and `corrects`. v0.3 §4.1 reserves `x-` keys for exactly this kind of extension, so a plain v0.3 consumer reads three ordinary concepts.
- **`resolve.py`:** about 150 lines of Python (PyYAML only) that answer `(valid_at, known_at)`:
  1. keep the assertions recorded by `known_at`;
  2. drop the ones a kept assertion corrects;
  3. end each assertion's applicability where a kept assertion supersedes it;
  4. return the assertion in force at `valid_at`.
- **`expected.json` and `tests/`:** 13 tests, each of which passes. They cover:
  - seven expected answers
  - the in-place rewrite that loses history
  - a copy with no git history that gives the same answers, so the meaning travels with the files
  - an unreadable or offset-less timestamp, which returns **UNDECIDABLE** and never a guess (the rule v0.3 §5.5 sets for `stale_after`)
  - plain v0.3 conformance

  Breaking the resolver (ignoring `recorded_at`, or ignoring `corrects`) fails the suite.

```bash
pip install pyyaml pytest
pytest -q tests
python resolve.py bundle 2026-02-20 2026-03-20T00:00:00Z   # return-window-a
python resolve.py bundle 2026-02-20 2026-04-03T00:00:00Z   # return-window-c
```

## Relation to v0.3

- **`superseded_by` (§5.4)** is a lifecycle pointer on a deprecated concept: "use this one now." Here, supersession is forward-only (the newer record names the older one), dated, and evaluated per query. A superseded assertion stays `stable`, because it is still the right answer for its own period.
- **`generated.at`** is the content's last meaningful change. It moves when a file is edited, so it can't serve as the immutable recording time.
- **`stale_after`** is about when to re-check content. It is not validity.

## Questions for maintainers

1. Is applicability (valid) time in OKF's scope, or producer-defined?
2. Should OKF expose an immutable recording time, or is repository history meant to be the answer? (This fixture works without any.)
3. Is `(valid_at, known_at)` the right consumer question, rather than a single "as of"?
4. Should a late correction always add a record rather than rewrite one?
5. Should typed relations (`supersedes`, `corrects`, and later `amends`, `refines`, `retires`) reuse a general relationship carrier if one is adopted?

The field names here are placeholders under an `x-` prefix, so the behavior can be tested before anyone commits to syntax.

**Licence:** Apache-2.0, the same as the OKF repository, so the fixture can be adopted as is. Fixture text is synthetic.
