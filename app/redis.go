package main

import (
	"context"
	"fmt"
	"log"
	"net"
	"sync"
	"time"
)

// Minimal Redis client using raw TCP — avoids external dependency for this demo
// In production, use github.com/redis/go-redis/v9

var (
	redisAddr   string
	redisConn   net.Conn
	redisMu     sync.Mutex
	redisAlive  bool
)

func initRedis() {
	redisAddr = getEnv("REDIS_ADDR", "redis:6379")

	// Try to connect with retries
	go func() {
		for i := 0; i < 30; i++ {
			if err := connectRedis(); err == nil {
				log.Printf("[%s] Redis connected at %s", region, redisAddr)
				redisAlive = true
				markReady()
				return
			}
			log.Printf("[%s] Redis connection attempt %d/30 failed, retrying in 2s...", region, i+1)
			time.Sleep(2 * time.Second)
		}
		log.Printf("[%s] Redis unavailable — running in degraded mode", region)
		markReady() // Still mark ready, app degrades gracefully
	}()
}

func connectRedis() error {
	redisMu.Lock()
	defer redisMu.Unlock()

	conn, err := net.DialTimeout("tcp", redisAddr, 3*time.Second)
	if err != nil {
		redisAlive = false
		return err
	}

	// Send PING
	_, err = conn.Write([]byte("*1\r\n$4\r\nPING\r\n"))
	if err != nil {
		conn.Close()
		redisAlive = false
		return err
	}

	buf := make([]byte, 64)
	conn.SetReadDeadline(time.Now().Add(2 * time.Second))
	n, err := conn.Read(buf)
	if err != nil || string(buf[:n]) != "+PONG\r\n" {
		conn.Close()
		redisAlive = false
		return fmt.Errorf("unexpected PING response")
	}

	redisConn = conn
	redisAlive = true
	return nil
}

func checkRedisHealth() bool {
	redisMu.Lock()
	defer redisMu.Unlock()

	if redisConn == nil {
		return false
	}

	_, err := redisConn.Write([]byte("*1\r\n$4\r\nPING\r\n"))
	if err != nil {
		redisAlive = false
		return false
	}

	buf := make([]byte, 64)
	redisConn.SetReadDeadline(time.Now().Add(1 * time.Second))
	n, err := redisConn.Read(buf)
	if err != nil || string(buf[:n]) != "+PONG\r\n" {
		redisAlive = false
		return false
	}

	return true
}

func redisGet(ctx context.Context, key string) (string, error) {
	redisMu.Lock()
	defer redisMu.Unlock()

	if redisConn == nil {
		return "", fmt.Errorf("redis not connected")
	}

	cmd := fmt.Sprintf("*2\r\n$3\r\nGET\r\n$%d\r\n%s\r\n", len(key), key)
	_, err := redisConn.Write([]byte(cmd))
	if err != nil {
		redisAlive = false
		return "", err
	}

	buf := make([]byte, 4096)
	redisConn.SetReadDeadline(time.Now().Add(2 * time.Second))
	n, err := redisConn.Read(buf)
	if err != nil {
		return "", err
	}

	resp := string(buf[:n])
	if resp == "$-1\r\n" {
		return "(nil)", nil
	}

	// Parse bulk string response: $<len>\r\n<data>\r\n
	var dataLen int
	var data string
	if _, err := fmt.Sscanf(resp, "$%d\r\n", &dataLen); err == nil {
		// Find data after first \r\n
		for i := 0; i < len(resp)-1; i++ {
			if resp[i] == '\r' && resp[i+1] == '\n' {
				data = resp[i+2 : i+2+dataLen]
				break
			}
		}
		return data, nil
	}

	return resp, nil
}

func redisSet(ctx context.Context, key, value string) error {
	redisMu.Lock()
	defer redisMu.Unlock()

	if redisConn == nil {
		return fmt.Errorf("redis not connected")
	}

	cmd := fmt.Sprintf("*3\r\n$3\r\nSET\r\n$%d\r\n%s\r\n$%d\r\n%s\r\n",
		len(key), key, len(value), value)
	_, err := redisConn.Write([]byte(cmd))
	if err != nil {
		redisAlive = false
		return err
	}

	buf := make([]byte, 64)
	redisConn.SetReadDeadline(time.Now().Add(2 * time.Second))
	_, err = redisConn.Read(buf)
	return err
}

func redisIncr(ctx context.Context, key string) error {
	redisMu.Lock()
	defer redisMu.Unlock()

	if redisConn == nil {
		return fmt.Errorf("redis not connected")
	}

	cmd := fmt.Sprintf("*2\r\n$4\r\nINCR\r\n$%d\r\n%s\r\n", len(key), key)
	_, err := redisConn.Write([]byte(cmd))
	if err != nil {
		redisAlive = false
		return err
	}

	buf := make([]byte, 64)
	redisConn.SetReadDeadline(time.Now().Add(2 * time.Second))
	_, err = redisConn.Read(buf)
	return err
}
