import hashlib
from pathlib import Path

import yaml
from fastapi import FastAPI, Request

app = FastAPI(title="edge-router-sim policy-server")

RULES_PATH = Path("/rules/routes.yaml")
ROUTE_CONFIG_TYPE = "type.googleapis.com/envoy.config.route.v3.RouteConfiguration"


def load_route_config() -> tuple[dict, str]:
    """Read the declarative rules file fresh off disk and compute a
    version_info from its content hash, so Envoy only applies a new
    config when the policy actually changed."""
    raw = RULES_PATH.read_bytes()
    version = hashlib.sha256(raw).hexdigest()[:12]
    route_config = yaml.safe_load(raw)
    return route_config, version


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.post("/v3/discovery:routes")
async def discovery_routes(request: Request):
    """Minimal xDS-over-REST endpoint. Envoy polls this on the
    interval configured by `refresh_delay` in envoy.yaml and applies
    the RouteConfiguration whenever version_info changes — that's the
    hot-reload path: edit edge/rules/routes.yaml, no Envoy restart."""
    route_config, version = load_route_config()
    return {
        "version_info": version,
        "type_url": ROUTE_CONFIG_TYPE,
        "resources": [
            {
                "@type": ROUTE_CONFIG_TYPE,
                **route_config,
            }
        ],
    }
