# Postmortem: Edge TLS Certificate Expiry

- **Date:** 2026-07-15
- **Severity:** Critical
- **Author:** ruthvikroczz (via chaos drill)
- **Status:** Final
- **Alert(s) fired:** `EdgeTlsCertExpired`

## Summary

Swapped the edge HTTPS listener's certificate for one that expired
two days prior (`chaos.py tls-expiry inject`), which required an
Envoy restart to take effect — the one scenario in this project where
the fix is not a hot reload. Confirmed real TLS validation failure
(`curl: certificate has expired`) against the live listener, watched
the `cert-exporter` blackbox probe report negative time-to-expiry,
watched `EdgeTlsCertExpired` fire and page, then restored a valid
cert (again via restart) and confirmed recovery.

## Timeline (UTC, 2026-07-15)

| Time | Event |
|------|-------|
| ~22:14:5x | Baseline: `https://localhost:10443/home` returns 200 (self-signed, valid) |
| ~22:14:5x | `chaos.py tls-expiry inject` — generated a cert with `not_valid_after` 2 days in the past, wrote it to `edge/envoy/certs/server.crt`, ran `docker compose restart edge` |
| ~22:14:5x | Confirmed via `openssl x509 -noout -dates`: `notAfter=Jul 13 22:14:41 2026 GMT` (2 days before this drill) |
| ~22:15:0x | `curl --cacert <the-expired-cert> https://localhost:10443/home` → `curl: (60) SSL certificate problem: certificate has expired` — exact, real TLS-layer rejection |
| ~22:15:0x | `edge_tls_cert_expiry_seconds` (cert-exporter) reads `-172821.96` (~2 days negative) |
| 22:14:57.996 | `EdgeTlsCertExpired` transitions to firing in Prometheus |
| ~22:15:03 | Notification confirmed delivered on ntfy: `[FIRING] EdgeTlsCertExpired` |
| ~22:16:0x | `chaos.py tls-expiry restore` — restored the valid cert, ran `docker compose restart edge` |
| ~22:16:0x | Confirmed recovery: HTTPS listener back to 200; `notAfter` back to a year out |
| shortly after | `EdgeTlsCertExpired` cleared |

## Detection

`observability/cert-exporter` connects to `edge:10443` over real TLS
(no cert-file access — it sees exactly what a client sees), extracts
the leaf cert's `not_valid_after`, and exposes
`edge_tls_cert_expiry_seconds` as a gauge. Alert:
```
edge_tls_cert_expiry_seconds < 0
```
This is a blackbox check, not a config-file check — it would also
catch a case where the file was rotated but the wrong cert ended up
mounted, since it reports what's actually being served.

## Root cause

Synthetic: a cert with `not_valid_after` set in the past was
deliberately generated and loaded. In a real incident, the underlying
cause is almost always "nobody rotated the cert before it expired" —
either no automation exists, or automation silently failed.

## Impact

None to real users (local drill, self-signed cert already required
`-k`/`--cacert` for any client to trust it). In a production analogue
with a CA-issued cert, this would be a hard outage for every client
that performs certificate validation — which is the default for
virtually every real HTTP client — while health checks or internal
tooling that skip validation would show green, delaying detection if
this exporter (or an equivalent) weren't in place.

## Mitigation

1. `python3 chaos/chaos.py tls-expiry restore` — restored the
   pre-chaos valid cert and key, restarted Envoy.
2. Confirmed via `curl -k` and `openssl x509 -noout -dates` that the
   live listener now presents a cert valid through mid-2027.
3. Confirmed `EdgeTlsCertExpired` cleared in Alertmanager.

## What went well

- The blackbox detection approach worked exactly as designed —
  because it probes the live listener rather than trusting a config
  file, it would have caught a "rotated the wrong file" mistake just
  as reliably as a fully-expired cert.
- The exact `curl` error (`certificate has expired`, isolated from
  the separate "self signed" trust error by supplying `--cacert`)
  gave an unambiguous, screenshot-able confirmation of the failure
  mode.

## What went poorly

- **This is the only one of the four chaos scenarios in this project
  whose mitigation requires a service restart.** Routing policy
  (Phase 3) hot-reloads via a REST-polled xDS control plane with zero
  Envoy restarts; TLS certs here are loaded once from a static file
  at bootstrap. That inconsistency is itself worth flagging: an
  on-call responder who's used to policy changes being instant could
  reasonably expect the same for a cert swap and be surprised it
  isn't.
- No `EdgeTlsCertExpiringSoon` (14-day warning) drill was run in this
  session — only the already-expired case was exercised for real.
  The warning-tier alert exists and is wired up, but hasn't itself
  been proven to fire; that's a gap in this postmortem's coverage,
  not in the pipeline (noted honestly rather than claimed as tested).

## Action items

| Action | Owner | Status |
|--------|-------|--------|
| Wire certs through Envoy's SDS (Secret Discovery Service) with a real delivery mechanism so cert rotation hot-reloads like routing policy does | on-call (future work) | Open |
| Run a dedicated drill for `EdgeTlsCertExpiringSoon` (inject a cert expiring in ~10 days) to actually prove that warning tier fires, not just the critical one | on-call (future work) | Open |
