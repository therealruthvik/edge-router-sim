#!/usr/bin/env python3
"""edge-router-sim chaos injector.

Run from the repo root (or anywhere — paths are resolved relative to
this file) against a stack already brought up with `docker compose up
-d`. Each scenario is a subcommand; each has a matching runbook under
runbooks/.
"""
import argparse
import shutil
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
RULES_PATH = REPO_ROOT / "edge" / "rules" / "routes.yaml"
BACKUP_PATH = REPO_ROOT / "chaos" / ".routes.yaml.pre-chaos"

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


def load_rules() -> dict:
    return yaml.safe_load(RULES_PATH.read_text())


def write_rules(config: dict) -> None:
    RULES_PATH.write_text(yaml.dump(config, sort_keys=False))


def cmd_bad_rule_inject(args):
    if BACKUP_PATH.exists():
        print("A chaos backup already exists at", BACKUP_PATH)
        print("Run `chaos.py bad-rule restore` before injecting again.")
        sys.exit(1)
    shutil.copy(RULES_PATH, BACKUP_PATH)
    config = load_rules()
    vhost = config["virtual_hosts"][0]
    vhost["routes"] = REDIRECT_LOOP_RULES + vhost["routes"]
    write_rules(config)
    print("Injected redirect-loop rule pair: /chaos-loop-a <-> /chaos-loop-b")
    print("Previous rules backed up to", BACKUP_PATH)
    print("policy-server serves the change on its next poll (~2s) — no Envoy restart.")
    print()
    print("Simulate a stuck client:  python3 chaos/chaos.py hammer /chaos-loop-a --rps 20 --duration 60")
    print("Undo:                     python3 chaos/chaos.py bad-rule restore")


def cmd_bad_rule_restore(args):
    if not BACKUP_PATH.exists():
        print("No chaos backup found at", BACKUP_PATH, "— nothing to restore.")
        sys.exit(1)
    shutil.move(str(BACKUP_PATH), str(RULES_PATH))
    print("Restored edge/rules/routes.yaml from the pre-chaos backup.")
    print("policy-server serves the restored rules on its next poll (~2s).")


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

    hammer = sub.add_parser("hammer", help="generate synthetic request traffic against a path")
    hammer.add_argument("path", help="path to hit, e.g. /chaos-loop-a")
    hammer.add_argument("--rps", type=float, default=10)
    hammer.add_argument("--duration", type=float, default=30)
    hammer.set_defaults(func=cmd_hammer)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
