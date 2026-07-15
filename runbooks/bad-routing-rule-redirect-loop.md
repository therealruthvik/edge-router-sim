# Runbook: Bad Routing Rule — Redirect Loop

## Symptoms

- Users/crawlers hitting a specific path never resolve; browsers show
  "too many redirects."
- Elevated request volume at the edge with no corresponding increase
  in real traffic — clients are retrying the same redirect chain.
- Grafana "Edge redirect/rewrite hit rate (3xx)" panel spikes.

## Detection signal

- Alert: `EdgeRedirectLoopSuspected` (severity: warning)
- Fires when `sum(rate(envoy_http_downstream_rq_xx{envoy_http_conn_manager_prefix="edge_http", envoy_response_code_class="3"}[1m])) > 5`
  for 15s — sustained 3xx rate well above normal baseline traffic.
- Delivered via Alertmanager → pager → ntfy.sh.

## Diagnostic steps

1. Confirm the alert and note which path is involved (Grafana or
   `curl -sS http://localhost:9090/api/v1/alerts`).
2. Reproduce with a capped redirect follow to confirm it's a genuine
   loop and not a single legitimate redirect:
   ```
   curl -sSI -L --max-redirs 10 -w "redirects followed: %{num_redirects}\n" \
     -o /dev/null http://localhost:10000/<suspect-path>
   ```
   `curl: (47) Maximum (10) redirects followed` with
   `num_redirects: 10` confirms a loop rather than a slow chain.
3. Inspect the live policy: `cat edge/rules/routes.yaml` and look for
   two (or more) redirect rules whose `path_redirect` targets point
   back into each other's match prefix.
4. Cross-check against git history / the last known-good version of
   `edge/rules/routes.yaml` to identify what changed and who/what
   pushed it.

## Mitigation

1. Revert the rule file to the last known-good version. If using
   `chaos.py` to reproduce this locally:
   ```
   python3 chaos/chaos.py bad-rule restore
   ```
   In production this is: revert the policy commit / redeploy the
   last good policy version through whatever pushes to
   `edge/rules/routes.yaml` (in this project, the policy-server reads
   the file directly — a `git revert` + redeploy of that file is
   sufficient).
2. Confirm the fix went live without an Envoy restart — the
   policy-server polls and hot-reloads on a 2s interval
   (`refresh_delay` in `edge/envoy/envoy.yaml`). Re-run the capped
   curl from step 2 above; it should now return the real target
   (200/404, not another redirect).
3. Confirm the alert clears in Alertmanager
   (`curl -sS http://localhost:9093/api/v2/alerts` returns `[]`) and
   that a `[RESOLVED]` notification lands on the pager channel.

## Root cause categories seen in practice

- Two redirect rules added in the same change whose targets were
  swapped or miscopied (this project's synthetic case).
- A redirect rule added without checking whether the destination path
  is itself covered by an earlier, broader redirect rule already in
  the route table — first-match-wins semantics make ordering load-bearing.

## Prevention

- Any change to `edge/rules/routes.yaml` should be validated in CI by
  fetching the current policy and simulating one hop from every new
  redirect's target — reject the change if the target matches another
  redirect rule pointing back at (or through) the origin path.
- Keep the `EdgeRedirectLoopSuspected` alert's threshold tuned to real
  baseline 3xx traffic so it doesn't false-positive during legitimate
  redirect-heavy launches (e.g. a campaign with many query-string
  rules).
