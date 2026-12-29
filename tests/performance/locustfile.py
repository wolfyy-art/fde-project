"""
Controlled Locust performance test for Pharmacy Expiry Rescue API.

Usage:
    pip install -e ".[perf]"
    locust -f tests/performance/locustfile.py --host=http://localhost:8000
"""

from locust import HttpUser, between, task


class PharmacyOwnerUser(HttpUser):
    wait_time = between(1, 3)

    @task(3)
    def check_health(self):
        self.client.get("/api/v1/health")

    @task(2)
    def list_bills(self):
        self.client.get("/api/v1/bills")

    @task(2)
    def list_near_expiry(self):
        self.client.get("/api/v1/expiry/near")

    @task(1)
    def scrape_metrics(self):
        self.client.get("/metrics")
