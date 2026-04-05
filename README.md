# Multi-Region Service Failover Simulation Platform

A simulation platform for evaluating cross-region traffic routing and automated disaster recovery strategies using lightweight Kubernetes (k3s) clusters. Built as part of NUS Master of Computing capstone research.

## Overview

This project simulates a multi-region deployment architecture (SG + US) to study failover behavior, measure Recovery Time Objective (RTO), and evaluate different traffic routing strategies under various failure scenarios.

!\[Architecture](docs/architecture.png)

```
                    ┌─────────────────────┐
                    │   Global DNS / LB   │
                    │  (CoreDNS + Nginx)  │
                    └────────┬────────────┘
                             │
                ┌────────────┴────────────┐
                │                         │
        ┌───────▼───────┐         ┌───────▼───────┐
        │  SG Region    │         │  US Region    │
        │  (k3s-sg)     │         │  (k3s-us)     │
        │               │         │               │
        │ ┌───────────┐ │         │ ┌───────────┐ │
        │ │  App (x3) │ │         │ │  App (x3) │ │
        │ └───────────┘ │         │ └───────────┘ │
        │ ┌───────────┐ │         │ ┌───────────┐ │
        │ │   Redis   │ │         │ │   Redis   │ │
        │ └───────────┘ │         │ └───────────┘ │
        │ ┌───────────┐ │         │ ┌───────────┐ │
        │ │Prometheus │ │         │ │Prometheus │ │
        │ └───────────┘ │         │ └───────────┘ │
        └───────────────┘         └───────────────┘
                │                         │
                └────────────┬────────────┘
                             │
                     ┌───────▼───────┐
                     │    Grafana    │
                     │ (Cross-Region)│
                     └───────────────┘
```

## Key Features

* **Dual-region Kubernetes deployment** on k3s with isolated network namespaces
* **Automated failover** with configurable health-check thresholds and DNS switchover
* **Traffic routing strategies**: weighted round-robin, active-passive, active-active with geographic affinity
* **Failure injection**: pod kill, node drain, network partition, latency injection, Redis crash
* **Observability stack**: per-region Prometheus + cross-region Grafana with SLI/SLO dashboards
* **RTO/RPO measurement**: automated timing of detection → switchover → recovery
* **Experiment runner**: reproducible failover experiments with CSV result export

## Tech Stack

|Component|Technology|
|-|-|
|Container orchestration|k3s (lightweight Kubernetes)|
|Application|Go (HTTP service with health endpoints)|
|Data store|Redis (per-region, async replication simulated)|
|Traffic routing|Nginx (global LB) + CoreDNS|
|Monitoring|Prometheus + Grafana|
|Chaos/failure injection|Custom Python scripts + kubectl|
|Infrastructure-as-code|Kubernetes YAML manifests + Helm values|
|Scripting|Python, Bash|

## Prerequisites

* Linux host (Ubuntu 22.04+ recommended) or macOS with multipass
* Docker installed
* 8GB+ RAM (4GB per k3s cluster)
* Python 3.9+
* `kubectl` installed
* `k3d` (k3s in Docker) — `curl -s https://raw.githubusercontent.com/k3d-io/k3d/main/install.sh | bash`

## Quick Start

### 1\. Create the clusters

```bash
# Creates two k3s clusters simulating SG and US regions
./scripts/setup-clusters.sh
```

This creates:

* `k3d-region-sg` — simulating Singapore region (port 8081)
* `k3d-region-us` — simulating US region (port 8082)
* `k3d-global-lb` — global load balancer / DNS (port 8080)

### 2\. Deploy the application stack

```bash
# Deploy app, Redis, and monitoring to both regions
./scripts/deploy-all.sh
```

### 3\. Verify deployment

```bash
# Check all services are healthy
./scripts/health-check.sh

# Expected output:
# \[SG] App: HEALTHY (3/3 pods running)
# \[SG] Redis: HEALTHY
# \[US] App: HEALTHY (3/3 pods running)
# \[US] Redis: HEALTHY
# \[GLOBAL] Load Balancer: HEALTHY (routing to both regions)
```

### 4\. Access dashboards

* **Application**: http://localhost:8080 (global LB)
* **Grafana**: http://localhost:3000 (admin/admin)
* **Prometheus SG**: http://localhost:9090
* **Prometheus US**: http://localhost:9091

### 5\. Run failover experiments

```bash
# Run a single failover scenario
python3 scripts/experiment-runner.py --scenario region-down --region sg

# Run all scenarios and export results
python3 scripts/experiment-runner.py --all --output results/
```

## Failover Scenarios

|Scenario|Description|Expected RTO|
|-|-|-|
|`pod-kill`|Kill all app pods in one region|< 30s (k8s restarts)|
|`node-drain`|Drain a node in one region|< 60s (pod rescheduling)|
|`region-down`|Take entire region offline|< 90s (DNS failover)|
|`network-partition`|Block cross-region traffic|< 60s (health check timeout)|
|`redis-crash`|Kill Redis in primary region|< 30s (app degrades gracefully)|
|`latency-inject`|Add 2s latency to one region|Traffic shifts automatically|
|`cascading-failure`|Redis crash + elevated traffic|Tests circuit breaker behavior|

## Project Structure

```
.
├── app/                        # Go application source
│   ├── main.go                 # HTTP server with health/ready endpoints
│   ├── handlers.go             # Request handlers with Redis integration
│   ├── health.go               # Health check logic
│   └── Dockerfile
├── manifests/
│   ├── sg-region/              # SG-specific Kubernetes manifests
│   │   ├── namespace.yaml
│   │   ├── app-deployment.yaml
│   │   ├── app-service.yaml
│   │   └── redis.yaml
│   ├── us-region/              # US-specific Kubernetes manifests
│   │   └── (mirrors sg-region with region labels)
│   ├── monitoring/             # Prometheus + Grafana configs
│   │   ├── prometheus-config.yaml
│   │   ├── prometheus-deployment.yaml
│   │   ├── grafana-deployment.yaml
│   │   └── grafana-dashboards.json
│   └── traffic/                # Global LB / traffic routing
│       ├── nginx-global-lb.yaml
│       └── dns-config.yaml
├── scripts/
│   ├── setup-clusters.sh       # Create k3d clusters
│   ├── deploy-all.sh           # Deploy everything
│   ├── teardown.sh             # Clean up
│   ├── health-check.sh         # Verify all services
│   ├── failover.py             # Manual failover trigger
│   ├── chaos.py                # Failure injection toolkit
│   └── experiment-runner.py    # Automated experiment execution
├── tests/
│   ├── test\_failover.py        # Failover timing tests
│   └── test\_health.py          # Health endpoint tests
├── results/                    # Experiment output (gitignored)
├── docs/
│   ├── architecture.md         # Detailed architecture decisions
│   └── findings.md             # Research findings and analysis
└── README.md
```

## Architecture Decisions

See [docs/architecture.md](docs/architecture.md) for detailed rationale on:

* Why active-passive with warm standby over active-active for this simulation
* DNS TTL trade-offs (low TTL = faster failover, higher DNS load)
* Per-region Prometheus vs. centralized (data sovereignty simulation)
* Redis async replication vs. synchronous (RPO implications)
* Health check interval tuning (sensitivity vs. false positive rate)

## Research Findings

See [docs/findings.md](docs/findings.md) for experimental results including:

* RTO measurements across all failure scenarios
* Impact of health check interval on detection time
* DNS TTL vs. failover speed analysis
* Traffic distribution during partial failures
* Cost of maintaining warm standby vs. cold start recovery

## License

MIT License. See [LICENSE](LICENSE).

