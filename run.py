#!/usr/bin/env python3
"""Run El Coquí Avisador agent (naive vs fixed) and save run evidence.

Usage:
    python run.py                 # both modes, writes runs/*.json + demo
    python run.py --mode fixed    # one mode
    SENTRY_DSN=https://... python run.py   # also send traces to Sentry
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from coqui_agent.agent import run_agent
from coqui_agent.tracing import init_sentry

ROOT = Path(__file__).parent


def sentry_trace_url(trace_id: str | None) -> str | None:
    org, project = os.environ.get("SENTRY_ORG"), os.environ.get("SENTRY_PROJECT")
    if trace_id and org and project:
        return (f"https://{org}.sentry.io/explore/traces/trace/"
                f"{project}/{trace_id}/")
    return None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["naive", "fixed", "both"], default="both")
    ap.add_argument("--no-fault-injection", action="store_true",
                    help="don't simulate the NWS timeout")
    args = ap.parse_args()

    has_dsn = init_sentry()
    print(f"Sentry DSN: {'configured — traces will be sent' if has_dsn else 'not set — local recorder only (set SENTRY_DSN to send)'}")

    modes = ["naive", "fixed"] if args.mode == "both" else [args.mode]
    (ROOT / "runs").mkdir(exist_ok=True)
    results = {}
    for mode in modes:
        # Fresh state per mode so dedupe numbers are comparable.
        state_path = ROOT / "runs" / f"state-{mode}.json"
        if state_path.exists():
            state_path.unlink()
        result = run_agent(mode, state_path,
                           simulate_nws_timeout=not args.no_fault_injection)
        result["sentry_trace_url"] = sentry_trace_url(result["trace_id"])
        (ROOT / "runs" / f"{mode}.json").write_text(
            json.dumps(result, indent=2, ensure_ascii=False))
        results[mode] = result
        t = result["totals"]
        print(f"\n[{mode}] {result['duration_ms']} ms · "
              f"tokens in={t['input_tokens']:,} out={t['output_tokens']:,} · "
              f"chat={t['chat_calls']} tools={t['tool_calls']} "
              f"errors={t['tool_errors']} retries={t['retries']} · "
              f"USGS fetches={result['usgs_fetches']}")
        print(result["brief"])
        if result["sentry_trace_url"]:
            print("Trace:", result["sentry_trace_url"])

    if len(results) == 2:
        n, f = results["naive"]["totals"], results["fixed"]["totals"]
        saved = n["input_tokens"] - f["input_tokens"]
        pct = saved / n["input_tokens"] * 100 if n["input_tokens"] else 0
        print(f"\n💸 Token waste found by the traces: naive burned "
              f"{n['input_tokens']:,} input tokens vs fixed "
              f"{f['input_tokens']:,} — {pct:.1f}% saved.")

    import build_demo
    build_demo.build()
    print("\nDemo: demo/index.html")


if __name__ == "__main__":
    main()
