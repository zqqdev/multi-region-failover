#!/usr/bin/env python3
"""
Integration tests for failover behavior.

These tests verify that the platform responds correctly to failure scenarios.
Run after deploying with: python3 -m pytest tests/ -v
"""

import json
import time
import urllib.request
import subprocess
import pytest


SG_URL = "http://localhost:8081"
US_URL = "http://localhost:8082"
SG_CONTEXT = "k3d-region-sg"
US_CONTEXT = "k3d-region-us"


def http_get(url: str, timeout: float = 3.0) -> dict:
    """Make HTTP GET request, return parsed JSON or error dict."""
    try:
        req = urllib.request.Request(url, method="GET")
        start = time.monotonic()
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            latency = time.monotonic() - start
            body = json.loads(resp.read())
            return {"ok": True, "status": resp.status, "body": body, "latency": latency}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def kubectl(args: str, context: str) -> subprocess.CompletedProcess:
    cmd = f"kubectl --context {context} {args}"
    return subprocess.run(cmd.split(), capture_output=True, text=True, timeout=30)


class TestHealthEndpoints:
    """Verify health and readiness endpoints work correctly."""

    def test_sg_health(self):
        result = http_get(f"{SG_URL}/health")
        assert result["ok"], f"SG health check failed: {result}"
        assert result["body"]["status"] == "alive"
        assert result["body"]["region"] == "sg"

    def test_us_health(self):
        result = http_get(f"{US_URL}/health")
        assert result["ok"], f"US health check failed: {result}"
        assert result["body"]["status"] == "alive"
        assert result["body"]["region"] == "us"

    def test_sg_ready(self):
        result = http_get(f"{SG_URL}/ready")
        assert result["ok"]
        assert result["body"]["status"] in ("ready", "degraded")
        assert result["body"]["serving"] is True

    def test_us_ready(self):
        result = http_get(f"{US_URL}/ready")
        assert result["ok"]
        assert result["body"]["status"] in ("ready", "degraded")

    def test_health_latency_under_500ms(self):
        result = http_get(f"{SG_URL}/health")
        assert result["ok"]
        assert result["latency"] < 0.5, f"Health check too slow: {result['latency']}s"

    def test_metrics_endpoint(self):
        result = http_get(f"{SG_URL}/metrics")
        assert result["ok"]


class TestDataEndpoints:
    """Verify data read/write paths."""

    def test_write_and_read(self):
        # Write
        data = json.dumps({"key": "test:integration", "value": "hello"}).encode()
        req = urllib.request.Request(f"{SG_URL}/api/write", data=data, method="POST")
        req.add_header("Content-Type", "application/json")
        with urllib.request.urlopen(req, timeout=5) as resp:
            assert resp.status == 201

        # Read
        time.sleep(0.5)
        result = http_get(f"{SG_URL}/api/data?key=test:integration")
        assert result["ok"]
        assert result["body"]["value"] == "hello"
        assert result["body"]["region"] == "sg"

    def test_status_endpoint(self):
        result = http_get(f"{SG_URL}/api/status")
        assert result["ok"]
        assert result["body"]["region"] == "sg"
        assert "dependencies" in result["body"]
        assert "redis" in result["body"]["dependencies"]


class TestFailoverBehavior:
    """Test failover scenarios. These tests modify cluster state."""

    def test_pod_kill_recovery(self):
        """After killing pods, Kubernetes should restart them within 60s."""
        # Kill pods
        kubectl("delete pods -n region-sg -l app=multi-region-demo --force --grace-period=0", SG_CONTEXT)

        # Wait and check recovery
        recovered = False
        for _ in range(60):
            result = http_get(f"{SG_URL}/health")
            if result["ok"]:
                recovered = True
                break
            time.sleep(1)

        assert recovered, "SG region did not recover within 60s after pod kill"

    def test_redis_crash_graceful_degradation(self):
        """When Redis dies, app should degrade gracefully (not crash)."""
        # Kill Redis
        kubectl("delete pods -n region-sg -l app=redis --force --grace-period=0", SG_CONTEXT)
        time.sleep(5)

        # App should still respond (degraded but alive)
        result = http_get(f"{SG_URL}/health")
        assert result["ok"], "App crashed when Redis went down — should degrade gracefully"

        # Readiness should report degraded
        ready = http_get(f"{SG_URL}/ready")
        assert ready["ok"]
        # App should report degraded but still serving
        assert ready["body"]["serving"] is True

        # Wait for Redis to restart
        time.sleep(30)

    def test_regions_are_independent(self):
        """Failure in SG should not affect US."""
        # Verify US is healthy
        us_before = http_get(f"{US_URL}/health")
        assert us_before["ok"]

        # Kill SG pods
        kubectl("delete pods -n region-sg -l app=multi-region-demo --force --grace-period=0", SG_CONTEXT)
        time.sleep(3)

        # US should still be fine
        us_after = http_get(f"{US_URL}/health")
        assert us_after["ok"], "US region was affected by SG failure — regions are not isolated"

        # Wait for SG recovery
        time.sleep(30)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
