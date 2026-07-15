import os

import httpx
from fastapi import FastAPI, Request

app = FastAPI(title="edge-router-sim pager")

WEBHOOK_URL = os.environ.get("ALERT_WEBHOOK_URL", "")

SEVERITY_TO_NTFY_PRIORITY = {
    "critical": "urgent",
    "warning": "high",
    "info": "default",
}
SEVERITY_TO_NTFY_TAG = {
    "critical": "rotating_light",
    "warning": "warning",
    "info": "information_source",
}


@app.get("/healthz")
def healthz():
    return {"status": "ok", "webhook_configured": bool(WEBHOOK_URL)}


@app.post("/alert")
async def alert(request: Request):
    """Alertmanager webhook receiver. Reformats each alert in the
    group and forwards it to the real notification channel configured
    via ALERT_WEBHOOK_URL (an ntfy.sh topic by default)."""
    payload = await request.json()
    forwarded = []

    if not WEBHOOK_URL:
        return {"forwarded": [], "error": "ALERT_WEBHOOK_URL not configured"}

    for a in payload.get("alerts", []):
        status = a.get("status", "unknown")
        labels = a.get("labels", {})
        annotations = a.get("annotations", {})
        alertname = labels.get("alertname", "UnknownAlert")
        severity = labels.get("severity", "info")
        summary = annotations.get("summary") or annotations.get("description") or "(no summary)"

        title = f"[{status.upper()}] {alertname}"
        message = f"{summary}\nseverity={severity}"
        if status == "resolved":
            message = f"RESOLVED: {summary}\nseverity={severity}"

        headers = {
            "Title": title,
            "Priority": SEVERITY_TO_NTFY_PRIORITY.get(severity, "default"),
            "Tags": SEVERITY_TO_NTFY_TAG.get(severity, "bell"),
        }

        async with httpx.AsyncClient() as client:
            resp = await client.post(WEBHOOK_URL, content=message.encode(), headers=headers, timeout=10)
        forwarded.append({"alertname": alertname, "status": status, "webhook_status": resp.status_code})

    return {"forwarded": forwarded}
