# Runbook: Edge TLS Certificate Expiry

## Symptoms

- Clients that validate certificates (browsers, most HTTP clients by
  default) fail to connect to the edge's HTTPS listener (port 10443
  in this project) with a certificate-expiry error, e.g.
  `curl: (60) SSL certificate problem: certificate has expired`.
- Clients that skip validation (`curl -k`, internal health checks
  configured without verification) continue to work — which is
  exactly why this can go unnoticed until real user traffic breaks.

## Detection signal

- `edge_tls_cert_expiry_seconds`, exported by
  `observability/cert-exporter`, a small blackbox-style probe that
  opens a real TLS connection to `edge:10443` (like an actual client
  would — no access to the cert file) and reports the leaf cert's
  time-to-expiry. Negative once expired.
- Alert: `EdgeTlsCertExpired` (critical) —
  `edge_tls_cert_expiry_seconds < 0` for 15s.
- Alert: `EdgeTlsCertExpiringSoon` (warning) — under 14 days
  remaining; gives lead time to rotate before `EdgeTlsCertExpired`
  ever fires, in a real (non-drill) scenario.

## Diagnostic steps

1. Confirm via the metric or by hitting the listener directly:
   ```
   curl -v https://localhost:10443/home 2>&1 | grep -i expire
   ```
2. Get the exact dates on the cert actually being served (not just
   the file on disk — confirm they match, in case of a stale mount):
   ```
   echo | openssl s_client -connect localhost:10443 -servername edge-router-sim.local 2>/dev/null | openssl x509 -noout -dates
   ```
3. Check `edge/envoy/certs/server.crt` — in this project the cert is
   a static file loaded at Envoy startup
   (`edge/envoy/envoy.yaml`'s `edge_https_listener`), so confirm
   whether the *file* has already been rotated but Envoy hasn't been
   restarted to pick it up (a different failure mode from "nobody
   rotated the cert at all").

## Mitigation

1. Generate/obtain a valid cert and place it at
   `edge/envoy/certs/server.crt` + `server.key`.
2. Restart Envoy to load it — **this scenario, unlike routing policy,
   does not hot-reload**:
   ```
   docker compose restart edge
   ```
   or, using the chaos tooling's own backup:
   ```
   python3 chaos/chaos.py tls-expiry restore
   ```
3. Confirm via `openssl s_client` (step 2 above) that the live dates
   are now valid, and that `edge_tls_cert_expiry_seconds` has gone
   positive again.

## Reproduce locally

```
python3 chaos/chaos.py tls-expiry setup     # one-time: generates an initial valid cert
python3 chaos/chaos.py tls-expiry inject    # swaps in an expired cert, restarts edge
curl -v https://localhost:10443/home        # certificate has expired
python3 chaos/chaos.py tls-expiry restore   # restores the valid cert, restarts edge
```

## Prevention / gap noted in this project

- This is the one chaos scenario in this project whose fix requires a
  restart rather than a hot reload — routing policy (Phase 3) hot-
  reloads via a REST-polled xDS control plane; certs here are loaded
  once from a static file at Envoy bootstrap. Closing that gap would
  mean wiring certs through SDS (Secret Discovery Service) with a
  real delivery mechanism, which is future work, not yet implemented
  here.
- In production, this entire class of incident should be prevented
  by automated rotation (e.g. cert-manager, ACME) well before
  `EdgeTlsCertExpiringSoon`'s 14-day warning would ever fire for
  real.
