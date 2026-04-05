# Architecture Decisions

This document records the key architectural decisions made in designing the multi-region failover simulation platform, and the trade-offs considered for each.

## 1. Simulation Approach: k3d (k3s in Docker)

**Decision:** Use k3d to create multiple k3s clusters on a single machine, each representing a geographic region.

**Rationale:**
- A real multi-region setup requires multiple cloud accounts and incurs cost. k3d provides a free, reproducible alternative for research purposes.
- Each k3d cluster gets its own network namespace, simulating network isolation between regions.
- k3s is a conformant Kubernetes distribution — manifests written here will work on production clusters (EKS, GKE, AKS).

**Trade-offs:**
- Network latency between "regions" is near-zero (both are on localhost). We compensate by injecting artificial latency via the chaos toolkit.
- Resource contention on the host machine can affect measurements. We mitigate by running experiments with controlled concurrency.

**Alternatives considered:**
- kind (Kubernetes in Docker): Similar to k3d but heavier. k3d has faster cluster creation.
- Actual multi-cloud: More realistic but expensive and less reproducible.
- Docker Compose: Simpler but doesn't test Kubernetes-specific behaviors (scheduling, PDB, HPA).

## 2. Traffic Routing: Nginx-based Global Load Balancer

**Decision:** Use Nginx as a global load balancer to route traffic between regions, rather than DNS-based GSLB.

**Rationale:**
- In production, multi-region routing uses DNS-based GSLB (e.g., Route53 weighted routing, Cloudflare load balancing). However, DNS caching makes it difficult to measure precise failover times in a simulation.
- Nginx's `proxy_next_upstream` provides immediate failover to the backup upstream when the primary fails, enabling sub-second measurements.
- We simulate both active-passive (backup directive) and active-active (weighted round-robin) modes.

**Trade-offs:**
- Does not test DNS TTL propagation delay, which is a major factor in real-world failover.
- Nginx health checks are passive (detect failure on request) rather than active (background probing). Real GSLB uses active health checks.
- Single point of failure — the global LB itself could go down. In production, this would be a geo-distributed service.

**Production recommendation:** DNS-based GSLB (AWS Route53 with health checks + low TTL, or Cloudflare) for the entry point, with regional Nginx/Envoy for intra-region load balancing.

## 3. Data Layer: Per-Region Redis (No Cross-Region Replication)

**Decision:** Each region runs its own independent Redis instance. Cross-region data replication is not implemented.

**Rationale:**
- Cross-region Redis replication (e.g., Redis Enterprise Active-Active) requires commercial licenses.
- The research focus is on infrastructure failover behavior, not data consistency. We treat data replication as a known gap and discuss its implications.
- The application is designed to degrade gracefully when Redis is unavailable, which is the more important SRE behavior to test.

**Trade-offs:**
- RPO is effectively infinite — when a region fails, its data is lost unless separately backed up.
- Does not test split-brain scenarios that occur with async cross-region replication.
- Cannot measure replication lag as a factor in failover.

**Production recommendation:** Use CDC-based replication (e.g., DTS, Kafka Connect) for non-critical data, and single-leader with synchronous replication for critical data (auth, payments).

## 4. Observability: Per-Region Prometheus + Centralized Grafana

**Decision:** Deploy Prometheus per cluster/region but centralize Grafana on the SG cluster.

**Rationale:**
- This mirrors real-world architecture where each region collects its own metrics (data sovereignty) but a central dashboard provides a global view.
- In production, you'd use Thanos or Cortex to federate across regions. For this simulation, we point Grafana at both Prometheus instances directly.

**Trade-offs:**
- Cross-cluster Prometheus scraping only works because both k3d clusters share the Docker network. In production, you'd need Thanos Sidecar + Query.
- Single Grafana instance is a SPOF for observability. In production, deploy Grafana per region with a global instance on top.

## 5. Health Check Design: Separate Liveness vs. Readiness

**Decision:** Implement separate `/health` (liveness) and `/ready` (readiness) endpoints with different semantics.

**Rationale:**
- **Liveness** (`/health`): Returns 200 if the process is running. Used by Kubernetes to decide whether to restart the container. Should NOT check dependencies — otherwise a Redis outage causes cascading pod restarts.
- **Readiness** (`/ready`): Returns 200 if the app can serve traffic. Checks Redis but reports "degraded" rather than "not ready" when Redis is down, because the app can still serve cached/default responses.

This design prevents cascading failures: a Redis crash shouldn't cause app pods to restart, it should cause the app to degrade gracefully.

**Implementation detail:** Readiness probe `failureThreshold: 2` with `periodSeconds: 5` means traffic is removed from a pod within 10s of it becoming unready.

## 6. Failure Injection: Application-Level Chaos Endpoints

**Decision:** Implement chaos injection via HTTP endpoints (`/chaos/latency`, `/chaos/error`) in addition to infrastructure-level injection (kubectl delete, drain).

**Rationale:**
- Infrastructure-level injection (killing pods, draining nodes) tests Kubernetes behavior.
- Application-level injection (latency, error rate) tests observability and alerting — can we detect degradation before it becomes an outage?
- Combining both in the "cascading" scenario tests the full incident lifecycle.

**Security note:** Chaos endpoints are gated behind the `ENABLE_CHAOS=true` environment variable and should never be enabled in production.

## 7. Experiment Methodology: Automated with CSV Export

**Decision:** Automate experiment execution with precise timing and export results to CSV for analysis.

**Rationale:**
- Manual testing introduces measurement bias. Automated experiments ensure consistent methodology.
- CSV export enables statistical analysis (mean RTO, variance across iterations, distribution of detection times).
- Multiple iterations per scenario capture variance from Kubernetes scheduling, network conditions, etc.

**Key metrics measured:**
- **Detection time:** Time from failure injection to the first failed health check.
- **RTO:** Time from failure injection to three consecutive successful health checks.
- **Pre/post latency:** Response time before and after the incident, measuring recovery quality.
