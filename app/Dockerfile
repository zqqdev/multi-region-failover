FROM golang:1.22-alpine AS builder

WORKDIR /build
COPY go.mod ./
# No external dependencies, skip go mod download
COPY *.go ./
RUN CGO_ENABLED=0 GOOS=linux go build -ldflags="-s -w" -o /app .

FROM alpine:3.19

RUN apk --no-cache add ca-certificates tzdata
RUN adduser -D -u 1000 appuser
USER appuser

COPY --from=builder /app /app

EXPOSE 8080
ENTRYPOINT ["/app"]
