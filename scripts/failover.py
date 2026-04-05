#!/usr/bin/env python3
"""
Manual Failover Controller.

Triggers controlled failover between regions and measures RTO.

Usage:
    python3 failover.py --from sg --to us          # Failover SG → US
    python3 failover.py --from us --to sg           # Failback US → SG
    python3 failover.py --status                    # Check both regions
"""

import argparse
import json
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone


REGIONS = {
    "sg": {"url": "http://localhost:8081", "context": "k3d-region-sg", "namespace": "region-sg"},
    "us": {"url": "http://localhost:8082", "context": "k3d-region-us", "namespace": "region-us"},
}


def log(msg, level="INFO"):
    ts = datetime.now(timezone.utc).strftime("%H:%M:%S.%f")[:-3]
    symbols = {"INFO": "ℹ️", "OK": "✅", "WARN": "⚠️", "ERROR": "❌", "FAILOVER": "🔄"}
    print(f"[{ts}] {symbols.get(level, '·')} {msg}")


def probe(region: str) -> dict:
    config = REGIONS[region]
    try:
        start = time.monotonic()
        req = urllib.request.Request(f"{config['url']}/ready", method="GET")
        with urllib.request.urlopen(req, timeout=3) as resp:
            latency_ms = round((time.monotonic() - start) * 1000, 2)
            body = json.loads(resp.read())
            return {
                "region": region,
                "healthy": resp.status == 200,
                "status": body.get("status", "unknown"),
                "latency_ms": latency_ms,
            }
    except Exception as e:
        return {"region": region, "healthy": False, "status": "unreachable", "error": str(e)}


def kubectl(args: str, context: str):
    cmd = f"kubectl --context {context} {args}"
    return subprocess.run(cmd.split(), capture_output=True, text=True, timeout=30)


def show_status():
    print("\n" + "=" * 50)
    print("  Multi-Region Status")
    print("=" * 50)
    for region in REGIONS:
        result = probe(region)
        status_icon = "🟢" if result["healthy"] else "🔴"
        latency = f"{result.get('latency_ms', '—')}ms"
        print(f"  {status_icon} {region.upper()}: {result['status']:>12}  |  Latency: {latency}")
    print("=" * 50 + "\n")


def failover(from_region: str, to_region: str):
    """Execute a controlled failover from one region to another."""
    log(f"Initiating failover: {from_region.upper()} → {to_region.upper()}", "FAILOVER")

    # Step 1: Verify target region is healthy
    log("Step 1: Verifying target region health...")
    target_health = probe(to_region)
    if not target_health["healthy"]:
        log(f"Target region {to_region.upper()} is not healthy. Cannot failover.", "ERROR")
        log(f"Status: {target_health}", "ERROR")
        sys.exit(1)
    log(f"Target region {to_region.upper()} is healthy (latency: {target_health['latency_ms']}ms)", "OK")

    # Step 2: Record pre-failover state
    log("Step 2: Recording pre-failover state...")
    source_health = probe(from_region)
    log(f"Source region {from_region.upper()}: {source_health['status']}")

    # Step 3: Scale down source region (simulate region going offline)
    failover_start = time.monotonic()
    log(f"Step 3: Scaling down {from_region.upper()} region...", "FAILOVER")
    from_config = REGIONS[from_region]

    kubectl(f"scale deployment/app -n {from_config['namespace']} --replicas=0", from_config["context"])

    # Step 4: Verify source is down
    log("Step 4: Verifying source region is offline...")
    time.sleep(5)
    source_check = probe(from_region)
    if source_check["healthy"]:
        log("Source region still responding. Waiting...", "WARN")
        time.sleep(10)

    # Step 5: Verify target is serving traffic
    log("Step 5: Verifying target region is serving traffic...")
    target_check = probe(to_region)
    if target_check["healthy"]:
        failover_time = round(time.monotonic() - failover_start, 3)
        log(f"Failover complete in {failover_time}s", "OK")
        log(f"Traffic is now served by {to_region.upper()} region", "OK")
    else:
        log("WARNING: Target region health check failed after failover!", "ERROR")

    # Summary
    print("\n" + "=" * 50)
    print("  Failover Summary")
    print("=" * 50)
    print(f"  From:          {from_region.upper()} (now OFFLINE)")
    print(f"  To:            {to_region.upper()} (now PRIMARY)")
    print(f"  Failover time: {failover_time}s")
    print(f"  Target status: {target_check['status']}")
    print(f"  Target latency: {target_check.get('latency_ms', '—')}ms")
    print("=" * 50)
    print(f"\n  To failback: python3 failover.py --restore {from_region}")


def restore_region(region: str):
    """Restore a region that was taken offline during failover."""
    log(f"Restoring {region.upper()} region...", "FAILOVER")
    config = REGIONS[region]

    kubectl(f"scale deployment/app -n {config['namespace']} --replicas=3", config["context"])
    kubectl(f"scale deployment/redis -n {config['namespace']} --replicas=1", config["context"])

    log("Waiting for pods to be ready...")
    kubectl(f"rollout status deployment/app -n {config['namespace']} --timeout=120s", config["context"])

    time.sleep(5)
    health = probe(region)
    if health["healthy"]:
        log(f"Region {region.upper()} restored and healthy", "OK")
    else:
        log(f"Region {region.upper()} restore may still be in progress", "WARN")

    show_status()


def main():
    parser = argparse.ArgumentParser(description="Manual Failover Controller")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--status", action="store_true", help="Show region status")
    group.add_argument("--from", dest="from_region", choices=["sg", "us"], help="Source region to failover from")
    parser.add_argument("--to", dest="to_region", choices=["sg", "us"], help="Target region to failover to")
    parser.add_argument("--restore", choices=["sg", "us"], help="Restore a region")
    args = parser.parse_args()

    if args.status:
        show_status()
    elif args.restore:
        restore_region(args.restore)
    elif args.from_region:
        if not args.to_region:
            parser.error("--to is required with --from")
        if args.from_region == args.to_region:
            parser.error("Cannot failover to the same region")
        failover(args.from_region, args.to_region)


if __name__ == "__main__":
    main()
