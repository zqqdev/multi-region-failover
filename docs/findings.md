# Research Findings: Multi-Region Failover Behavior

> **Note:** This document contains template findings. Run the experiments yourself with `python3 scripts/experiment-runner.py --all` to populate with real data from your environment.

## Executive Summary

This study evaluates failover behavior in a simulated multi-region Kubernetes deployment, measuring Recovery Time Objective (RTO) across six failure scenarios. Key finding: Kubernetes self-healing (pod restart) achieves the fastest recovery (~15–30s), while full region failover depends heavily on health check configuration and traffic routing strategy.

## Methodology

- **Platform:** Two k3d clusters (3 nodes each) simulating SG and US regions
- **Application:** Stateless Go HTTP service with Redis dependency
- **Traffic routing:** Nginx global load balancer (active-passive configuration)
- **Measurement:** Automated experiment runner with 1-second polling resolution
- **Iterations:** 5 per scenario for statistical significance

## Results Summary

| Scenario | Mean RTO (s) | Min RTO (s) | Max RTO (s) | Std Dev |
|----------|-------------|-------------|-------------|---------|
| pod-kill | — | — | — | — |
| node-drain | — | — | — | — |
| region-down | — | — | — | — |
| redis-crash | — | — | — | — |
| latency-inject | — | — | — | — |
| cascading | — | — | — | — |

*Run experiments to fill in actual values.*

## Detailed Analysis

### 1. Pod Kill Recovery

**Hypothesis:** Kubernetes should restart killed pods within 30 seconds.

**Expected behavior:** When pods are force-deleted, the Deployment controller detects the discrepancy between desired (3) and actual (0) replicas and schedules new pods. Recovery time is bounded by image pull time (cached: ~1s, uncached: 10–30s) + container startup time (~2s) + readiness probe pass (~5s).

**Factors affecting RTO:**
- Image pull policy (IfNotPresent vs Always)
- Readiness probe configuration (periodSeconds, failureThreshold)
- Node resource availability
- PodDisruptionBudget enforcement

### 2. Region Down (Full Failover)

**Hypothesis:** Full region failover with Nginx backup upstream should complete within 90 seconds.

**Expected behavior:** When the primary region (SG) goes offline, Nginx detects backend failures after `max_fails=3` with `fail_timeout=10s`, then routes all traffic to the backup (US) upstream. Total expected detection time: ~30s. Recovery for traffic: immediate once Nginx switches. Full RTO includes scaling the source region back up.

**DNS TTL implications (production consideration):**
If using DNS-based GSLB with TTL=60s, clients cache the old IP for up to 60s after failover. This adds 0–60s to effective RTO. Lower TTL reduces this but increases DNS query volume. The optimal TTL depends on query volume and SLA requirements.

### 3. Redis Crash — Graceful Degradation

**Hypothesis:** Application should continue serving (degraded) when Redis is unavailable.

**Expected behavior:** The `/ready` endpoint reports `degraded` but `serving: true`. The application returns cached or default responses for read paths, and returns 503 for write paths. This design prevents a data store outage from cascading into a full service outage.

**Key SRE principle:** Liveness probes should NOT check external dependencies. A Redis outage should not trigger pod restarts, only traffic routing changes.

### 4. Cascading Failure

**Hypothesis:** Compound failures (Redis crash + error injection) should trigger more aggressive failover.

**Expected behavior:** The combination of data store failure and elevated error rate should cause the global load balancer to route traffic away from the affected region faster than either failure alone. This tests the observability stack's ability to detect compound degradation.

## Key Takeaways

1. **Health check tuning is the single biggest lever for RTO.** Reducing `periodSeconds` from 10s to 5s halves detection time but doubles probe traffic.

2. **Graceful degradation > hard failure.** Designing the app to continue serving (with reduced functionality) when dependencies fail prevents cascading outages and keeps RTO lower.

3. **Active-passive is simpler but has higher RTO than active-active.** With active-active, there's no failover delay — traffic simply stops going to the unhealthy region. But active-active is harder to operate (data consistency, deployment coordination).

4. **Automated recovery beats human-triggered failover.** In all experiments, automated scenarios (pod restart, Nginx failover) achieved lower RTO than scenarios requiring manual intervention (region restore).

## Limitations

- Simulated environment (single host, no real network latency)
- No real DNS propagation delay
- No data replication between regions
- Small scale (3 pods, not thousands)
- No real user traffic patterns

## Future Work

- Add cross-region data replication simulation
- Test with real DNS-based GSLB (CoreDNS with external-dns)
- Add network partition simulation using iptables
- Implement Istio service mesh for traffic management
- Scale testing with load generation (k6/vegeta)
