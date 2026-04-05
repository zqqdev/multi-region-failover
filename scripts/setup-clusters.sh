#!/bin/bash
set -euo pipefail

# Multi-Region Failover Simulation - Cluster Setup
# Creates two k3d clusters simulating SG and US regions

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

echo "============================================"
echo "  Multi-Region Failover - Cluster Setup"
echo "============================================"

# Check prerequisites
for cmd in docker k3d kubectl; do
    if ! command -v "$cmd" &> /dev/null; then
        echo "ERROR: $cmd is required but not installed."
        exit 1
    fi
done

echo ""
echo "[1/4] Creating SG region cluster..."
k3d cluster create region-sg \
    --servers 1 \
    --agents 2 \
    --port "8081:30081@server:0" \
    --port "9090:30090@server:0" \
    --port "3000:30030@server:0" \
    --k3s-arg "--disable=traefik@server:0" \
    --wait \
    2>/dev/null || echo "Cluster region-sg already exists, skipping..."

echo ""
echo "[2/4] Creating US region cluster..."
k3d cluster create region-us \
    --servers 1 \
    --agents 2 \
    --port "8082:30082@server:0" \
    --port "9091:30091@server:0" \
    --k3s-arg "--disable=traefik@server:0" \
    --wait \
    2>/dev/null || echo "Cluster region-us already exists, skipping..."

echo ""
echo "[3/4] Building application image..."
cd "$PROJECT_DIR/app"
docker build -t multi-region-demo:latest .

echo ""
echo "[4/4] Importing image into clusters..."
k3d image import multi-region-demo:latest -c region-sg
k3d image import multi-region-demo:latest -c region-us

echo ""
echo "============================================"
echo "  Clusters ready!"
echo "============================================"
echo ""
echo "Contexts available:"
echo "  kubectl config use-context k3d-region-sg"
echo "  kubectl config use-context k3d-region-us"
echo ""
echo "Next step: ./deploy-all.sh"
