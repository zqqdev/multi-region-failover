.PHONY: setup deploy health teardown test chaos-% failover experiment clean

# ── Setup & Deploy ────────────────────────────────
setup:
	@bash scripts/setup-clusters.sh

deploy:
	@bash scripts/deploy-all.sh

health:
	@bash scripts/health-check.sh

teardown:
	@bash scripts/teardown.sh

# ── Chaos Scenarios ───────────────────────────────
chaos-pod-kill:
	python3 scripts/chaos.py --scenario pod-kill --region $(or $(REGION),sg)

chaos-region-down:
	python3 scripts/chaos.py --scenario region-down --region $(or $(REGION),sg)

chaos-redis-crash:
	python3 scripts/chaos.py --scenario redis-crash --region $(or $(REGION),sg)

chaos-latency:
	python3 scripts/chaos.py --scenario latency-inject --region $(or $(REGION),sg) --params ms=$(or $(MS),2000)

chaos-cascading:
	python3 scripts/chaos.py --scenario cascading --region $(or $(REGION),sg)

restore:
	python3 scripts/chaos.py --restore --region $(or $(REGION),sg)

# ── Failover ──────────────────────────────────────
failover:
	python3 scripts/failover.py --from $(or $(FROM),sg) --to $(or $(TO),us)

failover-status:
	python3 scripts/failover.py --status

failback:
	python3 scripts/failover.py --restore $(or $(REGION),sg)

# ── Experiments ───────────────────────────────────
experiment:
	python3 scripts/experiment-runner.py --scenario $(SCENARIO) --region $(or $(REGION),sg) --iterations $(or $(ITER),3)

experiment-all:
	python3 scripts/experiment-runner.py --all --region $(or $(REGION),sg) --iterations $(or $(ITER),3) --output results/

# ── Testing ───────────────────────────────────────
test:
	python3 -m pytest tests/ -v

# ── Build ─────────────────────────────────────────
build:
	cd app && docker build -t multi-region-demo:latest .
	k3d image import multi-region-demo:latest -c region-sg
	k3d image import multi-region-demo:latest -c region-us

# ── Clean ─────────────────────────────────────────
clean:
	rm -rf results/*.csv
	rm -rf __pycache__ tests/__pycache__ .pytest_cache

# ── Quick Start ───────────────────────────────────
all: setup deploy health
	@echo ""
	@echo "🚀 Platform is ready! Try:"
	@echo "   make health              # Check status"
	@echo "   make chaos-pod-kill      # Kill pods in SG"
	@echo "   make failover            # Failover SG → US"
	@echo "   make experiment-all      # Run all experiments"

# ── Help ──────────────────────────────────────────
help:
	@echo "Multi-Region Failover Simulation"
	@echo ""
	@echo "Quick start:     make all"
	@echo ""
	@echo "Setup:           make setup / deploy / teardown"
	@echo "Monitor:         make health / failover-status"
	@echo "Chaos:           make chaos-pod-kill REGION=sg"
	@echo "                 make chaos-region-down REGION=us"
	@echo "                 make chaos-redis-crash REGION=sg"
	@echo "                 make chaos-latency REGION=sg MS=3000"
	@echo "                 make chaos-cascading REGION=sg"
	@echo "Restore:         make restore REGION=sg"
	@echo "Failover:        make failover FROM=sg TO=us"
	@echo "                 make failback REGION=sg"
	@echo "Experiments:     make experiment SCENARIO=pod-kill ITER=5"
	@echo "                 make experiment-all ITER=3"
	@echo "Test:            make test"
	@echo "Build:           make build"
