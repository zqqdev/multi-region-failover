#!/usr/bin/env python3
"""
Chaos Engineering Toolkit for Multi-Region Failover Simulation.

Injects controlled failures into the platform to test resilience:
- Pod kills (simulates application crash)
- Node drains (simulates hardware failure)
- Region shutdown (simulates full region outage)
- Network latency injection (simulates degraded connectivity)
- Redis crash (simulates data store failure)
- Cascading failure (compound failure scenario)

Usage:
    python3 chaos.py --scenario pod-kill --region sg
    python3 chaos.py --scenario region-down --region us
    python3 chaos.py --scenario latency-inject --region sg --params ms=2000
    python3 chaos.py --restore --region sg
"""

import argparse
import json
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone


# Configuration
REGIONS = {
    "sg": {
        "context": "k3d-region-sg",
        "namespace": "region-sg",
        "app_url": "http://localhost:8081",
    },
    "us": {
        "context": "k3d-region-us",
        "namespace": "region-us",
        "app_url": "http://localhost:8082",
    },
}


def log(msg: str, level: str = "INFO"):
    ts = datetime.now(timezone.utc).strftime("%H:%M:%S")
    symbols = {"INFO": "ℹ️", "WARN": "⚠️", "ERROR": "❌", "OK": "✅", "CHAOS": "💥"}
    print(f"[{ts}] {symbols.get(level, '·')} {msg}")


def kubectl(args: str, context: str = None) -> subprocess.CompletedProcess:
    cmd = ["kubectl"]
    if context:
        cmd += ["--context", context]
    cmd += args.split()
    return subprocess.run(cmd, capture_output=True, text=True, timeout=30)


def check_health(region: str) -> dict:
    """Check health of a region's application endpoint."""
    config = REGIONS[region]
    try:
        req = urllib.request.Request(
            f"{config['app_url']}/health", method="GET"
        )
        with urllib.request.urlopen(req, timeout=3) as resp:
            data = json.loads(resp.read())
            data["http_status"] = resp.status
            return data
    except Exception as e:
        return {"status": "unreachable", "error": str(e)}


# ─── Failure Scenarios ───────────────────────────────────────────────


def scenario_pod_kill(region: str, params: dict):
    """Kill all application pods in a region. Kubernetes will restart them."""
    config = REGIONS[region]
    log(f"Killing all app pods in {region.upper()} region", "CHAOS")

    result = kubectl(
        f"delete pods -n {config['namespace']} -l app=multi-region-demo --force --grace-period=0",
        context=config["context"],
    )

    if result.returncode == 0:
        log(f"Pods killed. Kubernetes will restart them.", "OK")
        log(f"Watch recovery: kubectl get pods -n {config['namespace']} -w --context {config['context']}")
    else:
        log(f"Failed: {result.stderr}", "ERROR")

    return {"scenario": "pod-kill", "region": region, "success": result.returncode == 0}


def scenario_node_drain(region: str, params: dict):
    """Drain a worker node in the region, forcing pod rescheduling."""
    config = REGIONS[region]
    log(f"Draining a worker node in {region.upper()} region", "CHAOS")

    # Get a worker node name
    result = kubectl(
        f"get nodes --no-headers -o custom-columns=NAME:.metadata.name",
        context=config["context"],
    )
    nodes = [n.strip() for n in result.stdout.strip().split("\n") if "agent" in n]

    if not nodes:
        log("No agent nodes found to drain", "ERROR")
        return {"scenario": "node-drain", "region": region, "success": False}

    target_node = nodes[0]
    log(f"Draining node: {target_node}", "CHAOS")

    result = kubectl(
        f"drain {target_node} --ignore-daemonsets --delete-emptydir-data --force --grace-period=10",
        context=config["context"],
    )

    if result.returncode == 0:
        log(f"Node {target_node} drained successfully", "OK")
        log(f"To restore: kubectl uncordon {target_node} --context {config['context']}")
    else:
        log(f"Drain failed: {result.stderr}", "ERROR")

    return {
        "scenario": "node-drain",
        "region": region,
        "node": target_node,
        "success": result.returncode == 0,
    }


def scenario_region_down(region: str, params: dict):
    """Scale all deployments to 0, simulating full region outage."""
    config = REGIONS[region]
    log(f"Taking {region.upper()} region OFFLINE", "CHAOS")

    # Scale app to 0
    kubectl(
        f"scale deployment/app -n {config['namespace']} --replicas=0",
        context=config["context"],
    )
    # Scale redis to 0
    kubectl(
        f"scale deployment/redis -n {config['namespace']} --replicas=0",
        context=config["context"],
    )

    log(f"Region {region.upper()} is now OFFLINE (all deployments scaled to 0)", "OK")
    log(f"To restore: python3 chaos.py --restore --region {region}")

    return {"scenario": "region-down", "region": region, "success": True}


def scenario_latency_inject(region: str, params: dict):
    """Inject artificial latency into the application via chaos endpoint."""
    config = REGIONS[region]
    ms = params.get("ms", "2000")
    log(f"Injecting {ms}ms latency into {region.upper()} region", "CHAOS")

    try:
        url = f"{config['app_url']}/chaos/latency?ms={ms}"
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read())
            log(f"Latency injection active: {data}", "OK")
            return {"scenario": "latency-inject", "region": region, "ms": ms, "success": True}
    except Exception as e:
        log(f"Failed to inject latency: {e}", "ERROR")
        log("Make sure ENABLE_CHAOS=true in the deployment", "WARN")
        return {"scenario": "latency-inject", "region": region, "success": False, "error": str(e)}


def scenario_redis_crash(region: str, params: dict):
    """Kill Redis in a region to test graceful degradation."""
    config = REGIONS[region]
    log(f"Crashing Redis in {region.upper()} region", "CHAOS")

    result = kubectl(
        f"delete pods -n {config['namespace']} -l app=redis --force --grace-period=0",
        context=config["context"],
    )

    if result.returncode == 0:
        log("Redis killed. App should degrade gracefully.", "OK")
        log("Watch app behavior: curl -s http://localhost:{}/api/status | python3 -m json.tool".format(
            "8081" if region == "sg" else "8082"
        ))

    return {"scenario": "redis-crash", "region": region, "success": result.returncode == 0}


def scenario_error_inject(region: str, params: dict):
    """Inject error responses at a specified rate."""
    config = REGIONS[region]
    rate = params.get("rate", "50")
    log(f"Injecting {rate}% error rate into {region.upper()} region", "CHAOS")

    try:
        url = f"{config['app_url']}/chaos/error?rate={rate}"
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read())
            log(f"Error injection active: {data}", "OK")
            return {"scenario": "error-inject", "region": region, "rate": rate, "success": True}
    except Exception as e:
        log(f"Failed: {e}", "ERROR")
        return {"scenario": "error-inject", "region": region, "success": False}


def scenario_cascading(region: str, params: dict):
    """Compound failure: Redis crash + error injection. Tests circuit breaker behavior."""
    config = REGIONS[region]
    log(f"Initiating CASCADING FAILURE in {region.upper()} region", "CHAOS")

    log("Step 1/2: Crashing Redis...", "CHAOS")
    scenario_redis_crash(region, params)
    time.sleep(3)

    log("Step 2/2: Injecting 30% error rate...", "CHAOS")
    scenario_error_inject(region, {"rate": "30"})

    log(f"Cascading failure active in {region.upper()}", "OK")
    return {"scenario": "cascading", "region": region, "success": True}


# ─── Restore ─────────────────────────────────────────────────────────


def restore_region(region: str):
    """Restore a region to healthy state."""
    config = REGIONS[region]
    log(f"Restoring {region.upper()} region to healthy state...", "INFO")

    # Scale deployments back up
    kubectl(
        f"scale deployment/app -n {config['namespace']} --replicas=3",
        context=config["context"],
    )
    kubectl(
        f"scale deployment/redis -n {config['namespace']} --replicas=1",
        context=config["context"],
    )

    # Uncordon all nodes
    result = kubectl("get nodes --no-headers -o custom-columns=NAME:.metadata.name", context=config["context"])
    for node in result.stdout.strip().split("\n"):
        node = node.strip()
        if node:
            kubectl(f"uncordon {node}", context=config["context"])

    # Reset chaos effects
    try:
        url = f"{config['app_url']}/chaos/reset"
        req = urllib.request.Request(url, method="GET")
        urllib.request.urlopen(req, timeout=5)
    except Exception:
        pass  # App might not be up yet

    log(f"Region {region.upper()} restore initiated. Waiting for pods...", "INFO")

    # Wait for rollout
    kubectl(
        f"rollout status deployment/app -n {config['namespace']} --timeout=120s",
        context=config["context"],
    )
    kubectl(
        f"rollout status deployment/redis -n {config['namespace']} --timeout=60s",
        context=config["context"],
    )

    log(f"Region {region.upper()} restored", "OK")


# ─── Scenario Registry ───────────────────────────────────────────────

SCENARIOS = {
    "pod-kill": scenario_pod_kill,
    "node-drain": scenario_node_drain,
    "region-down": scenario_region_down,
    "latency-inject": scenario_latency_inject,
    "redis-crash": scenario_redis_crash,
    "error-inject": scenario_error_inject,
    "cascading": scenario_cascading,
}


# ─── CLI ─────────────────────────────────────────────────────────────


def parse_params(params_str: str) -> dict:
    """Parse key=value parameter string."""
    if not params_str:
        return {}
    result = {}
    for pair in params_str.split(","):
        if "=" in pair:
            k, v = pair.split("=", 1)
            result[k.strip()] = v.strip()
    return result


def main():
    parser = argparse.ArgumentParser(description="Chaos Engineering Toolkit")
    parser.add_argument("--scenario", choices=list(SCENARIOS.keys()), help="Failure scenario to execute")
    parser.add_argument("--region", choices=["sg", "us"], required=True, help="Target region")
    parser.add_argument("--params", type=str, default="", help="Scenario parameters (key=value,key=value)")
    parser.add_argument("--restore", action="store_true", help="Restore region to healthy state")
    parser.add_argument("--check", action="store_true", help="Check region health only")

    args = parser.parse_args()

    if args.check:
        health = check_health(args.region)
        print(json.dumps(health, indent=2))
        sys.exit(0)

    if args.restore:
        restore_region(args.region)
        sys.exit(0)

    if not args.scenario:
        parser.error("--scenario is required when not using --restore or --check")

    # Pre-check
    log(f"Pre-chaos health check for {args.region.upper()}:")
    health = check_health(args.region)
    log(f"  Status: {health.get('status', 'unknown')}")

    print()

    # Execute scenario
    params = parse_params(args.params)
    result = SCENARIOS[args.scenario](args.region, params)

    print()
    log("Scenario result:")
    print(json.dumps(result, indent=2))

    # Post-check (with delay for pod-kill/redis-crash)
    if args.scenario in ("pod-kill", "redis-crash"):
        log("Waiting 10s for Kubernetes to respond...")
        time.sleep(10)

    print()
    log(f"Post-chaos health check for {args.region.upper()}:")
    health = check_health(args.region)
    log(f"  Status: {health.get('status', 'unknown')}")


if __name__ == "__main__":
    main()
