package main

import (
	"encoding/json"
	"net/http"
	"sync/atomic"
	"time"
)

var (
	// ready indicates whether the app has completed initialization
	ready int32 = 0
)

// handleHealth is the liveness probe - returns 200 if the process is running
// Kubernetes uses this to decide whether to restart the container
func handleHealth(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("X-Region", region)

	response := map[string]interface{}{
		"status":    "alive",
		"region":    region,
		"uptime_s":  time.Since(startTime).Seconds(),
		"timestamp": time.Now().UTC().Format(time.RFC3339),
	}

	json.NewEncoder(w).Encode(response)
}

// handleReady is the readiness probe - returns 200 only if the app can serve traffic
// Kubernetes uses this to decide whether to route traffic to this pod
// We check Redis connectivity as a dependency
func handleReady(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("X-Region", region)

	if atomic.LoadInt32(&ready) == 0 {
		w.WriteHeader(http.StatusServiceUnavailable)
		json.NewEncoder(w).Encode(map[string]interface{}{
			"status":  "not_ready",
			"region":  region,
			"reason":  "initialization_pending",
		})
		return
	}

	// Check Redis as a critical dependency
	redisHealthy := checkRedisHealth()
	if !redisHealthy {
		// Return 200 but with degraded status — we can still serve cached/static responses
		// This is a design decision: we don't want Redis being down to cause pod restarts
		// Instead, the app degrades gracefully
		w.WriteHeader(http.StatusOK)
		json.NewEncoder(w).Encode(map[string]interface{}{
			"status":  "degraded",
			"region":  region,
			"reason":  "redis_unavailable",
			"serving": true,
		})
		return
	}

	json.NewEncoder(w).Encode(map[string]interface{}{
		"status":  "ready",
		"region":  region,
		"serving": true,
	})
}

// markReady is called after initialization is complete
func markReady() {
	atomic.StoreInt32(&ready, 1)
}
