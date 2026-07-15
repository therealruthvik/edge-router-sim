# Runbook: Traffic Spike (Crawler / Campaign Flood)

## Symptoms

- Overall edge request rate climbs well above baseline, concentrated
  on one or a small number of paths.
- Origin latency may rise as a secondary effect if the spike pushes
  past origin capacity (watch `EdgeHighLatencyP95` alongside this).
- Grafana "Edge request rate by status class" panel shows a sustained
  step up, not the usual noise-level variation.

## Detection signal

- Alert: `EdgeTrafficSpike` (severity: warning)
- Fires when `sum(rate(envoy_http_downstream_rq_xx{envoy_http_conn_manager_prefix="edge_http"}[1m])) > 30`
  for 15s — total edge request rate across all status classes,
  independent of whether the requests are succeeding.
- Delivered via Alertmanager → pager → ntfy.sh.

## Diagnostic steps

1. Confirm the alert and check Grafana's "Origin request rate by
   handler" panel to see whether the spike is concentrated on one
   handler/path.
2. Identify the source: check `edge/rules/routes.yaml` for any
   recently-added redirect/campaign rule whose target is the hot
   path — a newly-launched campaign link is a common legitimate
   cause, not just abuse.
3. Distinguish legitimate launch traffic from a bad crawler/loop:
   - Legitimate: request rate correlates with a real marketing push,
     origin error rate stays flat, requests come from varied
     user-agents/IPs.
   - Abusive/bot: near-constant request rate with little variance,
     concentrated user-agent, sustained well past when a human
     campaign would taper.
4. Check whether this is actually a symptom of
   `EdgeRedirectLoopSuspected` instead (a stuck redirect loop also
   spikes request rate) — check the status-class breakdown; a loop
   skews heavily 3xx, a flood usually doesn't.

## Mitigation

- **Legitimate spike, origin coping:** no action needed beyond
  monitoring; consider this a capacity data point for the postmortem.
- **Legitimate spike, origin struggling:** scale the origin
  (out of scope for this single-instance demo, but this is where a
  real deployment would add replicas / autoscale) or add a rate limit
  at the edge for the hot path.
- **Abusive traffic:** add an Envoy rate-limit or a deny rule for the
  offending path/user-agent/IP range in `edge/rules/routes.yaml` —
  pushes live in ~2s via the policy-server hot-reload path (Phase 3),
  no Envoy restart needed.

## Reproduce locally

```
python3 chaos/chaos.py traffic-spike /promo/summer2026 --rps 100 --duration 60
```

## Prevention

- Track per-path request rate (not just aggregate) so a spike on a
  low-traffic path is visible even when it doesn't move the aggregate
  rate enough to breach `EdgeTrafficSpike`'s threshold.
- Consider a default rate limit on redirect/campaign rules at creation
  time, tightened after the initial launch window.
