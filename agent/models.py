"""
Pydantic models for the SRE Agent.
Covers: Alertmanager webhook payloads, internal agent state, and Slack interaction payloads.
"""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


# ─── Alertmanager Webhook Models ─────────────────────────────────────────────

class AlertStatus(str, Enum):
    FIRING = "firing"
    RESOLVED = "resolved"


class AlertLabel(BaseModel):
    alertname: str
    namespace: str = "default"
    pod: str | None = None
    deployment: str | None = None
    severity: str = "warning"
    # Allow extra labels from Prometheus
    model_config = {"extra": "allow"}


class AlertAnnotation(BaseModel):
    summary: str = ""
    description: str = ""
    model_config = {"extra": "allow"}


class Alert(BaseModel):
    status: AlertStatus
    labels: AlertLabel
    annotations: AlertAnnotation
    startsAt: datetime
    endsAt: datetime | None = None
    generatorURL: str = ""
    fingerprint: str = ""


class AlertmanagerWebhook(BaseModel):
    """Payload sent by Alertmanager to our webhook endpoint."""
    version: str = "4"
    groupKey: str
    truncatedAlerts: int = 0
    status: AlertStatus
    receiver: str
    groupLabels: dict[str, str] = {}
    commonLabels: dict[str, str] = {}
    commonAnnotations: dict[str, str] = {}
    externalURL: str = ""
    alerts: list[Alert]


# ─── Internal Agent Models ────────────────────────────────────────────────────

class IncidentContext(BaseModel):
    """Everything the agent knows about an incident."""
    incident_id: str = Field(description="Unique ID for this incident (fingerprint)")
    alert_name: str
    namespace: str
    pod_name: str | None = None
    deployment_name: str | None = None
    severity: str
    fired_at: datetime

    # Populated during investigation phase
    pod_logs: str | None = None
    k8s_config: dict[str, Any] | None = None
    runbook_excerpts: list[str] = []

    # Populated during analysis phase
    root_cause: str | None = None
    proposed_command: str | None = None
    proposed_explanation: str | None = None

    # Approval state
    slack_message_ts: str | None = None  # Timestamp of the Slack message (acts as ID)
    approved_by: str | None = None
    executed_at: datetime | None = None
    execution_result: str | None = None


class IncidentState(str, Enum):
    INVESTIGATING = "investigating"
    AWAITING_APPROVAL = "awaiting_approval"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXECUTING = "executing"
    RESOLVED = "resolved"
    FAILED = "failed"


class LLMResponse(BaseModel):
    """Structured output we expect from Claude."""
    root_cause: str = Field(description="1-2 sentence plain-English root cause")
    proposed_command: str = Field(description="The exact kubectl/k8s command to fix the issue")
    explanation: str = Field(description="Why this command will fix it")
    confidence: str = Field(description="high | medium | low")
    runbook_reference: str = Field(description="Which runbook section this came from")


# ─── Slack Models ─────────────────────────────────────────────────────────────

class SlackActionPayload(BaseModel):
    """Simplified Slack block_actions payload."""
    action_id: str
    incident_id: str
    user_id: str
    user_name: str
    channel_id: str
    message_ts: str

