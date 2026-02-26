.PHONY: help setup sandbox-up sandbox-down ingest-runbooks run-agent \
        trigger-alert trigger-oom trigger-pending test lint docker-up docker-down

# Default target
help:
	@echo ""
	@echo "  🤖 Autonomous SRE Agent — Command Reference"
	@echo "  ─────────────────────────────────────────────"
	@echo "  Setup:"
	@echo "    make setup           Install Python deps + create .env from template"
	@echo ""
	@echo "  Infrastructure:"
	@echo "    make sandbox-up      Start Minikube + deploy broken app + Prometheus"
	@echo "    make sandbox-down    Tear down the sandbox"
	@echo ""
	@echo "  Agent:"
	@echo "    make ingest-runbooks Embed runbooks into ChromaDB"
	@echo "    make run-agent       Start the FastAPI agent (port 8000)"
	@echo "    make docker-up       Start everything via docker-compose"
	@echo "    make docker-down     Stop docker-compose stack"
	@echo ""
	@echo "  Testing:"
	@echo "    make trigger-alert   Deploy a crashlooping pod to fire an alert"
	@echo "    make trigger-oom     Deploy an OOM pod"
	@echo "    make trigger-pending Deploy a pod that stays Pending"
	@echo "    make test-webhook    Send a fake webhook to the local agent"
	@echo "    make test            Run pytest suite"
	@echo ""
	@echo "  Quality:"
	@echo "    make lint            Run ruff linter"
	@echo ""

# ── Setup ─────────────────────────────────────────────────────────────────────

setup:
	@echo "📦 Installing dependencies..."
	python -m venv venv
	./venv/bin/pip install --upgrade pip
	./venv/bin/pip install -r requirements.txt
	@if [ ! -f .env ]; then \
		cp .env.example .env; \
		echo "✅ Created .env from .env.example — fill in your API keys!"; \
	else \
		echo "ℹ️  .env already exists, skipping"; \
	fi
	touch agent/__init__.py rag/__init__.py slack_bot/__init__.py

# ── Infrastructure ────────────────────────────────────────────────────────────

sandbox-up:
	@echo "🚀 Starting Minikube..."
	minikube start --memory=4096 --cpus=2 --driver=docker
	@echo "🔌 Enabling Metrics Server..."
	minikube addons enable metrics-server
	@echo "📊 Installing kube-state-metrics (required for Prometheus alert rules)..."
	helm repo add prometheus-community https://prometheus-community.github.io/helm-charts 2>/dev/null || true
	helm repo update
	helm upgrade --install prometheus prometheus-community/kube-prometheus-stack \
		--namespace monitoring --create-namespace \
		--set alertmanager.config.global.resolve_timeout=5m \
		--wait
	@echo "🚢 Deploying sandbox apps..."
	kubectl apply -f k8s/manifests/sandbox-app.yaml
	@echo "✅ Sandbox is up! Run 'make trigger-alert' to fire an alert."

sandbox-down:
	minikube delete

# ── Agent ─────────────────────────────────────────────────────────────────────

ingest-runbooks:
	@echo "📚 Ingesting runbooks into ChromaDB..."
	PYTHONPATH=. python -m rag.ingest

run-agent:
	@echo "🤖 Starting SRE Agent on http://localhost:8000"
	PYTHONPATH=. python -m uvicorn agent.main:app --host 0.0.0.0 --port 8000 --reload

docker-up:
	docker-compose up --build -d
	@echo "✅ Stack started:"
	@echo "   Agent:        http://localhost:8000"
	@echo "   ChromaDB:     http://localhost:8001"
	@echo "   Prometheus:   http://localhost:9090"
	@echo "   Alertmanager: http://localhost:9093"

docker-down:
	docker-compose down

# ── Test Triggers ─────────────────────────────────────────────────────────────

trigger-alert:
	@echo "💥 Deploying crashlooping pod..."
	kubectl apply -f k8s/manifests/sandbox-app.yaml
	@echo "⏳ Waiting for alert to fire (check Alertmanager at http://localhost:9093)"
	@echo "   Or check Slack for the HITL message!"

trigger-oom:
	@echo "💥 Deploying OOM pod..."
	kubectl run oom-test --image=polinux/stress \
		--restart=Never -n sre-sandbox \
		--limits='memory=50Mi' \
		-- stress --vm 1 --vm-bytes 100M --vm-hang 0

trigger-pending:
	@echo "💥 Deploying pending pod (impossible resource request)..."
	kubectl run pending-test --image=nginx \
		--restart=Never -n sre-sandbox \
		--requests='cpu=9999'

test-webhook:
	@echo "🧪 Sending test webhook to local agent..."
	curl -s -X POST http://localhost:8000/test/trigger \
		-H "Content-Type: application/json" \
		-d '{"alert_name":"PodCrashLoopBackOff","namespace":"sre-sandbox","pod_name":"broken-app-test","deployment_name":"broken-app","severity":"critical"}' \
		| python -m json.tool

# ── Testing & Quality ─────────────────────────────────────────────────────────

test:
	PYTHONPATH=. pytest tests/ -v --tb=short

lint:
	ruff check agent/ rag/ slack_bot/ tests/
	ruff format --check agent/ rag/ slack_bot/

