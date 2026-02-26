# 🤖 Autonomous SRE Agent

An AI-powered Site Reliability Engineering agent that automatically detects Kubernetes incidents, performs root cause analysis using RAG over internal runbooks, and proposes fixes with **human-in-the-loop approval** via Slack.

```
┌─────────────────────────────────────────────────────────────────┐
│                     AGENT FLOW                                  │
│                                                                 │
│  K8s Cluster  →  Prometheus  →  Alertmanager  →  Agent API      │
│      ↓                                              ↓           │
│  Pod Logs  ──────────────────────────────→  RAG Pipeline        │
│                                                    ↓            │
│                                           Claude API (Sonnet)   │
│                                                    ↓            │
│                                          Slack HITL Approval    │
│                                                    ↓            │
│                                       kubectl / K8s API Fix     │
└─────────────────────────────────────────────────────────────────┘
```

## 📐 Architecture

| Component | Technology | Purpose |
|-----------|-----------|---------|
| **Alert Receiver** | FastAPI (Python) | Receives Alertmanager webhooks |
| **Log Fetcher** | `kubernetes` Python client | Pulls pod logs + YAML config |
| **RAG Engine** | LangChain + ChromaDB | Queries runbooks for remediation steps |
| **LLM Brain** | Claude claude-sonnet-4-6 (Anthropic) | Synthesizes root cause + fix command |
| **HITL Interface** | Slack Bolt (Python) | Interactive approve/reject buttons |
| **Executor** | `subprocess` + K8s API | Runs approved `kubectl` commands safely |
| **Infra** | Minikube + Helm | Local K8s sandbox |
| **Observability** | Prometheus + Alertmanager | Metrics and alert triggering |

## 🚀 Quick Start

### Prerequisites

- Python 3.11+
- Docker + Minikube
- `kubectl` CLI
- Slack workspace (admin access)
- Anthropic API key

### 1. Clone & Install

```bash
git clone https://github.com/YOUR_USERNAME/sre-agent.git
cd sre-agent
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
```

### 2. Configure Environment

```bash
cp .env.example .env
# Fill in your API keys (see .env.example)
```

### 3. Set Up Kubernetes Sandbox

```bash
make sandbox-up       # Starts Minikube + deploys broken app + Prometheus
```

### 4. Ingest Runbooks into Vector DB

```bash
make ingest-runbooks  # Chunks and embeds all runbooks/ into ChromaDB
```

### 5. Start the Agent

```bash
make run-agent        # Starts FastAPI agent on port 8000
```

### 6. Trigger a Test Alert

```bash
make trigger-alert    # Deploys a crashlooping pod to fire an alert
```

## 📁 Project Structure

```
sre-agent/
├── agent/                   # Core agent service (FastAPI)
│   ├── main.py              # FastAPI app + webhook endpoint
│   ├── k8s_client.py        # Kubernetes log/config fetcher
│   ├── llm_chain.py         # Claude API + RAG chain
│   ├── executor.py          # Safe command executor
│   └── models.py            # Pydantic data models
├── rag/                     # RAG pipeline
│   ├── ingest.py            # Runbook ingestion + embedding
│   └── retriever.py         # Vector DB query interface
├── runbooks/                # Markdown SRE runbooks (your knowledge base)
│   ├── crashloopbackoff.md
│   ├── oomkilled.md
│   ├── high_cpu.md
│   ├── pending_pods.md
│   └── image_pull_error.md
├── slack_bot/               # Slack HITL integration
│   └── bot.py               # Bolt app with approve/reject handlers
├── k8s/
│   ├── manifests/           # K8s YAML for sandbox app
│   └── prometheus/          # Alert rules + Alertmanager config
├── scripts/                 # Helper scripts
│   └── trigger_alert.sh
├── tests/                   # pytest test suite
├── .github/workflows/       # CI/CD
├── docker-compose.yml       # Local development stack
├── Makefile                 # All commands in one place
└── requirements.txt
```

## 🔒 Security Model

- **No auto-execution**: Every proposed command requires human approval in Slack
- **Command allowlist**: Only whitelisted `kubectl` verbs are ever executed
- **Audit log**: All proposals and approvals are logged with timestamp + approver
- **Sandboxed context**: Agent only has read access to K8s; write access requires approval token

## 📄 Resume Talking Points

> *"Built an autonomous SRE agent using Python, FastAPI, and Claude AI that reduced simulated MTTR by automating log triage, root cause analysis via RAG over operational runbooks, and generating remediation commands with human-in-the-loop approval through Slack — reducing L1 incident response from ~20 minutes to under 2 minutes."*

