"""
Locust load test: reproduces the "peak business hours" traffic spike.

Run (web UI with live charts for RPS, p50/p95 latency and failures):
    pip install locust
    locust -f loadtest/locustfile.py --host http://<shared-alb-dns>

Headless with a ramp profile (see LoadShape below):
    locust -f loadtest/locustfile.py --host http://<shared-alb-dns> --headless --csv results/run1

Set APP_PREFIX if your app is routed under a path on the shared ALB (default /kritika-singh).
"""
import os

from locust import HttpUser, LoadTestShape, between, task

PREFIX = os.getenv("APP_PREFIX", "/kritika-singh").rstrip("/")


class Customer(HttpUser):
    wait_time = between(0.5, 1.5)

    @task(4)
    def heavy(self):
        # CPU-intensive request -> raises Pod CPU -> HPA adds Pods
        self.client.get(f"{PREFIX}/heavy", name="/heavy")

    @task(1)
    def home(self):
        self.client.get(f"{PREFIX}/", name="/")


class PeakHoursShape(LoadTestShape):
    """Normal traffic -> spike -> sustained peak -> back to normal (~11 min)."""
    stages = [
        {"until": 60,  "users": 5,  "spawn_rate": 5},    # normal morning traffic
        {"until": 180, "users": 60, "spawn_rate": 1},    # peak-hour ramp-up
        {"until": 480, "users": 60, "spawn_rate": 1},    # sustained peak: watch HPA scale out
        {"until": 660, "users": 5,  "spawn_rate": 5},    # traffic drops: watch scale-in
    ]

    def tick(self):
        run_time = self.get_run_time()
        for stage in self.stages:
            if run_time < stage["until"]:
                return stage["users"], stage["spawn_rate"]
        return None
