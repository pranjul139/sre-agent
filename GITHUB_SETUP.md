# 🐙 GitHub Repository Setup Guide

Follow these steps to push the SRE Agent to GitHub and set up CI/CD.

---

## Step 1: Create the GitHub Repository

1. Go to https://github.com/new
2. Fill in:
   - **Repository name:** `sre-agent`
   - **Description:** `Autonomous SRE Agent — AI-powered Kubernetes incident responder with Claude AI + Slack HITL`
   - **Visibility:** Public (makes it visible to recruiters)
   - ❌ Do NOT initialize with README (we have one)
3. Click **Create repository**

---

## Step 2: Push Your Code

```bash
cd sre-agent

# Initialize git
git init
git add .
git commit -m "feat: initial SRE agent implementation

- FastAPI webhook receiver for Alertmanager
- K8s log fetcher using kubernetes-client
- RAG pipeline with ChromaDB + LangChain
- Claude claude-sonnet-4-6 root cause analysis
- Slack HITL approval with interactive buttons
- Command allowlist safety layer
- Prometheus alert rules for CrashLoopBackOff, OOMKilled, etc."

# Connect to GitHub (replace YOUR_USERNAME)
git remote add origin https://github.com/YOUR_USERNAME/sre-agent.git
git branch -M main
git push -u origin main
```

---

## Step 3: Add GitHub Secrets (for CI)

In your repo: **Settings → Secrets and variables → Actions → New repository secret**

Add these secrets:
| Secret Name | Value |
|------------|-------|
| `ANTHROPIC_API_KEY` | Your `sk-ant-...` key |
| `SLACK_BOT_TOKEN` | Your `xoxb-...` token |
| `SLACK_SIGNING_SECRET` | Your Slack signing secret |

---

## Step 4: Set Up Your Slack App

1. Go to https://api.slack.com/apps → **Create New App** → **From scratch**
2. Name it `SRE Agent`, select your workspace
3. Under **OAuth & Permissions**, add Bot Token Scopes:
   - `chat:write`
   - `chat:write.public`
4. Under **Interactivity & Shortcuts**:
   - Toggle **Interactivity** ON
   - Set Request URL: `https://YOUR_NGROK_URL/slack/actions`
5. Under **Event Subscriptions**:
   - Set Request URL: `https://YOUR_NGROK_URL/slack/events`
6. Install the app to your workspace
7. Copy the **Bot User OAuth Token** → `SLACK_BOT_TOKEN`
8. Copy **Signing Secret** → `SLACK_SIGNING_SECRET`

**For local development**, use ngrok to expose your local agent:
```bash
ngrok http 8000
# Copy the https URL to your Slack app settings
```

---

## Step 5: Create a GitHub Issue Tracker (Optional)

Use GitHub Issues to track your implementation progress.
Create these issues for your project board:

- [ ] Phase 1: Minikube sandbox setup
- [ ] Phase 2: Runbook ingestion pipeline
- [ ] Phase 3: Alertmanager → Agent webhook
- [ ] Phase 4: Slack HITL integration
- [ ] Phase 5: End-to-end test with real CrashLoopBackOff

---

## About Claude Code

Claude Code is Anthropic's CLI tool for agentic coding assistance.
You can use it alongside this project to help write and debug code:

```bash
# Install Claude Code (requires Node.js 18+)
npm install -g @anthropic-ai/claude-code

# Run in your project directory
claude
```

Claude Code works directly in your terminal, can read/write files, and run commands.
See: https://docs.claude.com/en/docs/claude-code/overview

---

## Recommended GitHub Repository Topics

Add these topics to your repo (Settings → About → Topics) for discoverability:
`kubernetes` `sre` `devops` `ai-agent` `rag` `claude-ai` `prometheus` `slack` `python` `fastapi`

