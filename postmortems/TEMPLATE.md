# Postmortem: <title>

- **Date:**
- **Severity:**
- **Author:**
- **Status:** Draft / Final
- **Alert(s) fired:**

## Summary

One paragraph: what broke, how it was noticed, how long it lasted,
who/what was affected.

## Timeline (UTC)

| Time | Event |
|------|-------|
|      | Chaos scenario injected |
|      | Metric crosses alert threshold |
|      | Alert fires in Prometheus |
|      | Alertmanager routes to pager |
|      | Notification delivered |
|      | On-call acknowledges / begins triage |
|      | Root cause identified |
|      | Mitigation applied |
|      | Alert resolves |

## Detection

How the issue was actually detected (which alert, which dashboard
panel, what the raw signal looked like). Include the real PromQL
query and the value it returned at time of detection.

## Root cause

What was actually wrong, mechanistically — not just "bad config" but
which specific rule/field/condition caused the failure mode.

## Impact

What broke for whom, for how long, quantified from real metrics where
possible (request counts, error rate, duration).

## Mitigation

Exact steps taken to resolve, in the order they were taken.

## What went well

## What went poorly

## Action items

| Action | Owner | Status |
|--------|-------|--------|
|        |       |        |
