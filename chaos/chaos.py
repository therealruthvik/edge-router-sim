#!/usr/bin/env python3
"""edge-router-sim chaos injector.

Run from the repo root (or anywhere — paths are resolved relative to
this file) against a stack already brought up with `docker compose up
-d`. Each scenario is a subcommand; each has a matching runbook under
runbooks/.
"""
import argparse
import datetime
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import yaml
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

REPO_ROOT = Path(__file__).resolve().parent.parent
RULES_PATH = REPO_ROOT / "edge" / "rules" / "routes.yaml"
RULES_BACKUP_PATH = REPO_ROOT / "chaos" / ".routes.yaml.pre-chaos"

CERTS_DIR = REPO_ROOT / "edge" / "envoy" / "certs"
CERT_PATH = CERTS_DIR / "server.crt"
KEY_PATH = CERTS_DIR / "server.key"
CERT_BACKUP_PATH = REPO_ROOT / "chaos" / ".server.crt.pre-chaos"
KEY_BACKUP_PATH = REPO_ROOT / "chaos" / ".server.key.pre-chaos"

REDIRECT_LOOP_RULES = [
    {
        "match": {"prefix": "/chaos-loop-a"},
        "redirect": {"path_redirect": "/chaos-loop-b", "response_code": "FOUND"},
    },
    {
        "match": {"prefix": "/chaos-loop-b"},
        "redirect": {"path_redirect": "/chaos-loop-a", "response_code": "FOUND"},
    },
]


# ---------------------------------------------------------------- rules I/O

def load_rules() -> dict:
    return yaml.safe_load(RULES_PATH.read_text())


def write_rules(config: dict) -> None:
    RULES_PATH.write_text(yaml.dump(config, sort_keys=False))


# ---------------------------------------------------------------- scenario: bad-rule (redirect loop)

def cmd_bad_rule_inject(args):
    if RULES_BACKUP_PATH.exists():
        print("A chaos backup already exists at", RULES_BACKUP_PATH)
        print("Run `chaos.py bad-rule restore` before injecting again.")
        sys.exit(1)
    shutil.copy(RULES_PATH, RULES_BACKUP_PATH)
    config = load_rules()
    vhost = config["virtual_hosts"][0]
    vhost["routes"] = REDIRECT_LOOP_RULES + vhost["routes"]
    write_rules(config)
    print("Injected redirect-loop rule pair: /chaos-loop-a <-> /chaos-loop-b")
    print("Previous rules backed up to", RULES_BACKUP_PATH)
    print("policy-server serves the change on its next poll (~2s) — no Envoy restart.")
    print()
    print("Simulate a stuck client:  python3 chaos/chaos.py hammer /chaos-loop-a --rps 20 --duration 60")
    print("Undo:                     python3 chaos/chaos.py bad-rule restore")


def cmd_bad_rule_restore(args):
    if not RULES_BACKUP_PATH.exists():
        print("No chaos backup found at", RULES_BACKUP_PATH, "— nothing to restore.")
        sys.exit(1)
    shutil.move(str(RULES_BACKUP_PATH), str(RULES_PATH))
    print("Restored edge/rules/routes.yaml from the pre-chaos backup.")
    print("policy-server serves the restored rules on its next poll (~2s).")


# ---------------------------------------------------------------- scenario: origin-timeout

def run_compose(*args: str) -> None:
    subprocess.run(["docker", "compose", *args], cwd=REPO_ROOT, check=True)


def cmd_origin_timeout_hang(args):
    print("Pausing the origin container (cgroup freeze — TCP connections still")
    print("accept, but nothing ever responds, mimicking a hung backend)...")
    run_compose("pause", "origin")
    print("origin is paused. The edge route's 3s timeout (edge/rules/routes.yaml)")
    print("will start returning 504s to new requests against passthrough paths.")
    print()
    print("Resume: python3 chaos/chaos.py origin-timeout resume")


def cmd_origin_timeout_resume(args):
    run_compose("unpause", "origin")
    print("origin unpaused — resuming normal responses.")


# ---------------------------------------------------------------- scenario: traffic-spike

def cmd_traffic_spike(args):
    print(f"Simulating a traffic spike against {args.path} ...")
    cmd_hammer(args)


# ---------------------------------------------------------------- scenario: tls-expiry

def _generate_cert(not_before: datetime.datetime, not_after: datetime.datetime) -> tuple[bytes, bytes]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, "edge-router-sim.local"),
    ])
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(not_before)
        .not_valid_after(not_after)
        .add_extension(
            x509.SubjectAlternativeName([x509.DNSName("edge-router-sim.local"), x509.DNSName("edge")]),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    cert_pem = cert.public_bytes(serialization.Encoding.PEM)
    key_pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.TraditionalOpenSSL,
        encryption_algorithm=serialization.NoEncryption(),
    )
    return cert_pem, key_pem


def cmd_tls_setup(args):
    CERTS_DIR.mkdir(parents=True, exist_ok=True)
    if CERT_PATH.exists() and KEY_PATH.exists() and not args.force:
        print(f"{CERT_PATH} already exists — leaving it in place (use --force to regenerate).")
        return
    now = datetime.datetime.now(datetime.timezone.utc)
    cert_pem, key_pem = _generate_cert(now - datetime.timedelta(days=1), now + datetime.timedelta(days=365))
    CERT_PATH.write_bytes(cert_pem)
    KEY_PATH.write_bytes(key_pem)
    print(f"Generated a valid self-signed cert (365d) at {CERT_PATH}")
    print("Run `docker compose up -d` (or restart edge) to load it.")


def cmd_tls_expiry_inject(args):
    if CERT_BACKUP_PATH.exists():
        print("A chaos cert backup already exists — run `chaos.py tls-expiry restore` first.")
        sys.exit(1)
    if not CERT_PATH.exists():
        print(f"No cert at {CERT_PATH} yet — run `chaos.py tls-expiry setup` first.")
        sys.exit(1)
    shutil.copy(CERT_PATH, CERT_BACKUP_PATH)
    shutil.copy(KEY_PATH, KEY_BACKUP_PATH)

    now = datetime.datetime.now(datetime.timezone.utc)
    # Expired 2 days ago, was only ever valid for a single day — a
    # cert that should never have been pushed this close to expiry.
    cert_pem, key_pem = _generate_cert(now - datetime.timedelta(days=3), now - datetime.timedelta(days=2))
    CERT_PATH.write_bytes(cert_pem)
    KEY_PATH.write_bytes(key_pem)
    print("Wrote an already-expired cert (expired 2 days ago) to", CERT_PATH)
    print()
    print("Unlike routing policy, the edge HTTPS listener loads its cert once at")
    print("Envoy startup (static filename reference — no SDS control plane wired")
    print("up yet). Applying this requires a restart:")
    print()
    run_compose("restart", "edge")
    print("edge restarted with the expired cert.")
    print()
    print("Undo: python3 chaos/chaos.py tls-expiry restore")


def cmd_tls_expiry_restore(args):
    if not CERT_BACKUP_PATH.exists():
        print("No chaos cert backup found — nothing to restore.")
        sys.exit(1)
    shutil.move(str(CERT_BACKUP_PATH), str(CERT_PATH))
    shutil.move(str(KEY_BACKUP_PATH), str(KEY_PATH))
    run_compose("restart", "edge")
    print("Restored the valid cert and restarted edge.")


# ---------------------------------------------------------------- generic traffic generator

def cmd_hammer(args):
    url = f"http://localhost:10000{args.path}"
    print(f"Hammering {url} at ~{args.rps} req/s for {args.duration}s ...")
    interval = 1.0 / args.rps
    end = time.time() + args.duration
    count, errors = 0, 0
    while time.time() < end:
        try:
            urllib.request.urlopen(url, timeout=2)
        except urllib.error.HTTPError:
            pass
        except Exception:
            errors += 1
        count += 1
        time.sleep(interval)
    print(f"Sent {count} requests to {args.path} ({errors} transport errors).")


def main():
    parser = argparse.ArgumentParser(description="edge-router-sim chaos injector")
    sub = parser.add_subparsers(dest="command", required=True)

    bad_rule = sub.add_parser("bad-rule", help="push a broken routing rule (redirect loop)")
    bad_rule_sub = bad_rule.add_subparsers(dest="action", required=True)
    bad_rule_sub.add_parser("inject", help="inject the redirect-loop rule pair").set_defaults(func=cmd_bad_rule_inject)
    bad_rule_sub.add_parser("restore", help="revert to the pre-chaos rule set").set_defaults(func=cmd_bad_rule_restore)

    origin_timeout = sub.add_parser("origin-timeout", help="hang the origin container (cgroup pause)")
    origin_timeout_sub = origin_timeout.add_subparsers(dest="action", required=True)
    origin_timeout_sub.add_parser("hang", help="pause origin so it accepts but never responds").set_defaults(func=cmd_origin_timeout_hang)
    origin_timeout_sub.add_parser("resume", help="unpause origin").set_defaults(func=cmd_origin_timeout_resume)

    tls_expiry = sub.add_parser("tls-expiry", help="TLS cert expiry on the edge HTTPS listener")
    tls_expiry_sub = tls_expiry.add_subparsers(dest="action", required=True)
    tls_setup = tls_expiry_sub.add_parser("setup", help="generate an initial valid cert (idempotent)")
    tls_setup.add_argument("--force", action="store_true", help="regenerate even if a cert already exists")
    tls_setup.set_defaults(func=cmd_tls_setup)
    tls_expiry_sub.add_parser("inject", help="swap in an already-expired cert and restart edge").set_defaults(func=cmd_tls_expiry_inject)
    tls_expiry_sub.add_parser("restore", help="restore the valid cert and restart edge").set_defaults(func=cmd_tls_expiry_restore)

    hammer = sub.add_parser("hammer", help="generate synthetic request traffic against a path")
    hammer.add_argument("path", help="path to hit, e.g. /chaos-loop-a")
    hammer.add_argument("--rps", type=float, default=10)
    hammer.add_argument("--duration", type=float, default=30)
    hammer.set_defaults(func=cmd_hammer)

    traffic_spike = sub.add_parser("traffic-spike", help="flood a path to simulate a crawler/campaign spike")
    traffic_spike.add_argument("path", nargs="?", default="/promo/summer2026")
    traffic_spike.add_argument("--rps", type=float, default=50)
    traffic_spike.add_argument("--duration", type=float, default=45)
    traffic_spike.set_defaults(func=cmd_traffic_spike)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
