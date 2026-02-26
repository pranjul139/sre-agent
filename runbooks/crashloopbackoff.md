# CrashLoopBackOff Runbook

## Overview

`CrashLoopBackOff` means Kubernetes is repeatedly trying to restart a container that keeps crashing.
The backoff timer increases with each failed restart (10s → 20s → 40s → ... up to 5 minutes).

## Common Root Causes

### 1. Application Crash on Startup (Exit Code 1 or 2)
The container starts, crashes immediately, and Kubernetes restarts it.

**Symptoms in logs:**
- `panic:`, `FATAL`, `ERROR`, or `Exception` in first log lines
- Short log output (container dies before producing many lines)

**Fix:**
```bash
# Check the logs of the previous (crashed) container
kubectl logs <pod-name> -n <namespace> --previous

# Describe the pod for exit code and reason
kubectl describe pod <pod-name> -n <namespace>
```

**Remediation:**
```bash
# If a bad image was pushed, roll back the deployment
kubectl rollout undo deployment/<deployment-name> -n <namespace>

# Verify rollout status
kubectl rollout status deployment/<deployment-name> -n <namespace>
```

### 2. Missing ConfigMap or Secret
Container crashes because an environment variable or mounted file doesn't exist.

**Symptoms in logs:**
- `Error: environment variable X not set`
- `No such file or directory: /etc/secrets/...`
- Exit code 1

**Fix:**
```bash
# Check what config the deployment references
kubectl describe deployment <deployment-name> -n <namespace>

# Verify the secret/configmap exists
kubectl get configmap <name> -n <namespace>
kubectl get secret <name> -n <namespace>
```

### 3. Liveness Probe Misconfiguration
The liveness probe is too aggressive and kills the container before it's ready.

**Symptoms:**
- Pod reaches `Running` state then gets killed
- `Liveness probe failed` in pod events

**Fix:**
```bash
# Patch liveness probe timing
kubectl patch deployment <deployment-name> -n <namespace> --type='json' \
  -p='[{"op":"replace","path":"/spec/template/spec/containers/0/livenessProbe/initialDelaySeconds","value":30}]'
```

### 4. OOMKilled Followed by CrashLoop
Container is running out of memory, getting OOMKilled, then entering CrashLoopBackOff.

**Symptoms:**
- `OOMKilled` reason in previous container state
- Exit code 137

**Fix:**
```bash
# Increase memory limits
kubectl set resources deployment/<deployment-name> -n <namespace> \
  --limits=memory=512Mi --requests=memory=256Mi
```

## Escalation

If rollback does not resolve the issue, or if the deployment has no previous successful revision:
1. Scale the deployment to 0 replicas to stop the crash loop
   ```bash
   kubectl scale deployment <deployment-name> --replicas=0 -n <namespace>
   ```
2. Investigate the application code and image build
3. Page the on-call dev team

## SLO Impact

A CrashLoopBackOff on all replicas causes 100% traffic drop for that service.
Check if a circuit breaker or fallback is active.

