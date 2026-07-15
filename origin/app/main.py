from datetime import datetime, timezone

from fastapi import FastAPI, Request
from prometheus_fastapi_instrumentator import Instrumentator

app = FastAPI(title="edge-router-sim origin")
Instrumentator().instrument(app).expose(app, endpoint="/metrics")

ARTICLES = {
    "1": "How Anycast Routing Keeps CDN Edges Close to Users",
    "2": "A Field Guide to Redirect Loops and How to Kill Them",
    "3": "Postmortem Culture: Blameless Doesn't Mean Toothless",
}

CAMPAIGNS = {
    "summer2026": "Summer 2026 Launch Promo",
    "blackfriday": "Black Friday Mega Sale",
}


def page(title: str, **extra) -> dict:
    return {
        "title": title,
        "served_by": "origin",
        "served_at": datetime.now(timezone.utc).isoformat(),
        **extra,
    }


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.get("/")
def index():
    return page(
        "edge-router-sim origin index",
        routes=[
            "/home",
            "/us/home",
            "/eu/home",
            "/mobile/home",
            "/desktop/home",
            "/v2/articles/{article_id}",
            "/beta/home",
            "/promo/{campaign_id}",
        ],
    )


@app.get("/home")
def home():
    return page("Default Home", region="unset", device="unset")


@app.get("/us/home")
def home_us():
    return page("US Home", region="us", currency="USD")


@app.get("/eu/home")
def home_eu():
    return page("EU Home", region="eu", currency="EUR")


@app.get("/mobile/home")
def home_mobile():
    return page("Mobile Home", device="mobile", layout="single-column")


@app.get("/desktop/home")
def home_desktop():
    return page("Desktop Home", device="desktop", layout="multi-column")


# NOTE: no /legacy/articles/{id} handler on purpose. Edge is expected to
# regex-rewrite /legacy/articles/{id} -> /v2/articles/{id} before it ever
# reaches origin, so a request that lands here unrewritten should 404.
@app.get("/v2/articles/{article_id}")
def article(article_id: str):
    title = ARTICLES.get(article_id)
    if title is None:
        return page("Article Not Found", article_id=article_id, found=False)
    return page(title, article_id=article_id, found=True, body=f"Full text of article {article_id}.")


@app.get("/beta/home")
def beta_home():
    return page("Beta Home", cohort="beta")


@app.get("/promo/{campaign_id}")
def promo(campaign_id: str):
    name = CAMPAIGNS.get(campaign_id)
    return page(
        name or "Unknown Campaign",
        campaign_id=campaign_id,
        active=name is not None,
    )


@app.get("/echo")
def echo(request: Request):
    return {
        "path": request.url.path,
        "query_params": dict(request.query_params),
        "headers": dict(request.headers),
    }
