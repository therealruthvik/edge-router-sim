# Runbook: Origin Timeout (Hung Backend)

## Symptoms

- Requests to passthrough paths (anything not redirected/rewritten,
  e.g. `/home`, `/v2/articles/{id}`) take exactly the configured
  route timeout (3s) and then return `504 Gateway Timeout`.
- Distinct from a fully-down origin (`OriginDown` /
  connection-refused): TCP connections still succeed — the origin's
  listen backlog is accepting them — but nothing ever responds. This
  is what a deadlocked worker, an exhausted thread pool, or a stuck
  downstream dependency looks like from the edge's point of view.

## Detection signal

In practice, pausing the origin container fires **three** alerts
simultaneously, not one:

- `OriginDown` (critical) — Prometheus's own scrape of
  `origin:8000/metrics` also hangs against a paused container and
  times out, so `up{job="origin"}` goes to 0 just as it would for a
  fully stopped container. **This means `OriginDown` alone does not
  distinguish "hung" from "down"** — that differentiation has to
  happen in diagnostics (below), not at the alerting layer.
- `EdgeHighErrorRate` (critical) — 504s from the edge's route timeout
  are 5xx.
- `EdgeHighLatencyP95` (warning) — 504s only arrive after the full 3s
  route timeout, which is well above the 500ms threshold.

All three were confirmed to fire and page in the same drill run.

## Diagnostic steps

1. Confirm elevated 5xx and check whether latency is pinned near
   exactly the configured route timeout (3s) — a flat line at the
   timeout value, rather than a distribution, is the signature of
   "upstream never responds" as opposed to "upstream is just slow."
   ```
   curl -sS -o /dev/null -w "%{http_code} %{time_total}s\n" http://localhost:10000/home
   ```
2. Check the origin container's actual state — this, not the alert
   set, is what actually distinguishes "hung" from "fully down":
   ```
   docker compose ps origin
   ```
   A paused-but-hung container shows `Up ... (Paused)`; a truly dead
   one shows `Exited`. Both fire `OriginDown` identically, since
   Prometheus's scrape times out against either.
3. Check origin logs for the last request it actually completed —
   a hang usually has a clear "last successful request" boundary,
   where a crash usually has a stack trace or an OOM kill message.

## Mitigation

1. Restart (or in this project's chaos drill, unpause) the origin:
   ```
   python3 chaos/chaos.py origin-timeout resume
   ```
   In production this is whatever restarts/replaces the hung backend
   process — a supervisor restart, a Kubernetes liveness-probe kill,
   or manual intervention if neither is wired up.
2. Confirm recovery:
   ```
   curl -sS -o /dev/null -w "%{http_code} %{time_total}s\n" http://localhost:10000/home
   ```
   Expect `200` in low-single-digit milliseconds, not 3s.
3. Confirm `EdgeHighErrorRate` clears in Alertmanager.

## Reproduce locally

```
python3 chaos/chaos.py origin-timeout hang
curl -o /dev/null -w "%{http_code} %{time_total}s\n" http://localhost:10000/home   # 504 after ~3s
python3 chaos/chaos.py hammer /home --rps 5 --duration 45   # sustain traffic to trip the alert
python3 chaos/chaos.py origin-timeout resume
```

## Prevention

- A liveness probe that fails (and triggers a restart) when the
  origin stops completing *application* requests within N seconds —
  confirmed in this drill that the metrics-scrape-based `up` check
  fires identically for "hung" and "fully down," so it can't be
  relied on alone to tell an on-call responder which failure mode
  they're dealing with.
- Add a dedicated origin-side timeout/circuit-breaker so a hang
  upstream of the origin (e.g. a stuck DB query) fails fast instead of
  holding connections open until the edge's own timeout fires.
