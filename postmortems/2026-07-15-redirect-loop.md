# Postmortem: Bad Routing Rule Caused a Redirect Loop

- **Date:** 2026-07-15
- **Severity:** Warning (would be Critical if the affected path carried real traffic)
- **Author:** ruthvikroczz (via chaos drill)
- **Status:** Final
- **Alert(s) fired:** `EdgeRedirectLoopSuspected`

## Summary

Injected a two-rule redirect pair (`/chaos-loop-a` → `/chaos-loop-b` →
`/chaos-loop-a`) into the live edge policy using `chaos.py bad-rule
inject`, then simulated a client stuck retrying the loop with
`chaos.py hammer /chaos-loop-a --rps 20 --duration 60`. The elevated
3xx rate crossed the alert threshold, Prometheus fired
`EdgeRedirectLoopSuspected`, Alertmanager routed it to the pager
service, and a real push notification landed on the on-call ntfy.sh
topic within seconds. Mitigated by restoring the pre-chaos rule set;
confirmed the fix went live with zero Envoy restarts.

## Timeline (UTC, 2026-07-15)

| Time | Event |
|------|-------|
| ~21:59:0x | `chaos.py bad-rule inject` run; redirect-loop rule pair written to `edge/rules/routes.yaml` |
| ~21:59:0x | Confirmed live via curl: `/chaos-loop-a` → 302 → `/chaos-loop-b` → 302 → `/chaos-loop-a` (capped-redirect curl hit `curl: (47)` after 10 hops, proving a genuine loop, not a slow chain) |
| ~21:59:0x | `chaos.py hammer /chaos-loop-a --rps 20 --duration 60` started, simulating a stuck client |
| 21:59:22.996 | 3xx rate crosses 5 req/s threshold (alert `for: 15s` window starts) |
| 21:59:37.996 | `EdgeRedirectLoopSuspected` transitions to firing in Prometheus |
| ~21:59:38 | Alertmanager receives the alert, routes to `pager-webhook` |
| ~21:59:43 | Pager receives `POST /alert` (200 OK), forwards to ntfy.sh |
| ~21:59:43 | Notification confirmed delivered on ntfy topic: `[FIRING] EdgeRedirectLoopSuspected` |
| ~22:00:0x | `chaos.py bad-rule restore` run — rules reverted from backup |
| ~22:00:0x | Confirmed `/chaos-loop-a` returns 404 again (no rule matches; passthrough to origin, which has no such route) — fix live with no Envoy restart |
| ~22:00:xx | Hammer process finished naturally (797 requests sent, 0 transport errors) |
| shortly after | 3xx rate drops below threshold; alert clears in Prometheus (`/api/v1/alerts` returns no active `EdgeRedirectLoopSuspected`) |

## Detection

Alert `EdgeRedirectLoopSuspected`:
```
sum(rate(envoy_http_downstream_rq_xx{envoy_http_conn_manager_prefix="edge_http", envoy_response_code_class="3"}[1m])) > 5
```
This is Envoy's own `edge_http` listener stats, scraped by Prometheus
every 5s from `/stats/prometheus` on the admin port — not a synthetic
metric. At time of firing this query was returning approximately the
hammer's drive rate (~20 req/s minus a small fraction absorbed by
other traffic), well above the 5 req/s threshold.

## Root cause

Two redirect rules were pushed whose `path_redirect` targets pointed
at each other's own `match.prefix`:
```yaml
- match: { prefix: "/chaos-loop-a" }
  redirect: { path_redirect: "/chaos-loop-b" }
- match: { prefix: "/chaos-loop-b" }
  redirect: { path_redirect: "/chaos-loop-a" }
```
Any client that follows redirects (browsers, most crawlers, `curl -L`)
never reaches a terminal response. Because this project's policy
delivery is a REST-polled xDS pipeline (policy-server → Envoy, 2s
`refresh_delay`), the bad rule went live in under 2 seconds with zero
Envoy restart and zero validation step — nothing in the pipeline
checks whether a new redirect rule's target is itself covered by
another redirect rule already in the table.

## Impact

Synthetic in this drill: only `/chaos-loop-a` and `/chaos-loop-b`
were affected; all other routes (verified separately) were
unaffected throughout, since the rules were inserted as two isolated
prefix matches rather than a change to the default passthrough. In a
production analogue, any real traffic to those paths — a crawler
requesting a URL that later got covered by this rule pair, or a
campaign link — would loop indefinitely, burning both client and
edge resources and never converting.

## Mitigation

1. `python3 chaos/chaos.py bad-rule restore` — restored
   `edge/rules/routes.yaml` from the pre-chaos backup taken
   automatically at inject time.
2. Verified the restore was live by curling `/chaos-loop-a` and
   getting 404 (no matching rule; falls through to origin, which
   correctly has no such endpoint) instead of another 302.
3. Confirmed the alert cleared in Prometheus once the hammer traffic
   stopped and the 3xx rate fell back under threshold.

## What went well

- Detection was fast: threshold crossed at 21:59:22, alert firing at
  21:59:37 (the configured 15s `for` window, essentially the minimum
  possible), notification delivered within ~5s of that.
- Mitigation required a single command and took effect in under 2s
  with no service restart — validates the REST-polled policy design
  from Phase 3 as a real operational advantage, not just a lab trick.
- Blast radius was fully contained to the two injected paths; nothing
  else on the route table was touched or affected.

## What went poorly

- No pre-push validation exists for the policy file — the bad rule
  pair was accepted and served with no warning. A human (or CI check)
  reviewing a redirect rule diff has no automated backstop today.
- The alert threshold (`> 5 req/s` sustained 15s) is a blunt instrument
  tuned to this project's low baseline traffic; it would need
  recalibration against real production traffic volume to avoid
  false positives on legitimate redirect-heavy launches.
- Alertmanager's default `resolve_timeout` (5m, unset explicitly in
  `observability/alertmanager/alertmanager.yml`) means the
  `[RESOLVED]` notification can lag well behind the metric actually
  clearing — worth setting explicitly for a tighter feedback loop.

## Action items

| Action | Owner | Status |
|--------|-------|--------|
| Add CI validation that simulates one redirect hop per new rule and rejects self-referential/cyclic pairs | on-call (future work) | Open |
| Set explicit `resolve_timeout` in `alertmanager.yml` (e.g. 1m) instead of relying on the 5m default | on-call (future work) | Open |
| Revisit the `EdgeRedirectLoopSuspected` threshold once real traffic baselines exist | on-call (future work) | Open |
