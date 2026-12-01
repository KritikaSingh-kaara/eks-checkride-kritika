# Demo script, failure drills and troubleshooting

Run everything between **2:00 PM and 9:45 PM IST** (worker-node window).
Namespace: `kritika-singh` (replace with yours).

## Before the demo: open these

```bash
# T1: HPA decisions (backend)
kubectl get hpa backend -n kritika-singh -w
# T2: Pods appearing / becoming Ready
kubectl get pods -n kritika-singh -o wide -w
# T3: live CPU (saturation)
watch -n 5 kubectl top pods -n kritika-singh
# T4: events in time order
kubectl get events -n kritika-singh --sort-by=.lastTimestamp -w
```
Browser tabs: app URL (http://<shared-alb-dns>/kritika-singh/), Locust UI (http://localhost:8089, run on your laptop), Argo CD (https://localhost:8080), GitHub Actions.

Note: there is no CloudWatch container-log collection on this cluster. Logs come from `kubectl logs`, evidence from Events.

## 15-minute demonstration

| Min | Show | Say |
|---|---|---|
| 0–2 | Argo CD Synced/Healthy; `kubectl get all -n kritika-singh` | "Git is the source of truth. 2 frontend and 2 backend Pods at baseline." |
| 2–3 | `curl <url>/kritika-singh/` twice | "frontend_pod and backend_pod change between calls: the frontend reaches the backend through Kubernetes DNS and the Service load-balances." |
| 3–5 | Small change in `app/` → push → GitHub Actions → new tag commit → Argo CD rollout | "CI builds and pushes with OIDC; CD is GitOps." |
| 5–10 | Start Locust (peak-hours shape) + T1–T4 | Golden signals: traffic (RPS) up, backend CPU up, HPA 2→4, new Pods Ready, p95 latency settles, errors low. |
| 10–11 | Traffic drops | "After 120 s, HPA removes Pods one by one." |
| 11–14 | One failure drill (below) | "Observe → correlate → isolate → test one change → verify." |
| 14–15 | `kubectl delete pod <backend-pod>` | "The Deployment restores the desired state by itself." |

## Argo CD access (from Infra)

```bash
./install-argocd.sh forward        # script provided by Infra; keep this terminal open
# then open https://localhost:8080 and log in with your own account
# Project: kritika-singh  -> shows Synced/OutOfSync and Healthy/Degraded
```

## Failure drills (practise all four)

**Drill 1: service communication broken**
1. In `k8s/frontend.yaml`, set `BACKEND_URL` to `http://backend-wrong`, commit, push.
2. Symptom: the app returns **502 backend unavailable**.
3. Evidence:
   ```bash
   kubectl logs deploy/frontend -n kritika-singh | tail     # "backend_unavailable" + DNS error
   kubectl get svc,endpoints -n kritika-singh                # the real Service is "backend"
   ```
4. Fix: revert the commit and verify `curl <url>/kritika-singh/` works.

**Drill 2: readiness failing (Running but not Ready)**
1. In `k8s/backend.yaml`, change readinessProbe path `/ready` → `/readyz`, commit.
2. Symptom: one old backend Pod is replaced by a new one that stays `0/1 Running`; the rollout stops there (maxSurge 0, maxUnavailable 1), so **the remaining old Pod keeps serving** and readiness keeps users away from the broken one.
3. Evidence: `kubectl describe pod <new-pod>` → `Readiness probe failed: HTTP probe failed with statuscode: 404`.
4. Fix: revert the commit.

**Drill 3: bad image (ImagePullBackOff)**
1. Set `newTag: does-not-exist` in `k8s/kustomization.yaml`, commit.
2. Evidence: `kubectl describe pod` → `Failed to pull image ... not found`.
3. Fix: revert the commit.

**Drill 4: manual change undone by Argo CD (self-heal)**
Needs `syncPolicy.automated.selfHeal: true` on your Application (ask Infra).
1. `kubectl scale deploy/frontend --replicas=1 -n kritika-singh` (a change made outside Git).
2. Argo CD shows **OutOfSync**, then puts it back to 2 replicas from Git.
3. Say: "Git is the source of truth; drift is corrected automatically."

### Incident note template
```
Symptom:     what users / dashboards showed, and when
Evidence:    events, describe output, logs, metrics (with timestamps)
Cause:       the first failing layer and why
Fix:         the one change made (Git commit) and how recovery was verified
Prevention:  e.g. CI test for config, PR review, readiness path tested
```

## Troubleshooting cheat sheet

| Symptom | Commands | Usual cause |
|---|---|---|
| HPA shows `<unknown>` | `kubectl describe hpa backend`, `kubectl top pods` | Metrics Server unavailable, or no CPU requests |
| Pod Pending | `kubectl describe pod` (Events) | quota exceeded, insufficient node CPU, policy rejection |
| CrashLoopBackOff | `kubectl logs <pod> --previous` | app error, bad config, OOMKilled |
| ImagePullBackOff | `kubectl describe pod` | wrong image/tag, ECR pull permission |
| Running but not Ready | `kubectl describe pod`, `kubectl get endpoints` | probe path/port wrong, app still starting |
| 502 from the app | frontend logs, `kubectl get endpoints backend` | backend down, wrong BACKEND_URL |
| Ingress has no address | `kubectl describe ingress` | wrong class/annotations, controller issue (Infra) |
| Argo CD OutOfSync | Argo CD UI | manual change (drift) or commit not yet synced |

## Evidence to capture (screenshots)

- `curl` output showing frontend_pod and backend_pod
- GitHub Actions run, ECR image list, Git commit with new tag, Argo CD sync
- `kubectl get hpa backend` before / during / after the spike; Pods 2 → 4 → 2
- `kubectl top pods` at peak; Locust charts (RPS, p50/p95, failures)
- Each failure drill: symptom, evidence, recovery
