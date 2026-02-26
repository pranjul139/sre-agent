"""
LLM Chain — sends incident context to Claude claude-sonnet-4-6 and parses the structured response.
"""
from __future__ import annotations

import json
import os
import re

import anthropic
import structlog
from tenacity import retry, stop_after_attempt, wait_exponential

from agent.models import IncidentContext, LLMResponse

log = structlog.get_logger(__name__)

CLAUDE_MODEL = "claude-sonnet-4-6"

SYSTEM_PROMPT = """You are an expert Site Reliability Engineer (SRE) with deep expertise in Kubernetes, distributed systems, and incident response.

Your job is to analyze Kubernetes incident data and produce a precise, actionable remediation plan.

You will be given:
1. Alert details (alert name, namespace, pod/deployment)
2. Recent pod logs (showing the error)
3. Kubernetes deployment configuration (resource limits, image, probes)
4. Relevant runbook excerpts retrieved from our internal knowledge base

Your response MUST be a valid JSON object with exactly these fields:
{
  "root_cause": "1-2 sentence plain-English explanation of WHY this is failing",
  "proposed_command": "The single kubectl command that will fix this issue",
  "explanation": "Why this specific command will resolve the root cause",
  "confidence": "high | medium | low",
  "runbook_reference": "Which runbook/section informed your recommendation"
}

Rules:
- proposed_command must be a SINGLE valid kubectl command (no pipes, no &&, no shell tricks)
- proposed_command must start with 'kubectl'
- If you cannot determine a safe fix, set proposed_command to "kubectl get pods -n <namespace>" (a safe read-only command) and set confidence to "low"
- Be conservative: prefer rollback/scale commands over delete
- NEVER suggest commands with --force or --grace-period=0
- Output ONLY the JSON object. No preamble, no explanation outside the JSON."""


def build_user_prompt(ctx: IncidentContext) -> str:
    """Construct the user message with all incident context."""
    runbooks = "\n\n---\n\n".join(ctx.runbook_excerpts) if ctx.runbook_excerpts else "No runbook data available."
    k8s_config = json.dumps(ctx.k8s_config, indent=2) if ctx.k8s_config else "Config not available."

    pod_logs = ctx.pod_logs or "No logs available."
    # Truncate logs if very long to stay within context limits
    if len(pod_logs) > 3000:
        pod_logs = pod_logs[-3000:]  # Keep most recent (bottom) logs
        pod_logs = "[... truncated to last 3000 chars ...]\n" + pod_logs

    return f"""## INCIDENT ALERT

Alert Name: {ctx.alert_name}
Namespace: {ctx.namespace}
Pod: {ctx.pod_name or 'N/A'}
Deployment: {ctx.deployment_name or 'N/A'}
Severity: {ctx.severity}
Fired At: {ctx.fired_at.isoformat()}

---

## POD LOGS (most recent {min(200, pod_logs.count(chr(10)))} lines)

{pod_logs}

---

## KUBERNETES DEPLOYMENT CONFIG

```json
{k8s_config}
```

---

## RELEVANT RUNBOOK EXCERPTS (retrieved via semantic search)

{runbooks}

---

Analyze the above and provide your JSON response."""


class SREAgentChain:
    def __init__(self) -> None:
        self.client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
    def analyze(self, ctx: IncidentContext) -> LLMResponse:
        """
        Send incident context to Claude and return a structured LLMResponse.
        """
        user_prompt = build_user_prompt(ctx)
        log.info("llm.analyze.start", incident=ctx.incident_id, model=CLAUDE_MODEL)

        message = self.client.messages.create(
            model=CLAUDE_MODEL,
            max_tokens=1024,
            system=SYSTEM_PROMPT,
            messages=[
                {"role": "user", "content": user_prompt}
            ],
        )

        raw_response = message.content[0].text
        log.info("llm.analyze.complete", tokens_used=message.usage.input_tokens + message.usage.output_tokens)

        return self._parse_response(raw_response)

    def _parse_response(self, raw: str) -> LLMResponse:
        """Parse Claude's JSON response into an LLMResponse model."""
        # Strip markdown code fences if Claude wraps in ```json ... ```
        clean = re.sub(r"```json\s*|\s*```", "", raw).strip()

        try:
            data = json.loads(clean)
            return LLMResponse(**data)
        except (json.JSONDecodeError, ValueError) as e:
            log.error("llm.parse_failed", raw=raw[:200], error=str(e))
            # Graceful fallback
            return LLMResponse(
                root_cause="Unable to determine root cause automatically. Manual investigation required.",
                proposed_command=f"kubectl describe pod -n default",
                explanation="Automatic analysis failed. Please review the logs manually.",
                confidence="low",
                runbook_reference="none",
            )

