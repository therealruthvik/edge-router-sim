# Postmortem: Simulated Campaign Traffic Spike

- **Date:** 2026-07-15
- **Severity:** Warning
- **Author:** ruthvikroczz (via chaos drill)
- **Status:** Final
- **Alert(s) fired:** `EdgeTrafficSpike`

## Summary

Simulated a crawler/campaign flood against `/promo/summer2026` with
`chaos.py traffic-spike`. A first attempt at 50 req/s for 40s did
**not** trigger the alert — real achieved throughput came in under
threshold. A second attempt at 100 req/s for 60s sustained ~57 req/s
measured at the edge, crossed the 30 req/s threshold, and
`EdgeTrafficSpike` fired and paged within seconds. Included here
specifically because the first attempt's non-firing is itself a
useful finding.

## Timeline (UTC, 2026-07-15)

| Time | Event |
|------|-------|
| 22:10:5x | First attempt: `chaos.py traffic-spike /promo/summer2026 --rps 50 --duration 40` — sent 1299 requests, no alert fired |
| 22:11:2x | Second attempt: `--rps 100 --duration 60` started |
| ~22:11:33 | Measured edge request rate ~57 req/s (`sum(rate(envoy_http_downstream_rq_xx{...}[1m]))`) |
| 22:11:37.996 | `EdgeTrafficSpike` transitions to firing in Prometheus |
| ~22:11:43 | Notification confirmed delivered on ntfy: `[FIRING] EdgeTrafficSpike` |
| 22:12:2x | Hammer finished naturally: 3497 requests sent, 0 transport errors |
| shortly after | Alert cleared once rate dropped back under 30 req/s |

## Detection

```
sum(rate(envoy_http_downstream_rq_xx{envoy_http_conn_manager_prefix="edge_http"}[1m])) > 30
```
At firing time this query returned ~57, well above the 30 req/s
threshold, sustained for the required 15s.

## Root cause

N/A — this is a synthetic load-generation drill, not a real defect.
The interesting finding is operational, not architectural (see below).

## Impact

None to real users (synthetic traffic against a real campaign path in
a local dev stack). In a production analogue, sustained flood traffic
at this rate against a single path could exhaust origin capacity if
not paired with rate limiting.

## Mitigation

No mitigation needed beyond letting the drill traffic complete — this
was a detection exercise, not an active incident. In a real spike,
mitigation would follow `runbooks/traffic-spike.md`.

## What went well

- Once sustained above threshold, detection and paging were fast
  (~5s from firing to ntfy delivery), consistent with the other
  drills.

## What went poorly

- **The first attempt at 50 req/s / 40s never crossed the alert
  threshold**, even though the nominal rate (50/s) was well above 30.
  `chaos.py hammer`'s loop is synchronous and single-threaded — it
  sleeps `1/rps` *between* requests but doesn't account for the
  request's own latency, so actual achieved throughput is
  `1 / (request_latency + sleep_interval)`, not the nominal rps. At
  50 nominal rps this measured out to roughly 32 req/s actual over
  the run (1299 requests / ~40s), and evidently didn't sustain the
  required 15s continuously above 30. This is a real limitation of
  the chaos tool, not of the alerting pipeline — worth fixing before
  relying on `hammer`/`traffic-spike` for precise threshold testing.

## Action items

| Action | Owner | Status |
|--------|-------|--------|
| Make `chaos.py hammer` concurrent (e.g. a small thread/async pool) so nominal rps and actual rps track closely | on-call (future work) | Open |
| Document the achieved-vs-nominal rps gap in `chaos/chaos.py`'s help text so future users don't assume `--rps` is exact | on-call (future work) | Open |
