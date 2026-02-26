# ImagePullBackOff / ErrImagePull Runbook

## Overview

`ImagePullBackOff` means Kubernetes cannot pull the container image from the registry.
Kubernetes retries with exponential backoff (hence "BackOff").

## Identification

```bash
kubectl describe pod <pod-name> -n <namespace>
# Look for Events like:
#   Failed to pull image "myregistry/myapp:latest": ...
#   Error: ErrImagePull
```

## Root Causes

### 1. Image Tag Doesn't Exist
The specified tag (e.g., `v2.1.0`) was never pushed to the registry.

**Fix:**
```bash
# Roll back to the last known-good image tag
kubectl set image deployment/<deployment-name> \
  <container-name>=<registry>/<image>:<known-good-tag> \
  -n <namespace>

# Verify rollout
kubectl rollout status deployment/<deployment-name> -n <namespace>
```

### 2. Wrong Registry URL
Typo or incorrect registry hostname in the image field.

**Fix:**
```bash
# Update the image to the correct registry
kubectl set image deployment/<deployment-name> \
  <container-name>=correct.registry.io/<image>:<tag> \
  -n <namespace>
```

### 3. Missing imagePullSecret
Private registry requires authentication credentials that aren't configured.

```bash
# Create the image pull secret (requires registry credentials)
kubectl create secret docker-registry regcred \
  --docker-server=<registry-url> \
  --docker-username=<username> \
  --docker-password=<password> \
  -n <namespace>

# Patch deployment to use the secret
kubectl patch deployment <deployment-name> -n <namespace> \
  --type='json' \
  -p='[{"op":"add","path":"/spec/template/spec/imagePullSecrets","value":[{"name":"regcred"}]}]'
```

### 4. Network Issue / Registry Down
The node cannot reach the container registry (firewall, DNS, registry outage).

```bash
# Check if registry is reachable from within a debug pod
kubectl run debug --image=busybox --rm -it --restart=Never -- \
  wget -q -O- https://<registry-url>/v2/

# If the registry is down, roll back to the previous revision
kubectl rollout undo deployment/<deployment-name> -n <namespace>
```

### 5. Rate Limiting (Docker Hub)
Anonymous Docker Hub pulls are rate-limited (100 pulls/6h per IP).

**Fix:** Use authenticated pulls or mirror images to a private registry.

## Quick Rollback Command

When in doubt, roll back:
```bash
kubectl rollout undo deployment/<deployment-name> -n <namespace>
kubectl rollout status deployment/<deployment-name> -n <namespace>
```

## Prevention

- Always pin image tags (never use `:latest` in production)
- Use a private registry mirror to avoid rate limits and network dependencies
- Pre-pull critical images with a DaemonSet

