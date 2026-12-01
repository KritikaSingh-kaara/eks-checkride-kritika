# EKS Checkride: SaaS Traffic Spikes (namespace-scoped)

A small, stateless, **two-service** Flask app on the **existing shared EKS cluster**:

- **frontend** (2 Pods) is exposed through the **shared ALB** (Ingress group `checkride`) and calls the backend
- **backend** (2 to 4 Pods) is internal only (ClusterIP); it does the CPU work and is scaled by the **HPA**
- **Service communication:** frontend → `http://backend` (Kubernetes DNS → backend ClusterIP Service → ready backend Pods)
- **CI/CD:** GitHub Actions (OIDC) → Amazon ECR → image tag written to Git → **Argo CD** deploys

The app is deliberately tiny. The project is about how EKS runs, exposes, observes and scales it.

## Repository layout

```
app/                         one image, two roles (SERVICE_ROLE=frontend|backend)
  app.py                     /health, /ready (both) · /, /heavy (frontend) · /info, /work (backend)
  Dockerfile
k8s/                         Kustomize folder synced by Argo CD
  kustomization.yaml         namespace, labels, ConfigMap generator, image + tag
  app-config.env             ConfigMap values (log level, prefix, CPU work per request)
  frontend.yaml              Deployment (2 replicas) + ClusterIP Service
  backend.yaml               Deployment (replicas owned by HPA) + ClusterIP Service
  ingress.yaml               shared ALB via group.name=checkride → frontend Service
  hpa.yaml                   backend HPA: CPU 60%, min 2 / max 4
.github/workflows/
  build-push.yml             test → build → push to ECR (OIDC) → update image tag in Git
argocd/application.yaml      reference only: what the platform's Argo CD Application looks like
loadtest/locustfile.py       peak-hours traffic profile
docs/DEMO.md                 demo script, failure drills, troubleshooting, incident note
```

## Values from Infra (already filled in)

| Item | Value |
|---|---|
| Namespace | `kritika-singh` (2 vCPU / 3 GiB quota, LimitRange defaults) |
| ECR repository | `783764579167.dkr.ecr.ap-south-1.amazonaws.com/checkride/kritika-singh` |
| CI role | `eks-checkride-shared-kritika-singh-cicd` (Infra creates it after you share your GitHub repo) |
| Argo CD | existing; AppProject `kritika-singh`; login via `./install-argocd.sh forward` → https://localhost:8080 |
| Ingress | class `alb`, shared group `checkride`, internet-facing, target-type ip, path `/kritika-singh`, HTTP only |
| Secrets (optional) | SecretStore `aws-secrets-manager`, path `checkride/kritika/*` (see k8s/optional-externalsecret.yaml) |
| Node hours | weekdays 14:00–22:00 IST until 8 Dec; finish tests by 21:45 |

Still to fill in: `<org>/<repo>` in `argocd/application.yaml` (your GitHub repository).

## Step 1: Check the environment (first node window, 14:00–21:45 IST)

```bash
aws sts get-caller-identity
aws eks update-kubeconfig --name <cluster-name> --region ap-south-1
kubectl auth can-i create deployments -n kritika-singh
kubectl auth can-i create hpa -n kritika-singh
kubectl get resourcequota,limitrange -n kritika-singh
kubectl top pods -n kritika-singh     # MUST work for HPA; if it fails, tell Infra immediately
```

## Step 2: Local test (optional, only for checking; the demo must run on EKS)

```bash
cd app && docker build -t checkride-app:local .
docker network create chk
docker run -d --name backend  --network chk -e SERVICE_ROLE=backend  -e STARTUP_DELAY_SECONDS=0 checkride-app:local
docker run -d --name frontend --network chk -e SERVICE_ROLE=frontend -e BACKEND_URL=http://backend:8080 \
  -e STARTUP_DELAY_SECONDS=0 -p 8080:8080 checkride-app:local
curl localhost:8080/        # shows frontend_pod and backend_pod
curl localhost:8080/heavy
```

## Step 3: CI (GitHub Actions → ECR)

1. GitHub → Settings → Secrets and variables → Actions → **Variables**:
   `AWS_ROLE_ARN` (from Infra) and `ECR_REPOSITORY` (`checkride/kritika-singh`).
2. Push a change under `app/` (or **Run workflow**).
3. The workflow tests both roles, builds, pushes `checkride/kritika-singh:<short-sha>`, and commits the new tag to `k8s/kustomization.yaml`.

## Step 4: CD (existing Argo CD)

Infra points the Argo CD Application at this repo's `k8s/` folder. Then:

```bash
kubectl get deploy,pods,svc,ingress,hpa -n kritika-singh
kubectl describe ingress checkride-app -n kritika-singh
curl http://<shared-alb-dns>/kritika-singh/      # frontend_pod + backend_pod = services talking
```

## Step 5: Load test and observe

Follow **docs/DEMO.md**.

## Sizing (2 vCPU / 3 GiB quota)

| Setting | Value | Why |
|---|---|---|
| CPU request / limit (each Pod) | 100m / 250m | small requests leave room to scale |
| Memory request / limit | 128Mi / 256Mi | well within 3 GiB |
| frontend replicas | 2 (fixed) | it only forwards requests |
| backend HPA min / max | 2 / 4 | 6 Pods × 250m = 1.5 vCPU of 2 vCPU |
| Rolling update | maxSurge 0, maxUnavailable 1 | no extra Pod during updates, so the quota never rejects a rollout |
| CPU target | 60% of request | headroom while new Pods start |
| Scale-down window | 120 s | avoids flapping |

If HPA does not scale enough, raise `HEAVY_ITERATIONS` in `k8s/app-config.env` (Git change, no rebuild) or add Locust users.
