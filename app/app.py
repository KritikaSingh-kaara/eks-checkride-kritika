"""
Small stateless Flask app for the EKS Checkride, with TWO services built from ONE image.

SERVICE_ROLE=frontend  -> exposed through the shared ALB; calls the backend inside the cluster
SERVICE_ROLE=backend   -> internal only (ClusterIP); does the CPU work; scaled by HPA

Why two services? The checkride asks for "application components and service
communication": the frontend reaches the backend at http://backend through Kubernetes DNS.

Endpoints (both roles)
  /health   liveness probe  - "is the process alive?"
  /ready    readiness probe - "can this Pod take traffic now?"
Frontend
  /         calls backend /info and shows both Pod names (proof the services talk)
  /heavy    asks the backend to do CPU work (used by the load test)
Backend
  /info     backend details
  /work     CPU-intensive work (drives HPA)

Settings come from environment variables (ConfigMap): change them in Git, no rebuild.
"""
import hashlib
import json
import logging
import os
import socket
import time
import urllib.error
import urllib.request
import uuid

from flask import Blueprint, Flask, g, jsonify, request

ROLE = os.getenv("SERVICE_ROLE", "frontend")
APP_NAME = os.getenv("APP_NAME", "eks-checkride-app")
APP_VERSION = os.getenv("APP_VERSION", "dev")
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
APP_PREFIX = os.getenv("APP_PREFIX", "").rstrip("/")          # e.g. /kritika-singh on the shared ALB
BACKEND_URL = os.getenv("BACKEND_URL", "http://backend").rstrip("/")
BACKEND_TIMEOUT = float(os.getenv("BACKEND_TIMEOUT_SECONDS", "10"))
HEAVY_ITERATIONS = int(os.getenv("HEAVY_ITERATIONS", "20000"))
STARTUP_DELAY_SECONDS = float(os.getenv("STARTUP_DELAY_SECONDS", "3"))

POD = socket.gethostname()
STARTED_AT = time.time()

logging.basicConfig(level=LOG_LEVEL, format="%(message)s")
log = logging.getLogger(f"{APP_NAME}-{ROLE}")

app = Flask(__name__)
bp = Blueprint("routes", __name__)


class BackendError(Exception):
    pass


def burn_cpu(iterations: int) -> str:
    """Repeated hashing = predictable CPU work per request."""
    digest = b"eks-checkride"
    for _ in range(iterations):
        digest = hashlib.sha256(digest).digest()
    return digest.hex()[:12]


def call_backend(path: str) -> dict:
    """Service-to-service call: http://backend is resolved by Kubernetes DNS
    to the backend ClusterIP Service, which load-balances to ready backend Pods."""
    req = urllib.request.Request(f"{BACKEND_URL}{path}",
                                 headers={"X-Request-ID": g.request_id})
    try:
        with urllib.request.urlopen(req, timeout=BACKEND_TIMEOUT) as resp:
            return json.loads(resp.read().decode())
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        raise BackendError(str(exc)) from exc


@app.before_request
def start_request():
    g.start = time.perf_counter()
    g.request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))


@app.after_request
def log_request(response):
    # Structured JSON log line to stdout (collected by the platform, e.g. CloudWatch).
    # Never log passwords, tokens or personal data.
    if not request.path.endswith(("/health", "/ready")):
        log.info(json.dumps({
            "app": APP_NAME, "role": ROLE, "version": APP_VERSION, "pod": POD,
            "request_id": g.request_id, "method": request.method, "path": request.path,
            "status": response.status_code,
            "latency_ms": round((time.perf_counter() - g.start) * 1000, 1),
        }))
    response.headers["X-Request-ID"] = g.request_id
    return response


@app.errorhandler(BackendError)
def backend_unavailable(exc):
    log.error(json.dumps({"role": ROLE, "pod": POD, "request_id": g.request_id,
                          "error": "backend_unavailable", "backend_url": BACKEND_URL,
                          "detail": str(exc)}))
    return jsonify(error="backend unavailable", backend_url=BACKEND_URL, frontend_pod=POD), 502


# ---------- both roles ----------
@bp.get("/health")
def health():
    # Liveness: only fails if this process itself is broken (never because of the backend).
    return jsonify(status="alive", role=ROLE, pod=POD)


@bp.get("/ready")
def ready():
    # Readiness: "not ready" until start-up work is finished.
    if time.time() - STARTED_AT < STARTUP_DELAY_SECONDS:
        return jsonify(status="starting", role=ROLE, pod=POD), 503
    return jsonify(status="ready", role=ROLE, pod=POD)


# ---------- frontend ----------
@bp.get("/")
def index():
    if ROLE != "frontend":
        return info()
    backend = call_backend("/info")
    return jsonify(message="Hello from Amazon EKS - demo", app=APP_NAME, version=APP_VERSION,
                   frontend_pod=POD, backend_pod=backend.get("pod"))


@bp.get("/heavy")
def heavy():
    if ROLE != "frontend":
        return work()
    t0 = time.perf_counter()
    result = call_backend(f"/work?n={request.args.get('n', HEAVY_ITERATIONS)}")
    return jsonify(frontend_pod=POD, backend=result,
                   total_ms=round((time.perf_counter() - t0) * 1000, 1))


# ---------- backend ----------
@bp.get("/info")
def info():
    return jsonify(role=ROLE, app=APP_NAME, version=APP_VERSION, pod=POD)


@bp.get("/work")
def work():
    iterations = min(int(request.args.get("n", HEAVY_ITERATIONS)), 2_000_000)
    t0 = time.perf_counter()
    result = burn_cpu(iterations)
    return jsonify(pod=POD, iterations=iterations, result=result,
                   cpu_ms=round((time.perf_counter() - t0) * 1000, 1))


# Routes at "/" (used by probes and by frontend->backend calls) and, if set,
# under APP_PREFIX (used by path-based routing on the shared ALB).
app.register_blueprint(bp)
if APP_PREFIX:
    app.register_blueprint(bp, url_prefix=APP_PREFIX, name="prefixed")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080)
