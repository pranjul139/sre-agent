"""
Kubernetes client wrapper.
Fetches pod logs, describes deployments, and applies patches after approval.
"""
from __future__ import annotations

import json
import subprocess
from typing import Any

import structlog
from kubernetes import client, config
from kubernetes.client.rest import ApiException
from tenacity import retry, stop_after_attempt, wait_exponential

log = structlog.get_logger(__name__)

ALLOWED_KUBECTL_VERBS = {
    "scale", "rollout", "delete", "apply", "patch", "set", "restart"
}


def load_k8s_config() -> None:
    """Load kubeconfig - tries in-cluster first, then local ~/.kube/config."""
    try:
        config.load_incluster_config()
        log.info("k8s.config", source="in-cluster")
    except config.ConfigException:
        config.load_kube_config()
        log.info("k8s.config", source="kubeconfig")


class KubernetesClient:
    def __init__(self) -> None:
        load_k8s_config()
        self.core_v1 = client.CoreV1Api()
        self.apps_v1 = client.AppsV1Api()

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
    def get_pod_logs(
        self,
        pod_name: str,
        namespace: str = "default",
        tail_lines: int = 200,
        previous: bool = True,
    ) -> str:
        """
        Fetch logs from a pod. Tries the previous container first (crash logs)
        and falls back to current container logs.
        """
        log.info("k8s.get_pod_logs", pod=pod_name, namespace=namespace)
        try:
            logs = self.core_v1.read_namespaced_pod_log(
                name=pod_name,
                namespace=namespace,
                tail_lines=tail_lines,
                previous=previous,  # Gets the logs of the crashed container
                timestamps=True,
            )
            return logs or "(no logs found in previous container)"
        except ApiException as e:
            if e.status == 400 and previous:
                # No previous container — get current
                log.warning("k8s.get_pod_logs.no_previous", pod=pod_name)
                return self.get_pod_logs(pod_name, namespace, tail_lines, previous=False)
            log.error("k8s.get_pod_logs.failed", pod=pod_name, error=str(e))
            return f"ERROR fetching logs: {e.reason}"

    def get_pod_status(self, pod_name: str, namespace: str = "default") -> dict[str, Any]:
        """Return a summary of pod phase, conditions, and container statuses."""
        try:
            pod = self.core_v1.read_namespaced_pod(name=pod_name, namespace=namespace)
            containers = []
            if pod.status.container_statuses:
                for cs in pod.status.container_statuses:
                    state = {}
                    if cs.state.waiting:
                        state = {"waiting": {"reason": cs.state.waiting.reason, "message": cs.state.waiting.message}}
                    elif cs.state.running:
                        state = {"running": {"started_at": str(cs.state.running.started_at)}}
                    elif cs.state.terminated:
                        state = {"terminated": {"reason": cs.state.terminated.reason, "exit_code": cs.state.terminated.exit_code}}
                    containers.append({
                        "name": cs.name,
                        "ready": cs.ready,
                        "restart_count": cs.restart_count,
                        "state": state,
                    })
            return {
                "phase": pod.status.phase,
                "conditions": [
                    {"type": c.type, "status": c.status, "reason": c.reason}
                    for c in (pod.status.conditions or [])
                ],
                "containers": containers,
            }
        except ApiException as e:
            return {"error": str(e)}

    def find_pods_for_alert(self, namespace: str, deployment_name: str | None, pod_name: str | None) -> list[str]:
        """Return pod names relevant to this alert."""
        if pod_name:
            return [pod_name]
        if deployment_name:
            # Find pods owned by this deployment via label selector
            try:
                deploy = self.apps_v1.read_namespaced_deployment(name=deployment_name, namespace=namespace)
                selector = deploy.spec.selector.match_labels
                label_selector = ",".join(f"{k}={v}" for k, v in selector.items())
                pods = self.core_v1.list_namespaced_pod(namespace=namespace, label_selector=label_selector)
                return [p.metadata.name for p in pods.items]
            except ApiException as e:
                log.error("k8s.find_pods.failed", error=str(e))
        return []

    def get_deployment_config(self, deployment_name: str, namespace: str = "default") -> dict[str, Any]:
        """Return the deployment spec as a dict (resource limits, replicas, image, etc.)."""
        try:
            deploy = self.apps_v1.read_namespaced_deployment(name=deployment_name, namespace=namespace)
            containers = []
            for c in deploy.spec.template.spec.containers:
                containers.append({
                    "name": c.name,
                    "image": c.image,
                    "resources": {
                        "requests": c.resources.requests if c.resources and c.resources.requests else {},
                        "limits": c.resources.limits if c.resources and c.resources.limits else {},
                    },
                    "readiness_probe": str(c.readiness_probe) if c.readiness_probe else None,
                    "liveness_probe": str(c.liveness_probe) if c.liveness_probe else None,
                })
            return {
                "name": deployment_name,
                "namespace": namespace,
                "replicas": deploy.spec.replicas,
                "available_replicas": deploy.status.available_replicas,
                "containers": containers,
            }
        except ApiException as e:
            log.error("k8s.get_deployment.failed", deployment=deployment_name, error=str(e))
            return {"error": str(e)}

    def execute_command(self, command: str) -> tuple[bool, str]:
        """
        Execute a kubectl command after validating it against the allowlist.
        Returns (success: bool, output: str).
        """
        parts = command.strip().split()

        # Basic safety checks
        if not parts or parts[0] != "kubectl":
            return False, f"❌ Rejected: Command must start with 'kubectl'. Got: {parts[0] if parts else '(empty)'}"

        # Check verb is allowlisted
        # kubectl <verb> ... or kubectl rollout <subverb> ...
        verb = parts[1] if len(parts) > 1 else ""
        if verb not in ALLOWED_KUBECTL_VERBS:
            return False, f"❌ Rejected: kubectl verb '{verb}' is not in the allowlist: {ALLOWED_KUBECTL_VERBS}"

        # Reject any dangerous flags
        dangerous = ["--all-namespaces", "--force", "--grace-period=0", "-A"]
        for flag in dangerous:
            if flag in parts:
                return False, f"❌ Rejected: Dangerous flag '{flag}' detected in command."

        log.warning("k8s.execute_command", command=command)
        try:
            result = subprocess.run(
                parts,
                capture_output=True,
                text=True,
                timeout=30,
            )
            if result.returncode == 0:
                return True, result.stdout.strip() or "✅ Command executed successfully."
            return False, f"❌ Command failed (exit {result.returncode}):\n{result.stderr.strip()}"
        except subprocess.TimeoutExpired:
            return False, "❌ Command timed out after 30 seconds."
        except FileNotFoundError:
            return False, "❌ `kubectl` not found in PATH. Is it installed?"

