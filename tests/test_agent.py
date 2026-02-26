"""
Tests for the SRE Agent.
Uses mocking to avoid needing real K8s/Slack/Claude connections.
"""
import json
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from agent.models import (
    Alert,
    AlertAnnotation,
    AlertLabel,
    AlertmanagerWebhook,
    AlertStatus,
    IncidentContext,
    LLMResponse,
)


# ─── Fixtures ─────────────────────────────────────────────────────────────────

@pytest.fixture
def sample_incident():
    return IncidentContext(
        incident_id="test-abc-123",
        alert_name="PodCrashLoopBackOff",
        namespace="sre-sandbox",
        pod_name="broken-app-xyz",
        deployment_name="broken-app",
        severity="critical",
        fired_at=datetime.now(timezone.utc),
        pod_logs="ERROR: connection refused\nFATAL: cannot start\nExit code 1",
        runbook_excerpts=["[Runbook: crashloopbackoff]\nIf OOMKilled, increase memory limits."],
    )


@pytest.fixture
def sample_webhook_payload():
    return {
        "version": "4",
        "groupKey": '{}:{alertname="PodCrashLoopBackOff"}',
        "truncatedAlerts": 0,
        "status": "firing",
        "receiver": "sre-agent",
        "groupLabels": {"alertname": "PodCrashLoopBackOff"},
        "commonLabels": {
            "alertname": "PodCrashLoopBackOff",
            "namespace": "sre-sandbox",
            "severity": "critical",
        },
        "commonAnnotations": {
            "summary": "Pod broken-app-xyz is in CrashLoopBackOff",
        },
        "externalURL": "http://alertmanager:9093",
        "alerts": [
            {
                "status": "firing",
                "labels": {
                    "alertname": "PodCrashLoopBackOff",
                    "namespace": "sre-sandbox",
                    "pod": "broken-app-xyz",
                    "deployment": "broken-app",
                    "severity": "critical",
                },
                "annotations": {
                    "summary": "Pod broken-app-xyz is in CrashLoopBackOff",
                    "description": "Pod has been crashing for 1 minute",
                },
                "startsAt": "2026-02-26T03:00:00Z",
                "endsAt": "0001-01-01T00:00:00Z",
                "generatorURL": "http://prometheus:9090/...",
                "fingerprint": "abc123fingerprint",
            }
        ],
    }


# ─── Model Tests ──────────────────────────────────────────────────────────────

class TestAlertmanagerWebhook:
    def test_parse_firing_webhook(self, sample_webhook_payload):
        webhook = AlertmanagerWebhook(**sample_webhook_payload)
        assert webhook.status == AlertStatus.FIRING
        assert len(webhook.alerts) == 1
        assert webhook.alerts[0].labels.alertname == "PodCrashLoopBackOff"
        assert webhook.alerts[0].labels.namespace == "sre-sandbox"

    def test_parse_resolved_webhook(self, sample_webhook_payload):
        sample_webhook_payload["status"] = "resolved"
        sample_webhook_payload["alerts"][0]["status"] = "resolved"
        webhook = AlertmanagerWebhook(**sample_webhook_payload)
        assert webhook.status == AlertStatus.RESOLVED


class TestLLMResponse:
    def test_valid_llm_response(self):
        resp = LLMResponse(
            root_cause="Container is crashing due to missing DB env variable.",
            proposed_command="kubectl rollout undo deployment/broken-app -n sre-sandbox",
            explanation="Rolling back to the previous image which had the DB config set.",
            confidence="high",
            runbook_reference="crashloopbackoff.md#missing-configmap-or-secret",
        )
        assert resp.confidence == "high"
        assert "kubectl" in resp.proposed_command


# ─── K8s Client Tests ─────────────────────────────────────────────────────────

class TestKubernetesClientSafety:
    def test_command_allowlist_blocks_dangerous_verbs(self):
        with patch("agent.k8s_client.load_k8s_config"):
            from agent.k8s_client import KubernetesClient
            k8s = KubernetesClient.__new__(KubernetesClient)

            success, msg = k8s.execute_command("kubectl exec -it my-pod -- /bin/bash")
            assert not success
            assert "allowlist" in msg.lower()

    def test_command_must_start_with_kubectl(self):
        with patch("agent.k8s_client.load_k8s_config"):
            from agent.k8s_client import KubernetesClient
            k8s = KubernetesClient.__new__(KubernetesClient)

            success, msg = k8s.execute_command("rm -rf /")
            assert not success
            assert "kubectl" in msg

    def test_dangerous_flags_blocked(self):
        with patch("agent.k8s_client.load_k8s_config"):
            from agent.k8s_client import KubernetesClient
            k8s = KubernetesClient.__new__(KubernetesClient)

            success, msg = k8s.execute_command("kubectl delete pods --all-namespaces")
            assert not success
            assert "Dangerous" in msg

    def test_allowed_scale_command(self):
        with patch("agent.k8s_client.load_k8s_config"), \
             patch("subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(returncode=0, stdout="scaled", stderr="")
            from agent.k8s_client import KubernetesClient
            k8s = KubernetesClient.__new__(KubernetesClient)

            success, msg = k8s.execute_command(
                "kubectl scale deployment broken-app --replicas=0 -n sre-sandbox"
            )
            assert success
            assert "scaled" in msg or "successfully" in msg.lower()


# ─── LLM Chain Tests ──────────────────────────────────────────────────────────

class TestSREAgentChain:
    def test_parse_valid_json_response(self):
        with patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}):
            from agent.llm_chain import SREAgentChain
            chain = SREAgentChain.__new__(SREAgentChain)

            valid_json = json.dumps({
                "root_cause": "OOMKilled due to low memory limit.",
                "proposed_command": "kubectl set resources deployment/my-app -n default --limits=memory=512Mi",
                "explanation": "Increases memory limit to prevent OOM.",
                "confidence": "high",
                "runbook_reference": "oomkilled.md",
            })
            result = chain._parse_response(valid_json)
            assert result.confidence == "high"
            assert "kubectl" in result.proposed_command

    def test_parse_json_with_markdown_fences(self):
        with patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}):
            from agent.llm_chain import SREAgentChain
            chain = SREAgentChain.__new__(SREAgentChain)

            fenced = """```json
{
  "root_cause": "Container crash.",
  "proposed_command": "kubectl rollout undo deployment/app -n default",
  "explanation": "Rollback to stable version.",
  "confidence": "medium",
  "runbook_reference": "crashloopbackoff.md"
}
```"""
            result = chain._parse_response(fenced)
            assert result.confidence == "medium"

    def test_parse_malformed_response_returns_fallback(self):
        with patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}):
            from agent.llm_chain import SREAgentChain
            chain = SREAgentChain.__new__(SREAgentChain)

            result = chain._parse_response("This is not JSON at all.")
            assert result.confidence == "low"
            assert "kubectl" in result.proposed_command


# ─── FastAPI Endpoint Tests ───────────────────────────────────────────────────

class TestAgentAPI:
    @pytest.fixture
    def client(self):
        # Mock all external services
        with patch("agent.main.KubernetesClient"), \
             patch("agent.main.RunbookRetriever"), \
             patch("agent.main.SREAgentChain"), \
             patch("agent.main.SlackNotifier"):
            from agent.main import app
            return TestClient(app)

    def test_health_endpoint(self, client):
        response = client.get("/health")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ok"

    def test_webhook_receives_firing_alert(self, client, sample_webhook_payload):
        response = client.post("/webhook/alertmanager", json=sample_webhook_payload)
        assert response.status_code == 200
        data = response.json()
        assert len(data["processed"]) == 1

    def test_webhook_ignores_resolved_alerts(self, client, sample_webhook_payload):
        sample_webhook_payload["status"] = "resolved"
        sample_webhook_payload["alerts"][0]["status"] = "resolved"
        response = client.post("/webhook/alertmanager", json=sample_webhook_payload)
        assert response.status_code == 200
        data = response.json()
        assert data["processed"] == []

