"""
SRE Agent — Main FastAPI Application

Endpoints:
  POST /webhook/alertmanager  — Receives Prometheus/Alertmanager alert payloads
  POST /slack/events          — Handles Slack interactive button callbacks
  GET  /health                — Health check
  GET  /incidents             — Lists in-memory incident state (for debugging)
"""
from __future__ import annotations

import os
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any

import structlog
import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

load_dotenv()

from agent.k8s_client import KubernetesClient
from agent.llm_chain import SREAgentChain
from agent.models import AlertmanagerWebhook, AlertStatus, IncidentContext, IncidentState, LLMResponse
from rag.retriever import RunbookRetriever
from slack_bot.bot import SlackNotifier, slack_handler

log = structlog.get_logger(__name__)

# ─── In-Memory Incident Store ─────────────────────────────────────────────────
# In production, replace this with Redis or a PostgreSQL table
_incidents: dict[str, IncidentContext] = {}
_incident_states: dict[str, IncidentState] = {}


# ─── Service Singletons ───────────────────────────────────────────────────────
k8s: KubernetesClient | None = None
rag: RunbookRetriever | None = None
llm: SREAgentChain | None = None
notifier: SlackNotifier | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize services on startup."""
    global k8s, rag, llm, notifier

    log.info("agent.startup")
    try:
        k8s = KubernetesClient()
        log.info("agent.k8s.ready")
    except Exception as e:
        log.warning("agent.k8s.unavailable", error=str(e))

    try:
        rag = RunbookRetriever()
        log.info("agent.rag.ready")
    except Exception as e:
        log.warning("agent.rag.unavailable", error=str(e))

    try:
        llm = SREAgentChain()
        log.info("agent.llm.ready")
    except Exception as e:
        log.warning("agent.llm.unavailable", error=str(e))

    try:
        notifier = SlackNotifier()
        log.info("agent.slack.ready")
    except Exception as e:
        log.warning("agent.slack.unavailable", error=str(e))

    yield
    log.info("agent.shutdown")


app = FastAPI(
    title="Autonomous SRE Agent",
    description="AI-powered Kubernetes incident responder with human-in-the-loop approval",
    version="1.0.0",
    lifespan=lifespan,
)


# ─── Health Check ─────────────────────────────────────────────────────────────

@app.get("/health")
async def health():
    return {
        "status": "ok",
        "k8s": k8s is not None,
        "rag": rag is not None,
        "llm": llm is not None,
        "slack": notifier is not None,
        "active_incidents": len(_incidents),
    }


# ─── Alertmanager Webhook ─────────────────────────────────────────────────────

@app.post("/webhook/alertmanager")
async def receive_alert(payload: AlertmanagerWebhook):
    """
    Entry point: receives an Alertmanager webhook and kicks off the agent pipeline.
    """
    log.info("webhook.received", status=payload.status, alerts=len(payload.alerts))

    # Only handle firing alerts
    firing_alerts = [a for a in payload.alerts if a.status == AlertStatus.FIRING]
    if not firing_alerts:
        return {"message": "No firing alerts in payload", "processed": 0}

    processed = []
    for alert in firing_alerts:
        incident_id = alert.fingerprint or str(uuid.uuid4())

        # Deduplicate: skip if we're already handling this incident
        if incident_id in _incidents:
            log.info("webhook.duplicate", incident=incident_id)
            continue

        # Build initial incident context
        ctx = IncidentContext(
            incident_id=incident_id,
            alert_name=alert.labels.alertname,
            namespace=alert.labels.namespace,
            pod_name=alert.labels.pod,
            deployment_name=alert.labels.deployment,
            severity=alert.labels.severity,
            fired_at=alert.startsAt,
        )
        _incidents[incident_id] = ctx
        _incident_states[incident_id] = IncidentState.INVESTIGATING

        log.info("webhook.incident_created", incident=incident_id, alert=ctx.alert_name)

        # Run the pipeline asynchronously (non-blocking for the webhook response)
        import asyncio
        asyncio.create_task(run_agent_pipeline(incident_id))
        processed.append(incident_id)

    return {"message": "Alerts received", "processed": processed}


# ─── Agent Pipeline ───────────────────────────────────────────────────────────

async def run_agent_pipeline(incident_id: str) -> None:
    """
    Full agent pipeline:
    1. Fetch K8s logs + config
    2. Query RAG runbooks
    3. Call Claude for RCA + proposed fix
    4. Post to Slack for HITL approval
    """
    import asyncio

    ctx = _incidents[incident_id]
    log.info("pipeline.start", incident=incident_id)

    # ── Phase 1: Investigate ──────────────────────────────────────
    try:
        if k8s:
            # Find pods if we only have a deployment name
            if not ctx.pod_name and ctx.deployment_name:
                pods = k8s.find_pods_for_alert(ctx.namespace, ctx.deployment_name, ctx.pod_name)
                if pods:
                    ctx.pod_name = pods[0]  # Take the first failing pod

            # Fetch logs
            if ctx.pod_name:
                ctx.pod_logs = await asyncio.to_thread(
                    k8s.get_pod_logs, ctx.pod_name, ctx.namespace
                )

            # Fetch deployment config
            if ctx.deployment_name:
                ctx.k8s_config = await asyncio.to_thread(
                    k8s.get_deployment_config, ctx.deployment_name, ctx.namespace
                )
        else:
            log.warning("pipeline.k8s_unavailable", incident=incident_id)
            ctx.pod_logs = "K8s client unavailable — using alert metadata only"
    except Exception as e:
        log.error("pipeline.investigate.failed", incident=incident_id, error=str(e))
        ctx.pod_logs = f"Log fetch failed: {e}"

    # ── Phase 2: RAG Knowledge Retrieval ─────────────────────────
    try:
        if rag:
            ctx.runbook_excerpts = await asyncio.to_thread(
                rag.query, ctx.pod_logs or "", ctx.alert_name
            )
        else:
            log.warning("pipeline.rag_unavailable", incident=incident_id)
            ctx.runbook_excerpts = []
    except Exception as e:
        log.error("pipeline.rag.failed", incident=incident_id, error=str(e))
        ctx.runbook_excerpts = []

    # ── Phase 3: LLM Analysis ─────────────────────────────────────
    try:
        if llm:
            llm_response: LLMResponse = await asyncio.to_thread(llm.analyze, ctx)
        else:
            llm_response = LLMResponse(
                root_cause="LLM unavailable. Manual investigation required.",
                proposed_command="kubectl get pods --all-namespaces",
                explanation="Please investigate manually.",
                confidence="low",
                runbook_reference="none",
            )

        ctx.root_cause = llm_response.root_cause
        ctx.proposed_command = llm_response.proposed_command
        ctx.proposed_explanation = llm_response.explanation
        log.info("pipeline.llm.complete", incident=incident_id, confidence=llm_response.confidence)
    except Exception as e:
        log.error("pipeline.llm.failed", incident=incident_id, error=str(e))
        ctx.root_cause = "Analysis failed"
        ctx.proposed_command = "kubectl describe pods -n default"
        ctx.proposed_explanation = str(e)
        llm_response = LLMResponse(
            root_cause=ctx.root_cause,
            proposed_command=ctx.proposed_command,
            explanation=ctx.proposed_explanation,
            confidence="low",
            runbook_reference="none",
        )

    # ── Phase 4: Slack HITL Notification ─────────────────────────
    try:
        if notifier:
            ts = await asyncio.to_thread(
                notifier.post_incident,
                incident_id=incident_id,
                alert_name=ctx.alert_name,
                namespace=ctx.namespace,
                pod_name=ctx.pod_name,
                severity=ctx.severity,
                root_cause=llm_response.root_cause,
                proposed_command=llm_response.proposed_command,
                explanation=llm_response.explanation,
                confidence=llm_response.confidence,
                runbook_reference=llm_response.runbook_reference,
                pod_logs=ctx.pod_logs or "",
            )
            ctx.slack_message_ts = ts
            _incident_states[incident_id] = IncidentState.AWAITING_APPROVAL
            log.info("pipeline.slack.posted", incident=incident_id, ts=ts)
        else:
            log.warning("pipeline.slack_unavailable", incident=incident_id)
            _incident_states[incident_id] = IncidentState.AWAITING_APPROVAL
    except Exception as e:
        log.error("pipeline.slack.failed", incident=incident_id, error=str(e))
        _incident_states[incident_id] = IncidentState.FAILED


# ─── Slack Interactivity Endpoint ─────────────────────────────────────────────

@app.post("/slack/events")
async def slack_events(req: Request):
    """Handle all Slack events and interactive button callbacks."""
    return await slack_handler.handle(req)


@app.post("/slack/actions")
async def slack_actions(req: Request):
    """Dedicated endpoint for Slack interactive actions (block_actions)."""
    return await slack_handler.handle(req)


# Register Slack action handlers
@slack_app.action("approve_fix")
def handle_approve(ack, body, client, logger):
    """Called when an engineer clicks 'Approve & Execute' in Slack."""
    ack()
    import asyncio

    value = body["actions"][0]["value"]
    import json
    data = json.loads(value)
    incident_id = data["incident_id"]

    user = body["user"]
    user_name = user.get("name", user.get("id", "unknown"))
    channel_id = body["container"]["channel_id"]
    message_ts = body["container"]["message_ts"]

    log.info("slack.approve", incident=incident_id, user=user_name)

    ctx = _incidents.get(incident_id)
    if not ctx:
        client.chat_postMessage(
            channel=channel_id,
            thread_ts=message_ts,
            text=f"❌ Incident `{incident_id}` not found in memory.",
        )
        return

    if _incident_states.get(incident_id) != IncidentState.AWAITING_APPROVAL:
        client.chat_postMessage(
            channel=channel_id,
            thread_ts=message_ts,
            text=f"⚠️ Incident `{incident_id}` is in state `{_incident_states.get(incident_id)}` — cannot approve.",
        )
        return

    ctx.approved_by = user_name
    _incident_states[incident_id] = IncidentState.EXECUTING

    # Execute the command
    command = ctx.proposed_command or ""
    if k8s and command:
        success, result = k8s.execute_command(command)
    else:
        success, result = False, "K8s executor unavailable or no command proposed."

    ctx.executed_at = datetime.now(timezone.utc)
    ctx.execution_result = result
    _incident_states[incident_id] = IncidentState.RESOLVED if success else IncidentState.FAILED

    # Update Slack message
    if notifier:
        notifier.update_message_approved(channel_id, message_ts, user_name, command, result)
        notifier.post_execution_result(channel_id, message_ts, success, result)

    log.info("slack.execute.complete", incident=incident_id, success=success)


@slack_app.action("reject_fix")
def handle_reject(ack, body, client, logger):
    """Called when an engineer clicks 'Reject' in Slack."""
    ack()
    import json
    value = body["actions"][0]["value"]
    data = json.loads(value)
    incident_id = data["incident_id"]

    user = body["user"]
    user_name = user.get("name", user.get("id", "unknown"))
    channel_id = body["container"]["channel_id"]
    message_ts = body["container"]["message_ts"]

    log.info("slack.reject", incident=incident_id, user=user_name)
    _incident_states[incident_id] = IncidentState.REJECTED

    if notifier:
        notifier.update_message_rejected(channel_id, message_ts, user_name)


# ─── Debug / Monitoring Endpoints ─────────────────────────────────────────────

@app.get("/incidents")
async def list_incidents():
    """Returns all in-memory incidents and their states (for debugging)."""
    return {
        incident_id: {
            "state": _incident_states.get(incident_id),
            "alert_name": ctx.alert_name,
            "namespace": ctx.namespace,
            "pod_name": ctx.pod_name,
            "proposed_command": ctx.proposed_command,
            "approved_by": ctx.approved_by,
            "execution_result": ctx.execution_result,
        }
        for incident_id, ctx in _incidents.items()
    }


@app.get("/incidents/{incident_id}")
async def get_incident(incident_id: str):
    """Get full details of a specific incident."""
    ctx = _incidents.get(incident_id)
    if not ctx:
        raise HTTPException(status_code=404, detail="Incident not found")
    return {
        "state": _incident_states.get(incident_id),
        **ctx.model_dump(),
    }


# ─── Dev: Manual Test Trigger ─────────────────────────────────────────────────

@app.post("/test/trigger")
async def test_trigger(payload: dict[str, Any]):
    """
    Manually trigger a fake alert for testing without Prometheus.

    Example body:
    {
      "alert_name": "CrashLoopBackOff",
      "namespace": "default",
      "pod_name": "my-app-abc123",
      "deployment_name": "my-app",
      "severity": "warning"
    }
    """
    import asyncio
    incident_id = str(uuid.uuid4())
    ctx = IncidentContext(
        incident_id=incident_id,
        alert_name=payload.get("alert_name", "TestAlert"),
        namespace=payload.get("namespace", "default"),
        pod_name=payload.get("pod_name"),
        deployment_name=payload.get("deployment_name"),
        severity=payload.get("severity", "warning"),
        fired_at=datetime.now(timezone.utc),
    )
    _incidents[incident_id] = ctx
    _incident_states[incident_id] = IncidentState.INVESTIGATING
    asyncio.create_task(run_agent_pipeline(incident_id))
    return {"incident_id": incident_id, "message": "Test pipeline triggered"}


if __name__ == "__main__":
    uvicorn.run(
        "agent.main:app",
        host="0.0.0.0",
        port=int(os.getenv("AGENT_PORT", 8000)),
        reload=True,
        log_level=os.getenv("LOG_LEVEL", "info").lower(),
    )

