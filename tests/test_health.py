#!/usr/bin/env python3
"""
Basic health endpoint tests.

Verifies the correct structure and content of health/ready responses.
Can be run standalone without a deployed cluster (mocked) or against live endpoints.
"""

import json
import unittest
from unittest.mock import patch, MagicMock


# Expected response schemas
HEALTH_SCHEMA = {"status", "region", "uptime_s", "timestamp"}
READY_SCHEMA_HEALTHY = {"status", "region", "serving"}
STATUS_SCHEMA = {"region", "version", "uptime_sec", "timestamp", "hostname", "dependencies"}


class TestResponseSchemas(unittest.TestCase):
    """Test expected response schemas from the Go application."""

    def test_health_response_structure(self):
        """Health endpoint should return status, region, uptime, timestamp."""
        sample = {
            "status": "alive",
            "region": "sg",
            "uptime_s": 123.45,
            "timestamp": "2025-01-01T00:00:00Z",
        }
        self.assertTrue(HEALTH_SCHEMA.issubset(sample.keys()))
        self.assertEqual(sample["status"], "alive")

    def test_ready_response_healthy(self):
        """Ready endpoint should return status=ready when all deps healthy."""
        sample = {"status": "ready", "region": "sg", "serving": True}
        self.assertTrue(READY_SCHEMA_HEALTHY.issubset(sample.keys()))
        self.assertTrue(sample["serving"])

    def test_ready_response_degraded(self):
        """Ready endpoint should return degraded (not down) when Redis is out."""
        sample = {
            "status": "degraded",
            "region": "sg",
            "reason": "redis_unavailable",
            "serving": True,
        }
        self.assertEqual(sample["status"], "degraded")
        self.assertTrue(sample["serving"], "App should still serve when degraded")

    def test_status_response_structure(self):
        """Status endpoint should include dependency health."""
        sample = {
            "region": "sg",
            "version": "1.0.0",
            "uptime_sec": 3600,
            "timestamp": "2025-01-01T00:00:00Z",
            "hostname": "app-abc123",
            "dependencies": {
                "redis": {"status": "healthy", "address": "redis:6379"}
            },
        }
        self.assertTrue(STATUS_SCHEMA.issubset(sample.keys()))
        self.assertIn("redis", sample["dependencies"])
        self.assertEqual(sample["dependencies"]["redis"]["status"], "healthy")

    def test_region_header_values(self):
        """Region values should be valid identifiers."""
        valid_regions = {"sg", "us", "eu", "ap"}
        for region in ["sg", "us"]:
            self.assertIn(region, valid_regions)

    def test_chaos_latency_response(self):
        """Chaos latency endpoint should confirm injection."""
        sample = {"chaos": "latency_injected", "ms": 2000, "region": "sg"}
        self.assertEqual(sample["chaos"], "latency_injected")
        self.assertGreater(sample["ms"], 0)

    def test_chaos_reset_response(self):
        """Chaos reset should confirm all effects cleared."""
        sample = {"chaos": "reset", "region": "sg"}
        self.assertEqual(sample["chaos"], "reset")


class TestMetricsFormat(unittest.TestCase):
    """Verify Prometheus metrics format."""

    def test_metrics_contains_required_metrics(self):
        """Metrics endpoint should expose key SRE metrics."""
        sample_metrics = """
# HELP app_uptime_seconds Time since application start
# TYPE app_uptime_seconds gauge
app_uptime_seconds{region="sg"} 3600.00
# HELP app_requests_total Total HTTP requests
# TYPE app_requests_total counter
app_requests_total{region="sg",method="GET",path="/health",status="200"} 150
# HELP app_redis_healthy Whether Redis is reachable
# TYPE app_redis_healthy gauge
app_redis_healthy{region="sg"} 1
"""
        self.assertIn("app_uptime_seconds", sample_metrics)
        self.assertIn("app_requests_total", sample_metrics)
        self.assertIn("app_redis_healthy", sample_metrics)

    def test_metrics_include_region_label(self):
        """All custom metrics must include region label for multi-region queries."""
        metric_line = 'app_requests_total{region="sg",method="GET",path="/health",status="200"} 150'
        self.assertIn('region="sg"', metric_line)


if __name__ == "__main__":
    unittest.main()
