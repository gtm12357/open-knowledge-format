---
type: Policy
title: Return window, 14 days (corrected start)
description: Retroactive correction. The 14-day window actually applied from 2026-02-15, not 2026-03-01.
x-denovo-assertion:
  subject: return-window
  value: 14 days
  valid_from: "2026-02-15"
  recorded_at: "2026-04-02T09:00:00Z"
  supersedes: [return-window-a]
  corrects: [return-window-b]
---

Correction: the 14-day return window applied from 2026-02-15. The record of 2026-03-05 gave 2026-03-01.
This assertion replaces that one for every query made with knowledge from 2026-04-02 onward. The earlier
record is not edited, so a query as known before 2026-04-02 still gets the earlier answer.
