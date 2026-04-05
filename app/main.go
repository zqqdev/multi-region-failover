package main

import (
	"context"
	"fmt"
	"log"
	"net/http"
	"os"
	"os/signal"
	"syscall"
	"time"
)

var (
	region    string
	version   string
	startTime time.Time
)

func init() {
	region = getEnv("REGION", "unknown")
	version = getEnv("APP_VERSION", "1.0.0")
	startTime = time.Now()
}

func getEnv(key, fallback string) string {
	if val, ok := os.LookupEnv(key); ok {
		return val
	}
	return fallback
}

func main() {
	mux := http.NewServeMux()

	// Core endpoints
	mux.HandleFunc("/", handleRoot)
	mux.HandleFunc("/health", handleHealth)
	mux.HandleFunc("/ready", handleReady)
	mux.HandleFunc("/metrics", handleMetrics)

	// Application endpoints
	mux.HandleFunc("/api/status", handleStatus)
	mux.HandleFunc("/api/data", handleData)
	mux.HandleFunc("/api/write", handleWrite)

	// Failure simulation endpoints (only enabled in dev/test)
	if getEnv("ENABLE_CHAOS", "false") == "true" {
		mux.HandleFunc("/chaos/latency", handleChaosLatency)
		mux.HandleFunc("/chaos/error", handleChaosError)
		mux.HandleFunc("/chaos/reset", handleChaosReset)
	}

	port := getEnv("PORT", "8080")
	server := &http.Server{
		Addr:         ":" + port,
		Handler:      loggingMiddleware(metricsMiddleware(mux)),
		ReadTimeout:  10 * time.Second,
		WriteTimeout: 10 * time.Second,
		IdleTimeout:  30 * time.Second,
	}

	// Graceful shutdown
	done := make(chan os.Signal, 1)
	signal.Notify(done, os.Interrupt, syscall.SIGINT, syscall.SIGTERM)

	go func() {
		log.Printf("[%s] Starting server on port %s (version: %s)", region, port, version)
		if err := server.ListenAndServe(); err != nil && err != http.ErrServerClosed {
			log.Fatalf("Server failed: %v", err)
		}
	}()

	// Initialize Redis connection
	initRedis()

	<-done
	log.Printf("[%s] Shutting down gracefully...", region)

	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()

	if err := server.Shutdown(ctx); err != nil {
		log.Fatalf("Server forced shutdown: %v", err)
	}

	log.Printf("[%s] Server stopped", region)
}

func loggingMiddleware(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		start := time.Now()
		wrapped := &responseWriter{ResponseWriter: w, statusCode: http.StatusOK}
		next.ServeHTTP(wrapped, r)
		log.Printf("[%s] %s %s %d %v",
			region, r.Method, r.URL.Path, wrapped.statusCode, time.Since(start))
	})
}

func metricsMiddleware(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		start := time.Now()
		wrapped := &responseWriter{ResponseWriter: w, statusCode: http.StatusOK}
		next.ServeHTTP(wrapped, r)
		duration := time.Since(start).Seconds()

		recordRequestMetric(r.Method, r.URL.Path, wrapped.statusCode, duration)
	})
}

type responseWriter struct {
	http.ResponseWriter
	statusCode int
}

func (rw *responseWriter) WriteHeader(code int) {
	rw.statusCode = code
	rw.ResponseWriter.WriteHeader(code)
}

func handleRoot(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Content-Type", "application/json")
	fmt.Fprintf(w, `{"service":"multi-region-demo","region":"%s","version":"%s"}`, region, version)
}
