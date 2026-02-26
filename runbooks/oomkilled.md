# OOMKilled (Out of Memory) Runbook

## Overview

`OOMKilled` (exit code 137) means the Linux kernel's OOM killer terminated the container because
it exceeded its memory `limits` defined in the pod spec. This is NOT an application bug
by itself — it's a resource configuration issue.

## Identification

```bash
# Check if OOMKilled is the reason
kubectl describe pod <pod-name> -n <namespace>
# Look for: Last State: Terminated, Reason: OOMKilled, Exit Code: 137
```

## Root Causes

### 1. Memory Limit Set Too Low
The application's actual memory usage exceeds `spec.containers[].resources.limits.memory`.

**Fix — Increase memory limit:**
```bash
kubectl set resources deployment/<deployment-name> -n <namespace> \
  --limits=memory=1Gi --requests=memory=512Mi
```

### 2. Memory Leak in Application
The application's memory usage grows unbounded over time.

**Symptoms:**
- Pod runs fine initially but OOMKills after hours/days
- Memory usage trending up in Prometheus

**Immediate Fix (buy time):**
```bash
# Rolling restart forces the container to fresh memory state
kubectl rollout restart deployment/<deployment-name> -n <namespace>
```

**Long-term Fix:**
- Profile the application for memory leaks
- Add memory limit alerting threshold before OOMKill level

### 3. Java/JVM Not Respecting Container Limits
JVM versions before JDK 10 don't read container cgroups and allocate memory based on host RAM.

**Symptoms:** Java application OOMKills despite having "enough" memory set

**Fix — Add JVM flags to deployment:**
```bash
kubectl set env deployment/<deployment-name> -n <namespace> \
  JAVA_OPTS="-XX:+UseContainerSupport -XX:MaxRAMPercentage=75.0"
```

### 4. Node Memory Pressure
The node itself is running low on memory, causing the kubelet to evict pods.

**Symptoms:**
- Multiple pods OOMKilled across different deployments
- `kubectl describe node <node-name>` shows `MemoryPressure: True`

**Fix:**
```bash
# Cordon the node (stop new pods scheduling)
kubectl cordon <node-name>

# Drain the node gracefully
kubectl drain <node-name> --ignore-daemonsets --delete-emptydir-data
```

## Recommended Memory Sizing

| App Type         | Request     | Limit       |
|-----------------|-------------|-------------|
| Light API        | 64Mi        | 128Mi       |
| Standard service | 256Mi       | 512Mi       |
| JVM application  | 512Mi       | 1Gi         |
| Data processor   | 1Gi         | 2Gi         |

## Prevention

Add Prometheus alerting rule:
```yaml
- alert: HighMemoryUsage
  expr: container_memory_usage_bytes / container_spec_memory_limit_bytes > 0.85
  for: 5m
  labels:
    severity: warning
```

