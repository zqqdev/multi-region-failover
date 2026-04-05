#!/bin/bash
set -uo pipefail

echo "============================================"
echo "  Multi-Region Health Check"
echo "============================================"
echo ""

check_endpoint() {
    local name="$1"
    local url="$2"
    local response
    response=$(curl -s -o /dev/null -w "%{http_code}" --connect-timeout 3 "$url" 2>/dev/null)
    if [ "$response" = "200" ]; then
        echo "  ✅ $name: HEALTHY (HTTP $response)"
        return 0
    else
        echo "  ❌ $name: UNHEALTHY (HTTP $response)"
        return 1
    fi
}

check_pods() {
    local context="$1"
    local namespace="$2"
    local region="$3"
    kubectl config use-context "$context" > /dev/null 2>&1
    local ready=$(kubectl get pods -n "$namespace" -l app=multi-region-demo --no-headers 2>/dev/null | grep "Running" | wc -l)
    local total=$(kubectl get pods -n "$namespace" -l app=multi-region-demo --no-headers 2>/dev/null | wc -l)
    echo "  📦 [$region] App pods: $ready/$total running"

    local redis_ready=$(kubectl get pods -n "$namespace" -l app=redis --no-headers 2>/dev/null | grep "Running" | wc -l)
    echo "  📦 [$region] Redis pods: $redis_ready/1 running"
}

echo "── Region Status ──"
check_pods "k3d-region-sg" "region-sg" "SG"
echo ""
check_pods "k3d-region-us" "region-us" "US"

echo ""
echo "── Endpoint Health ──"
check_endpoint "SG App"      "http://localhost:8081/health"
check_endpoint "US App"      "http://localhost:8082/health"
check_endpoint "Grafana"     "http://localhost:3000/api/health"
check_endpoint "Prometheus"  "http://localhost:9090/-/healthy"

echo ""
echo "── Region Details ──"
echo "  SG response:"
curl -s "http://localhost:8081/api/status" 2>/dev/null | python3 -m json.tool 2>/dev/null || echo "  (unavailable)"
echo ""
echo "  US response:"
curl -s "http://localhost:8082/api/status" 2>/dev/null | python3 -m json.tool 2>/dev/null || echo "  (unavailable)"

echo ""
echo "============================================"
