#!/bin/bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
MANIFESTS="$PROJECT_DIR/manifests"

echo "============================================"
echo "  Deploying to All Regions"
echo "============================================"

# Deploy to SG region
echo ""
echo "[1/4] Deploying SG region..."
kubectl config use-context k3d-region-sg
kubectl apply -f "$MANIFESTS/sg-region/namespace.yaml"
kubectl apply -f "$MANIFESTS/sg-region/redis.yaml"
kubectl apply -f "$MANIFESTS/sg-region/app-deployment.yaml"
kubectl apply -f "$MANIFESTS/sg-region/app-service.yaml"
echo "  SG region deployed."

# Deploy to US region
echo ""
echo "[2/4] Deploying US region..."
kubectl config use-context k3d-region-us
kubectl apply -f "$MANIFESTS/us-region/namespace.yaml"
kubectl apply -f "$MANIFESTS/us-region/redis.yaml"
kubectl apply -f "$MANIFESTS/us-region/app-deployment.yaml"
kubectl apply -f "$MANIFESTS/us-region/app-service.yaml"
echo "  US region deployed."

# Deploy monitoring (to SG cluster - acts as global observer)
echo ""
echo "[3/4] Deploying monitoring stack..."
kubectl config use-context k3d-region-sg
kubectl apply -f "$MANIFESTS/monitoring/prometheus-config.yaml"
kubectl apply -f "$MANIFESTS/monitoring/prometheus-grafana-deployment.yaml"
echo "  Monitoring deployed."

# Deploy global LB (to SG cluster)
echo ""
echo "[4/4] Deploying global load balancer..."
kubectl apply -f "$MANIFESTS/traffic/nginx-global-lb.yaml"
echo "  Global LB deployed."

# Wait for rollouts
echo ""
echo "Waiting for deployments to be ready..."
kubectl config use-context k3d-region-sg
kubectl rollout status deployment/app -n region-sg --timeout=120s
kubectl rollout status deployment/redis -n region-sg --timeout=120s

kubectl config use-context k3d-region-us
kubectl rollout status deployment/app -n region-us --timeout=120s
kubectl rollout status deployment/redis -n region-us --timeout=120s

echo ""
echo "============================================"
echo "  All deployments ready!"
echo "============================================"
echo ""
echo "Access points:"
echo "  App (via global LB): http://localhost:8081"
echo "  App (SG direct):     http://localhost:8081"
echo "  App (US direct):     http://localhost:8082"
echo "  Grafana:             http://localhost:3000 (admin/admin)"
echo "  Prometheus:          http://localhost:9090"
echo ""
echo "Next step: ./health-check.sh"
