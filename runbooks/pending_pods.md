# Pending Pods Runbook

## Overview

A pod stuck in `Pending` state means Kubernetes cannot schedule it onto any node.
The pod exists but hasn't started running yet.

## Identification

```bash
kubectl get pods -n <namespace> | grep Pending
kubectl describe pod <pod-name> -n <namespace>
# Look at the "Events" section at the bottom for the reason
```

## Common Events and Fixes

### "Insufficient cpu" or "Insufficient memory"
No node has enough available resources to fit this pod.

```bash
# Check node resource availability
kubectl describe nodes | grep -A5 "Allocated resources"

# Fix Option A: Scale down other deployments to free resources
kubectl scale deployment <other-app> --replicas=1 -n <namespace>

# Fix Option B: Reduce the pending pod's resource requests
kubectl set resources deployment/<deployment-name> -n <namespace> \
  --requests=cpu=100m,memory=128Mi
```

### "0/N nodes are available: N node(s) had untolerated taint"
The pod's tolerations don't match any node's taints.

```bash
# Check node taints
kubectl describe nodes | grep Taints

# Add toleration to deployment (patch)
kubectl patch deployment <deployment-name> -n <namespace> --type='json' \
  -p='[{"op":"add","path":"/spec/template/spec/tolerations","value":[{"key":"dedicated","operator":"Exists","effect":"NoSchedule"}]}]'
```

### "Unschedulable: 0/N nodes matched node affinity"
nodeAffinity or nodeSelector is too restrictive.

```bash
# Remove nodeSelector temporarily to unblock scheduling
kubectl patch deployment <deployment-name> -n <namespace> --type='json' \
  -p='[{"op":"remove","path":"/spec/template/spec/nodeSelector"}]'
```

### "PersistentVolumeClaim not found" or PVC Pending
The pod is waiting for a PersistentVolume to be provisioned.

```bash
kubectl get pvc -n <namespace>
kubectl describe pvc <pvc-name> -n <namespace>
```

## Escalation

If no fix is available and the cluster is truly out of capacity:
1. Alert the platform/infrastructure team to add nodes
2. Consider scaling down non-critical workloads
3. Check cloud provider autoscaler logs (if using cluster-autoscaler)

