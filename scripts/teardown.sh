#!/bin/bash
set -uo pipefail

echo "============================================"
echo "  Tearing Down All Clusters"
echo "============================================"

read -p "This will delete all k3d clusters and data. Continue? [y/N] " confirm
if [[ "$confirm" != "y" && "$confirm" != "Y" ]]; then
    echo "Aborted."
    exit 0
fi

echo ""
echo "Deleting clusters..."
k3d cluster delete region-sg 2>/dev/null && echo "  ✅ region-sg deleted" || echo "  ⚠️  region-sg not found"
k3d cluster delete region-us 2>/dev/null && echo "  ✅ region-us deleted" || echo "  ⚠️  region-us not found"

echo ""
echo "Cleaning up Docker resources..."
docker image rm multi-region-demo:latest 2>/dev/null || true

echo ""
echo "Done. All clusters removed."
