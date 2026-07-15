"""Blackbox-style TLS cert expiry exporter.

Connects to the edge's HTTPS listener like a real client would (no
cert-file access), pulls the leaf certificate actually being served,
and exposes its time-to-expiry as a Prometheus gauge. This is the
same technique tools like blackbox_exporter's TLS probe use — it
reports what's really on the wire, not what a config file claims.
"""
import datetime
import os
import socket
import ssl

from cryptography import x509
from fastapi import FastAPI, Response

app = FastAPI(title="edge-router-sim cert-exporter")

EDGE_HOST = os.environ.get("EDGE_TLS_HOST", "edge")
EDGE_PORT = int(os.environ.get("EDGE_TLS_PORT", "10443"))


def fetch_expiry_seconds() -> float | None:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    try:
        with socket.create_connection((EDGE_HOST, EDGE_PORT), timeout=5) as sock:
            with ctx.wrap_socket(sock, server_hostname=EDGE_HOST) as tls_sock:
                der = tls_sock.getpeercert(binary_form=True)
    except (OSError, ssl.SSLError):
        return None

    cert = x509.load_der_x509_certificate(der)
    not_after = cert.not_valid_after_utc
    return (not_after - datetime.datetime.now(datetime.timezone.utc)).total_seconds()


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.get("/metrics")
def metrics():
    expiry = fetch_expiry_seconds()
    lines = [
        "# HELP edge_tls_cert_expiry_seconds Seconds until the edge HTTPS listener's leaf cert expires (negative if already expired).",
        "# TYPE edge_tls_cert_expiry_seconds gauge",
    ]
    if expiry is not None:
        lines.append(f"edge_tls_cert_expiry_seconds {expiry}")
    lines.append(
        f"edge_tls_probe_success {'1' if expiry is not None else '0'}"
    )
    return Response("\n".join(lines) + "\n", media_type="text/plain")
