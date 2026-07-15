"""Integration tests against the live edge layer.

Requires the stack to be running: `docker compose up -d --build`.
These hit real HTTP against localhost:10000 — nothing here is mocked.
"""
import requests

BASE = "http://localhost:10000"


def get(path, **kwargs):
    kwargs.setdefault("allow_redirects", False)
    kwargs.setdefault("timeout", 5)
    return requests.get(f"{BASE}{path}", **kwargs)


def test_healthz_passthrough():
    resp = get("/healthz")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_home_default_passthrough_no_signals():
    resp = get("/home")
    assert resp.status_code == 200
    body = resp.json()
    assert body["region"] == "unset"
    assert body["device"] == "unset"


def test_geo_redirect_us():
    resp = get("/home", headers={"X-Geo-Country": "US"})
    assert resp.status_code == 302
    assert resp.headers["location"].endswith("/us/home")


def test_geo_redirect_eu():
    resp = get("/home", headers={"X-Geo-Country": "DE"})
    assert resp.status_code == 302
    assert resp.headers["location"].endswith("/eu/home")


def test_geo_redirect_unmatched_country_falls_through():
    resp = get("/home", headers={"X-Geo-Country": "JP"})
    assert resp.status_code == 200
    assert resp.json()["region"] == "unset"


def test_device_redirect_mobile():
    resp = get("/home", headers={"User-Agent": "Mozilla/5.0 (iPhone) Mobile/15E148"})
    assert resp.status_code == 302
    assert resp.headers["location"].endswith("/mobile/home")


def test_device_redirect_desktop():
    resp = get("/home", headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"})
    assert resp.status_code == 302
    assert resp.headers["location"].endswith("/desktop/home")


def test_regex_rewrite_legacy_to_v2_transparent():
    resp = get("/legacy/articles/1")
    assert resp.status_code == 200  # not a redirect -- transparent rewrite
    body = resp.json()
    assert body["article_id"] == "1"
    assert body["found"] is True
    assert body["served_by"] == "origin"


def test_regex_rewrite_unknown_article_id_still_200():
    resp = get("/legacy/articles/999")
    assert resp.status_code == 200
    assert resp.json()["found"] is False


def test_regex_rewrite_requires_numeric_id():
    # "abc" doesn't match the rewrite regex, falls through to default
    # passthrough, hits origin directly at a path it doesn't serve.
    resp = get("/legacy/articles/abc")
    assert resp.status_code == 404


def test_legacy_path_is_rewritten_not_redirected():
    # Forward Rewrite is transparent: the client's URL never changes
    # (no 3xx), unlike the redirect-based rules above. Origin itself
    # has no /legacy/articles/{id} handler at all (see origin/app/main.py)
    # -- a 200 here is only possible because Envoy rewrote the path
    # before proxying, confirmed by the envoy server header.
    resp = requests.get("http://localhost:10000/legacy/articles/1", timeout=5)
    assert resp.status_code == 200
    assert resp.url.endswith("/legacy/articles/1")  # client-visible URL unchanged
    assert resp.headers.get("server") == "envoy"


def test_query_string_beta_redirect():
    resp = get("/home", params={"beta": "true"})
    assert resp.status_code == 302
    assert "/beta/home" in resp.headers["location"]


def test_query_string_beta_false_falls_through():
    resp = get("/home", params={"beta": "false"})
    assert resp.status_code == 200


def test_query_string_campaign_summer():
    resp = get("/promo", params={"campaign": "summer2026"})
    assert resp.status_code == 302
    assert "/promo/summer2026" in resp.headers["location"]


def test_query_string_campaign_blackfriday():
    resp = get("/promo", params={"campaign": "blackfriday"})
    assert resp.status_code == 302
    assert "/promo/blackfriday" in resp.headers["location"]


def test_query_string_unknown_campaign_falls_through_to_origin_404():
    resp = get("/promo", params={"campaign": "does-not-exist"})
    assert resp.status_code == 404


def test_redirect_targets_resolve_to_real_content():
    # Follow one redirect end-to-end to prove the target actually exists.
    resp = requests.get(f"{BASE}/home", headers={"X-Geo-Country": "US"}, timeout=5)
    assert resp.status_code == 200
    assert resp.json()["region"] == "us"
