# High CPU Usage Runbook

## Overview

High CPU usage in a pod can degrade response times, cause timeouts, and trigger throttling
when CPU limits are set. Unlike memory, exceeding CPU limits does NOT kill the container —
it throttles it, causing slowness.

## Identification

```bash
# Check real-time CPU usage
kubectl top pods -n <namespace>
kubectl top pods -n <namespace> --sort-by=cpu

# Describe pod for CPU limits
kubectl describe pod <pod-name> -n <namespace>
```

## Root Causes

### 1. CPU Limits Set Too Low (Throttling)
Kubernetes throttles the container at the CPU limit, causing slow response without crashing.

**Symptoms:**
- High latency but pod is `Running`
- `container_cpu_cfs_throttled_seconds_total` metric is high

**Fix — Scale out or increase limits:**
```bash
# Option A: Scale horizontally (preferred)
kubectl scale deployment <deployment-name> --replicas=5 -n <namespace>

# Option B: Increase CPU limits
kubectl set resources deployment/<deployment-name> -n <namespace> \
  --limits=cpu=1000m --requests=cpu=500m
```

### 2. Traffic Spike
A sudden increase in traffic is saturating CPU across all replicas.

**Fix — Horizontal scaling:**
```bash
kubectl scale deployment <deployment-name> --replicas=<desired> -n <namespace>
```

**Long-term Fix:** Configure Horizontal Pod Autoscaler (HPA):
```bash
kubectl autoscale deployment <deployment-name> -n <namespace> \
  --cpu-percent=70 --min=2 --max=10
```

### 3. Infinite Loop / Hot Spin
A bug causes a goroutine, thread, or process to spin at 100% CPU.

**Symptoms:**
- One replica at 100% CPU, others normal
- CPU usage doesn't correlate with traffic

**Fix:**
```bash
# Rolling restart to clear the stuck instance
kubectl rollout restart deployment/<deployment-name> -n <namespace>
```

### 4. Runaway Cron Job or Background Worker
A scheduled job or background worker is consuming excessive CPU.

**Fix:**
```bash
# Identify and delete the offending pod
kubectl delete pod <pod-name> -n <namespace>

# If it's a CronJob
kubectl delete cronjob <cronjob-name> -n <namespace>
```

## HPA Configuration (Recommended)

```yaml
apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata:
  name: my-app-hpa
spec:
  scaleTargetRef:
    apiVersion: apps/v1
    kind: Deployment
    name: my-app
  minReplicas: 2
  maxReplicas: 10
  metrics:
  - type: Resource
    resource:
      name: cpu
      target:
        type: Utilization
        averageUtilization: 70
```

