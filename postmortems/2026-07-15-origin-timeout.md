# Postmortem: Origin Hang (Timeout, Not Down)

- **Date:** 2026-07-15
- **Severity:** Critical
- **Author:** ruthvikroczz (via chaos drill)
- **Status:** Final
- **Alert(s) fired:** `OriginDown`, `EdgeHighErrorRate`, `EdgeHighLatencyP95`

## Summary

Paused the origin container (`chaos.py origin-timeout hang`) — a
cgroup freeze that leaves TCP connections acceptable but nothing ever
responds, distinct from stopping the container outright. Confirmed a
single request to `/home` hangs for exactly the configured 3s route
timeout and returns `504`. Generated sustained load to trip alerting;
all three configured alerts fired simultaneously, including
`OriginDown` — which turned out to be a notable finding, since that
alert's `up{job="origin"} == 0` condition doesn't actually
distinguish a hang from a full outage.

## Timeline (UTC, 2026-07-15)

| Time | Event |
|------|-------|
| ~22:12:5x | Baseline: `/home` returns 200 in ~4ms |
| ~22:12:5x | `chaos.py origin-timeout hang` — origin container paused |
| ~22:12:5x | Single-request confirmation: `/home` returns `504` at exactly `time_total=3.006889s` |
| ~22:13:0x | `chaos.py hammer /home --rps 5 --duration 45` started to sustain load |
| 22:13:02.996 | `up{job="origin"}` scrape starts failing (Prometheus's own scrape to the paused container also times out) |
| 22:13:03 | `OriginDown` fires; ntfy delivery confirmed |
| 22:13:03 (same round) | `EdgeHighErrorRate` fires in the same alert round-trip |
| shortly after | `EdgeHighLatencyP95` fires (504s arrive only after the full 3s timeout, well above the 500ms threshold) |
| ~22:13:4x | Hammer finished: 21 requests attempted, 21 client-side transport errors (see below) |
| ~22:14:0x | `chaos.py origin-timeout resume` — origin unpaused |
| ~22:14:0x | Confirmed recovery: `/home` returns 200 in ~13ms |
| shortly after | All three alerts cleared |

## Detection

All three alerts fired off real metrics:
- `up{job="origin"} == 0` — Prometheus's scrape of `origin:8000/metrics` timed out against the paused container.
- `sum(rate(envoy_http_downstream_rq_xx{envoy_response_code_class="5"}[1m])) > 0` — the 504s from the edge's route timeout.
- `histogram_quantile(0.95, ...) > 500` (ms) — trivially true once responses take 3000ms.

## Root cause

Synthetic: `docker compose pause origin` freezes the container's
cgroup. New TCP connections still complete the handshake (the kernel
accepts into the listen backlog), but the frozen process never calls
`accept()`/handles the request, so the client just waits until
*something else* gives up — either the edge's configured route
timeout (3s) or, in this run, the client's own socket timeout, which
turned out to be shorter.

## Impact

None to real users (local drill). The interesting real-world impact
model: a genuinely hung origin doesn't fail fast — every in-flight
request holds a connection open for the full timeout window, which at
scale can exhaust connection pools and cause cascading slowdowns
elsewhere, not just isolated errors.

## Mitigation

1. `python3 chaos/chaos.py origin-timeout resume` — unpaused origin.
2. Confirmed `/home` back to 200 in ~13ms.
3. Confirmed all three alerts cleared.

## What went well

- The 3s route timeout (`edge/rules/routes.yaml`) did exactly what
  it's supposed to: bounded how long a hung origin could hold up a
  request, and produced a clean, diagnosable 504 rather than an
  indefinite hang.
- Recovery was immediate (single command, sub-second to confirm).

## What went poorly

- **`OriginDown` does not distinguish "hung" from "fully down."**
  Prometheus's scrape of `/metrics` timed out against the paused
  container exactly as it would against a stopped one. An on-call
  responder paged with `OriginDown` alone cannot tell which failure
  mode they're facing without checking `docker compose ps` (or the
  production equivalent) directly — this is now documented in
  `runbooks/origin-timeout.md`, but a smarter check (e.g. a
  synthetic request-completion probe distinct from a scrape) would
  close the gap properly instead of just documenting it.
- The `chaos.py hammer`'s client-side `urllib` timeout is 2s, shorter
  than the edge's configured 3s route timeout. During this drill that
  meant most in-flight requests hit a client-side socket timeout
  (`21/21 "transport errors"`) before Envoy ever got to return its
  own 504 — a layered-timeout mismatch that's realistic (it's exactly
  the kind of thing that causes confusing client-vs-server timeout
  attribution in real incidents) but wasn't intentional here.

## Action items

| Action | Owner | Status |
|--------|-------|--------|
| Add a synthetic-request-based liveness check distinct from the metrics scrape, so `OriginDown` can be split into "down" vs. "unresponsive" | on-call (future work) | Open |
| Align `chaos.py hammer`'s client timeout with the edge's configured route timeout (or make it configurable) so drill results aren't dominated by client-side timeouts | on-call (future work) | Open |
