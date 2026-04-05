#!/usr/bin/env python3
"""
Experiment Runner for Multi-Region Failover Simulation.

Executes failover scenarios, measures RTO/RPO, and exports results.

Usage:
    python3 experiment-runner.py --scenario region-down --region sg
    python3 experiment-runner.py --all --output results/
    python3 experiment-runner.py --scenario pod-kill --region us --iterations 5
"""

import argparse
import csv
import json
import os
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path


REGIONS = {
    "sg": {"url": "http://localhost:8081", "context": "k3d-region-sg", "namespace": "region-sg"},
    "us": {"url": "http://localhost:8082", "context": "k3d-region-us", "namespace": "region-us"},
}

SCENARIOS = ["pod-kill", "node-drain", "region-down", "redis-crash", "latency-inject", "cascading"]


def timestamp():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def log(msg, level="INFO"):
    ts = datetime.now(timezone.utc).strftime("%H:%M:%S.%f")[:-3]
    print(f"[{ts}] [{level}] {msg}")


def probe_health(region: str, timeout: float = 2.0) -> dict:
    """Probe a region's health endpoint. Returns status dict."""
    config = REGIONS[region]
    try:
        req = urllib.request.Request(f"{config['url']}/health", method="GET")
        start = time.monotonic()
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            latency = time.monotonic() - start
            body = json.loads(resp.read())
            return {
                "healthy": True,
                "status_code": resp.status,
                "latency_ms": round(latency * 1000, 2),
                "body": body,
            }
    except Exception as e:
        return {"healthy": False, "error": str(e), "latency_ms": None}


def probe_ready(region: str) -> dict:
    """Probe readiness endpoint."""
    config = REGIONS[region]
    try:
        req = urllib.request.Request(f"{config['url']}/ready", method="GET")
        start = time.monotonic()
        with urllib.request.urlopen(req, timeout=2) as resp:
            latency = time.monotonic() - start
            body = json.loads(resp.read())
            return {
                "ready": body.get("status") == "ready",
                "status": body.get("status"),
                "latency_ms": round(latency * 1000, 2),
            }
    except Exception:
        return {"ready": False, "status": "unreachable", "latency_ms": None}


def wait_for_healthy(region: str, timeout: float = 180.0, poll_interval: float = 1.0) -> float:
    """Wait for a region to become healthy. Returns time to recovery in seconds."""
    start = time.monotonic()
    deadline = start + timeout
    consecutive_healthy = 0
    required_consecutive = 3  # Need 3 consecutive healthy probes

    while time.monotonic() < deadline:
        result = probe_health(region)
        if result["healthy"]:
            consecutive_healthy += 1
            if consecutive_healthy >= required_consecutive:
                rto = time.monotonic() - start
                return round(rto, 3)
        else:
            consecutive_healthy = 0
        time.sleep(poll_interval)

    return -1  # Timeout


def wait_for_unhealthy(region: str, timeout: float = 30.0) -> float:
    """Wait for a region to become unhealthy. Returns detection time."""
    start = time.monotonic()
    deadline = start + timeout

    while time.monotonic() < deadline:
        result = probe_health(region)
        if not result["healthy"]:
            return round(time.monotonic() - start, 3)
        time.sleep(0.5)

    return -1  # Never went unhealthy


def run_chaos(scenario: str, region: str, params: str = ""):
    """Execute a chaos scenario via the chaos.py script."""
    script_dir = os.path.dirname(os.path.abspath(__file__))
    cmd = [sys.executable, os.path.join(script_dir, "chaos.py"),
           "--scenario", scenario, "--region", region]
    if params:
        cmd += ["--params", params]
    subprocess.run(cmd, capture_output=True, text=True, timeout=60)


def restore(region: str):
    """Restore a region to healthy state."""
    script_dir = os.path.dirname(os.path.abspath(__file__))
    subprocess.run(
        [sys.executable, os.path.join(script_dir, "chaos.py"), "--restore", "--region", region],
        capture_output=True, text=True, timeout=180,
    )


def run_experiment(scenario: str, region: str, iteration: int = 1) -> dict:
    """Run a single failover experiment and measure RTO."""
    log(f"{'='*60}")
    log(f"Experiment: {scenario} | Region: {region.upper()} | Iteration: {iteration}")
    log(f"{'='*60}")

    # Pre-check: ensure region is healthy
    log("Pre-check: verifying region is healthy...")
    pre_health = probe_health(region)
    if not pre_health["healthy"]:
        log(f"Region {region.upper()} is not healthy. Attempting restore...", "WARN")
        restore(region)
        time.sleep(15)
        pre_health = probe_health(region)
        if not pre_health["healthy"]:
            log(f"Cannot start experiment: region {region.upper()} unhealthy", "ERROR")
            return {"scenario": scenario, "region": region, "iteration": iteration,
                    "status": "SKIPPED", "reason": "region_unhealthy"}

    pre_latency = pre_health.get("latency_ms", 0)
    log(f"Pre-chaos latency: {pre_latency}ms")

    # Inject failure
    inject_time = timestamp()
    inject_monotonic = time.monotonic()
    log(f"Injecting failure: {scenario}...")

    params = ""
    if scenario == "latency-inject":
        params = "ms=2000"

    run_chaos(scenario, region, params)

    # Measure time to detect failure
    log("Measuring detection time...")
    if scenario == "latency-inject":
        # For latency injection, measure degradation instead of full outage
        time.sleep(3)
        post_probe = probe_health(region)
        detection_time = 3.0
        detected_unhealthy = post_probe.get("latency_ms", 0) > 1000
    else:
        detection_time = wait_for_unhealthy(region, timeout=30)
        detected_unhealthy = detection_time > 0

    if detected_unhealthy:
        log(f"Failure detected after {detection_time}s")
    else:
        log("Region did not become unhealthy (may have self-healed quickly)", "WARN")

    # Measure RTO (time to recovery)
    log("Measuring recovery time (RTO)...")

    if scenario in ("region-down",):
        # For region-down, we need to explicitly restore
        log("Restoring region (simulating automated failback)...")
        restore_start = time.monotonic()
        restore(region)
        rto = time.monotonic() - inject_monotonic
    else:
        # For pod-kill, redis-crash, etc., Kubernetes self-heals
        rto_from_inject = wait_for_healthy(region, timeout=180)
        if rto_from_inject > 0:
            rto = rto_from_inject
        else:
            log("Recovery timeout exceeded. Forcing restore...", "WARN")
            restore(region)
            rto = -1

    # Post-recovery health check
    time.sleep(3)
    post_health = probe_health(region)
    post_latency = post_health.get("latency_ms", 0)

    # Compile results
    result = {
        "scenario": scenario,
        "region": region,
        "iteration": iteration,
        "timestamp": inject_time,
        "status": "COMPLETED" if rto > 0 else "TIMEOUT",
        "pre_latency_ms": pre_latency,
        "post_latency_ms": post_latency,
        "detection_time_s": detection_time if detected_unhealthy else -1,
        "rto_seconds": round(rto, 3) if rto > 0 else -1,
        "post_healthy": post_health["healthy"],
    }

    log(f"")
    log(f"Results:")
    log(f"  Detection time: {result['detection_time_s']}s")
    log(f"  RTO:            {result['rto_seconds']}s")
    log(f"  Post-healthy:   {result['post_healthy']}")
    log(f"  Pre-latency:    {result['pre_latency_ms']}ms")
    log(f"  Post-latency:   {result['post_latency_ms']}ms")

    # Ensure clean state for next experiment
    log("Ensuring clean state...")
    restore(region)
    time.sleep(10)

    return result


def export_results(results: list, output_dir: str):
    """Export experiment results to CSV."""
    Path(output_dir).mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    filepath = os.path.join(output_dir, f"failover_results_{ts}.csv")

    if not results:
        log("No results to export", "WARN")
        return

    fieldnames = list(results[0].keys())
    with open(filepath, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(results)

    log(f"Results exported to: {filepath}", "OK")

    # Print summary table
    print("\n" + "=" * 80)
    print(f"{'Scenario':<20} {'Region':<8} {'Detection (s)':<15} {'RTO (s)':<12} {'Status'}")
    print("-" * 80)
    for r in results:
        print(f"{r['scenario']:<20} {r['region']:<8} {r['detection_time_s']:<15} {r['rto_seconds']:<12} {r['status']}")
    print("=" * 80)


def main():
    parser = argparse.ArgumentParser(description="Failover Experiment Runner")
    parser.add_argument("--scenario", choices=SCENARIOS, help="Specific scenario to run")
    parser.add_argument("--region", choices=["sg", "us"], default="sg", help="Target region")
    parser.add_argument("--all", action="store_true", help="Run all scenarios")
    parser.add_argument("--iterations", type=int, default=1, help="Number of iterations per scenario")
    parser.add_argument("--output", type=str, default="results", help="Output directory for CSV results")
    args = parser.parse_args()

    if not args.scenario and not args.all:
        parser.error("Specify --scenario or --all")

    results = []
    scenarios_to_run = SCENARIOS if args.all else [args.scenario]

    log(f"Running {len(scenarios_to_run)} scenarios x {args.iterations} iterations")
    log(f"Target region: {args.region.upper()}")
    print()

    for scenario in scenarios_to_run:
        for i in range(1, args.iterations + 1):
            try:
                result = run_experiment(scenario, args.region, iteration=i)
                results.append(result)
            except KeyboardInterrupt:
                log("Interrupted by user. Exporting partial results...", "WARN")
                export_results(results, args.output)
                restore(args.region)
                sys.exit(1)
            except Exception as e:
                log(f"Experiment failed: {e}", "ERROR")
                results.append({
                    "scenario": scenario, "region": args.region, "iteration": i,
                    "status": "ERROR", "error": str(e),
                    "detection_time_s": -1, "rto_seconds": -1,
                })
                restore(args.region)
                time.sleep(10)

    export_results(results, args.output)


if __name__ == "__main__":
    main()
