package main

import (
	"context"
	"encoding/json"
	"fmt"
	"math/rand"
	"net/http"
	"sync"
	"sync/atomic"
	"time"
)

// Chaos state for failure simulation
var (
	chaosLatencyMs int64 = 0
	chaosErrorRate int64 = 0
	chaosMu        sync.RWMutex
)

// handleStatus returns detailed service status including region, dependencies, and uptime
func handleStatus(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		http.Error(w, "Method not allowed", http.StatusMethodNotAllowed)
		return
	}

	applyChaosEffects(w)

	redisOk := checkRedisHealth()

	status := map[string]interface{}{
		"region":       region,
		"version":      version,
		"uptime_sec":   time.Since(startTime).Seconds(),
		"timestamp":    time.Now().UTC().Format(time.RFC3339),
		"hostname":     getEnv("HOSTNAME", "unknown"),
		"dependencies": map[string]interface{}{
			"redis": map[string]interface{}{
				"status":  boolToStatus(redisOk),
				"address": getEnv("REDIS_ADDR", "redis:6379"),
			},
		},
	}

	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("X-Region", region)
	json.NewEncoder(w).Encode(status)
}

// handleData reads data from Redis - demonstrates cross-region data access
func handleData(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		http.Error(w, "Method not allowed", http.StatusMethodNotAllowed)
		return
	}

	applyChaosEffects(w)

	ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
	defer cancel()

	key := r.URL.Query().Get("key")
	if key == "" {
		key = "demo:counter"
	}

	val, err := redisGet(ctx, key)
	if err != nil {
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusServiceUnavailable)
		json.NewEncoder(w).Encode(map[string]interface{}{
			"error":  "redis_unavailable",
			"region": region,
			"detail": fmt.Sprintf("Failed to read key '%s': %v", key, err),
		})
		return
	}

	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("X-Region", region)
	w.Header().Set("X-Data-Source", "redis-"+region)
	json.NewEncoder(w).Encode(map[string]interface{}{
		"key":       key,
		"value":     val,
		"region":    region,
		"timestamp": time.Now().UTC().Format(time.RFC3339),
	})
}

// handleWrite writes data to Redis - demonstrates write path
func handleWrite(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "Method not allowed", http.StatusMethodNotAllowed)
		return
	}

	applyChaosEffects(w)

	ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
	defer cancel()

	var payload struct {
		Key   string `json:"key"`
		Value string `json:"value"`
	}

	if err := json.NewDecoder(r.Body).Decode(&payload); err != nil {
		http.Error(w, `{"error":"invalid_json"}`, http.StatusBadRequest)
		return
	}

	if payload.Key == "" || payload.Value == "" {
		http.Error(w, `{"error":"key and value required"}`, http.StatusBadRequest)
		return
	}

	err := redisSet(ctx, payload.Key, payload.Value)
	if err != nil {
		w.WriteHeader(http.StatusServiceUnavailable)
		json.NewEncoder(w).Encode(map[string]interface{}{
			"error":  "write_failed",
			"region": region,
			"detail": err.Error(),
		})
		return
	}

	// Increment write counter for metrics
	redisIncr(ctx, fmt.Sprintf("metrics:writes:%s", region))

	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("X-Region", region)
	w.WriteHeader(http.StatusCreated)
	json.NewEncoder(w).Encode(map[string]interface{}{
		"status":    "written",
		"key":       payload.Key,
		"region":    region,
		"timestamp": time.Now().UTC().Format(time.RFC3339),
	})
}

// Prometheus-compatible metrics endpoint
func handleMetrics(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Content-Type", "text/plain")
	metricsMu.RLock()
	defer metricsMu.RUnlock()

	fmt.Fprintf(w, "# HELP app_uptime_seconds Time since application start\n")
	fmt.Fprintf(w, "# TYPE app_uptime_seconds gauge\n")
	fmt.Fprintf(w, "app_uptime_seconds{region=\"%s\"} %.2f\n", region, time.Since(startTime).Seconds())

	fmt.Fprintf(w, "# HELP app_requests_total Total HTTP requests\n")
	fmt.Fprintf(w, "# TYPE app_requests_total counter\n")
	for key, count := range requestCounts {
		fmt.Fprintf(w, "app_requests_total{region=\"%s\",method=\"%s\",path=\"%s\",status=\"%d\"} %d\n",
			region, key.method, key.path, key.status, count)
	}

	fmt.Fprintf(w, "# HELP app_request_duration_seconds HTTP request duration\n")
	fmt.Fprintf(w, "# TYPE app_request_duration_seconds histogram\n")
	for key, total := range requestDurations {
		count := requestCounts[key]
		if count > 0 {
			fmt.Fprintf(w, "app_request_duration_seconds_sum{region=\"%s\",method=\"%s\",path=\"%s\"} %.6f\n",
				region, key.method, key.path, total)
			fmt.Fprintf(w, "app_request_duration_seconds_count{region=\"%s\",method=\"%s\",path=\"%s\"} %d\n",
				region, key.method, key.path, count)
		}
	}

	fmt.Fprintf(w, "# HELP app_redis_healthy Whether Redis is reachable\n")
	fmt.Fprintf(w, "# TYPE app_redis_healthy gauge\n")
	if checkRedisHealth() {
		fmt.Fprintf(w, "app_redis_healthy{region=\"%s\"} 1\n", region)
	} else {
		fmt.Fprintf(w, "app_redis_healthy{region=\"%s\"} 0\n", region)
	}

	chaosLat := atomic.LoadInt64(&chaosLatencyMs)
	chaosErr := atomic.LoadInt64(&chaosErrorRate)
	fmt.Fprintf(w, "# HELP app_chaos_latency_ms Injected latency in milliseconds\n")
	fmt.Fprintf(w, "# TYPE app_chaos_latency_ms gauge\n")
	fmt.Fprintf(w, "app_chaos_latency_ms{region=\"%s\"} %d\n", region, chaosLat)
	fmt.Fprintf(w, "# HELP app_chaos_error_rate Injected error rate percentage\n")
	fmt.Fprintf(w, "# TYPE app_chaos_error_rate gauge\n")
	fmt.Fprintf(w, "app_chaos_error_rate{region=\"%s\"} %d\n", region, chaosErr)
}

// Chaos simulation endpoints
func handleChaosLatency(w http.ResponseWriter, r *http.Request) {
	ms := r.URL.Query().Get("ms")
	if ms == "" {
		ms = "2000"
	}
	var val int64
	fmt.Sscanf(ms, "%d", &val)
	atomic.StoreInt64(&chaosLatencyMs, val)

	w.Header().Set("Content-Type", "application/json")
	fmt.Fprintf(w, `{"chaos":"latency_injected","ms":%d,"region":"%s"}`, val, region)
}

func handleChaosError(w http.ResponseWriter, r *http.Request) {
	rate := r.URL.Query().Get("rate")
	if rate == "" {
		rate = "50"
	}
	var val int64
	fmt.Sscanf(rate, "%d", &val)
	atomic.StoreInt64(&chaosErrorRate, val)

	w.Header().Set("Content-Type", "application/json")
	fmt.Fprintf(w, `{"chaos":"error_rate_set","rate":%d,"region":"%s"}`, val, region)
}

func handleChaosReset(w http.ResponseWriter, r *http.Request) {
	atomic.StoreInt64(&chaosLatencyMs, 0)
	atomic.StoreInt64(&chaosErrorRate, 0)

	w.Header().Set("Content-Type", "application/json")
	fmt.Fprintf(w, `{"chaos":"reset","region":"%s"}`, region)
}

func applyChaosEffects(w http.ResponseWriter) {
	// Apply injected latency
	if lat := atomic.LoadInt64(&chaosLatencyMs); lat > 0 {
		time.Sleep(time.Duration(lat) * time.Millisecond)
	}

	// Apply injected errors
	if rate := atomic.LoadInt64(&chaosErrorRate); rate > 0 {
		if rand.Int63n(100) < rate {
			w.WriteHeader(http.StatusInternalServerError)
			return
		}
	}
}

// Metrics storage
type metricKey struct {
	method string
	path   string
	status int
}

var (
	requestCounts    = make(map[metricKey]int64)
	requestDurations = make(map[metricKey]float64)
	metricsMu        sync.RWMutex
)

func recordRequestMetric(method, path string, status int, duration float64) {
	// Normalize paths to avoid cardinality explosion
	normalized := normalizePath(path)
	key := metricKey{method: method, path: normalized, status: status}

	metricsMu.Lock()
	requestCounts[key]++
	requestDurations[key] += duration
	metricsMu.Unlock()
}

func normalizePath(path string) string {
	switch {
	case path == "/", path == "/health", path == "/ready", path == "/metrics":
		return path
	case len(path) > 4 && path[:4] == "/api":
		return path
	default:
		return "/other"
	}
}

func boolToStatus(b bool) string {
	if b {
		return "healthy"
	}
	return "unhealthy"
}
