"""
Slack Bot — Human-in-the-Loop approval interface.

Posts incident analysis to a Slack channel with interactive Approve/Reject buttons.
Handles button callbacks and triggers execution on approval.
"""
from __future__ import annotations

import json
import os
from typing import Any

import structlog
from slack_bolt import App
from slack_bolt.adapter.fastapi import SlackRequestHandler
from slack_sdk import WebClient

log = structlog.get_logger(__name__)

SLACK_ALERT_CHANNEL = os.getenv("SLACK_ALERT_CHANNEL", "#sre-alerts")


def create_slack_app() -> App:
    return App(
        token=os.environ["SLACK_BOT_TOKEN"],
        signing_secret=os.environ["SLACK_SIGNING_SECRET"],
    )


slack_app = create_slack_app()
slack_handler = SlackRequestHandler(slack_app)


def build_incident_blocks(
    incident_id: str,
    alert_name: str,
    namespace: str,
    pod_name: str | None,
    severity: str,
    root_cause: str,
    proposed_command: str,
    explanation: str,
    confidence: str,
    runbook_reference: str,
    pod_logs_excerpt: str,
) -> list[dict[str, Any]]:
    """Build the Slack Block Kit message for an incident."""

    severity_emoji = {"critical": "🔴", "warning": "🟡", "info": "🔵"}.get(severity.lower(), "🟡")
    confidence_emoji = {"high": "✅", "medium": "⚠️", "low": "❓"}.get(confidence.lower(), "⚠️")

    # Truncate logs for Slack display
    logs_display = pod_logs_excerpt[-800:] if len(pod_logs_excerpt) > 800 else pod_logs_excerpt

    return [
        # Header
        {
            "type": "header",
            "text": {"type": "plain_text", "text": f"{severity_emoji} SRE Agent: {alert_name}", "emoji": True},
        },
        {"type": "divider"},

        # Incident metadata
        {
            "type": "section",
            "fields": [
                {"type": "mrkdwn", "text": f"*Incident ID:*\n`{incident_id[:12]}`"},
                {"type": "mrkdwn", "text": f"*Namespace:*\n`{namespace}`"},
                {"type": "mrkdwn", "text": f"*Pod:*\n`{pod_name or 'N/A'}`"},
                {"type": "mrkdwn", "text": f"*Severity:*\n`{severity}`"},
            ],
        },
        {"type": "divider"},

        # Root Cause
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"*🔍 Root Cause Analysis*\n{root_cause}",
            },
        },

        # Proposed Fix
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"*🛠️ Proposed Command* {confidence_emoji} (confidence: {confidence})\n```{proposed_command}```",
            },
        },

        # Explanation
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"*💡 Why this fixes it*\n{explanation}",
            },
        },

        # Runbook reference
        {
            "type": "context",
            "elements": [
                {"type": "mrkdwn", "text": f"📚 Runbook: _{runbook_reference}_"},
            ],
        },

        # Log excerpt (collapsed in context block)
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"*📋 Log Excerpt (tail)*\n```{logs_display}```",
            },
        },
        {"type": "divider"},

        # Action buttons
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": "*⚡ Action Required* — Review the above and approve or reject the fix:",
            },
        },
        {
            "type": "actions",
            "block_id": f"hitl_{incident_id}",
            "elements": [
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "✅ Approve & Execute", "emoji": True},
                    "style": "primary",
                    "action_id": "approve_fix",
                    "value": json.dumps({"incident_id": incident_id}),
                    "confirm": {
                        "title": {"type": "plain_text", "text": "Execute Fix?"},
                        "text": {
                            "type": "mrkdwn",
                            "text": f"This will run:\n```{proposed_command}```\nAre you sure?",
                        },
                        "confirm": {"type": "plain_text", "text": "Yes, execute it"},
                        "deny": {"type": "plain_text", "text": "Cancel"},
                    },
                },
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "❌ Reject", "emoji": True},
                    "style": "danger",
                    "action_id": "reject_fix",
                    "value": json.dumps({"incident_id": incident_id}),
                },
            ],
        },
    ]


class SlackNotifier:
    def __init__(self) -> None:
        self.client = WebClient(token=os.environ["SLACK_BOT_TOKEN"])

    def post_incident(
        self,
        incident_id: str,
        alert_name: str,
        namespace: str,
        pod_name: str | None,
        severity: str,
        root_cause: str,
        proposed_command: str,
        explanation: str,
        confidence: str,
        runbook_reference: str,
        pod_logs: str,
    ) -> str:
        """Post incident to Slack. Returns the message timestamp (used as message ID)."""
        blocks = build_incident_blocks(
            incident_id=incident_id,
            alert_name=alert_name,
            namespace=namespace,
            pod_name=pod_name,
            severity=severity,
            root_cause=root_cause,
            proposed_command=proposed_command,
            explanation=explanation,
            confidence=confidence,
            runbook_reference=runbook_reference,
            pod_logs_excerpt=pod_logs,
        )

        response = self.client.chat_postMessage(
            channel=SLACK_ALERT_CHANNEL,
            blocks=blocks,
            text=f"SRE Alert: {alert_name} in {namespace}",  # Fallback text
        )

        ts = response["ts"]
        log.info("slack.incident_posted", incident=incident_id, ts=ts)
        return ts

    def update_message_approved(self, channel: str, ts: str, approver: str, command: str, result: str) -> None:
        """Update the Slack message to show the command was approved and executed."""
        self.client.chat_update(
            channel=channel,
            ts=ts,
            text=f"✅ Fix approved by @{approver} and executed",
            blocks=[
                {
                    "type": "section",
                    "text": {
                        "type": "mrkdwn",
                        "text": f"✅ *Fix approved by @{approver} and executed*\n\n*Command:*\n```{command}```\n\n*Result:*\n```{result}```",
                    },
                }
            ],
        )

    def update_message_rejected(self, channel: str, ts: str, rejector: str) -> None:
        """Update the Slack message to show the fix was rejected."""
        self.client.chat_update(
            channel=channel,
            ts=ts,
            text=f"❌ Fix rejected by @{rejector}",
            blocks=[
                {
                    "type": "section",
                    "text": {
                        "type": "mrkdwn",
                        "text": f"❌ *Fix rejected by @{rejector}* — Manual investigation required.",
                    },
                }
            ],
        )

    def post_execution_result(self, channel: str, thread_ts: str, success: bool, result: str) -> None:
        """Post execution result as a thread reply."""
        emoji = "✅" if success else "❌"
        self.client.chat_postMessage(
            channel=channel,
            thread_ts=thread_ts,
            text=f"{emoji} Execution result:\n```{result}```",
        )

