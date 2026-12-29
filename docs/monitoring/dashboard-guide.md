# Monitoring & Dashboard Guide (FDE Requirement 8)

## Stack Components

The observability stack is defined separately in `docker-compose.monitoring.yml` and connects to the shared `pharmacy-net` Docker network:

1. **Prometheus** (`prom/prometheus:v2.54.1`) — scrapes FastAPI `/metrics`, cAdvisor, and Node Exporter every 15s.
2. **Grafana** (`grafana/grafana:11.2.2`) — pre-provisioned with Prometheus datasource and the **Pharmacy Expiry Rescue — API & Infra Overview** dashboard.
3. **cAdvisor** (`gcr.io/cadvisor/cadvisor:v0.49.1`) — container CPU and memory usage.
4. **Node Exporter** (`prom/node-exporter:v1.8.2`) — host CPU and memory usage.

## Starting & Stopping

```bash
# Start application + monitoring together
docker compose -f docker-compose.yml -f docker-compose.monitoring.yml up -d

# Or start monitoring separately (after app network exists)
docker compose -f docker-compose.monitoring.yml up -d

# Stop monitoring only
docker compose -f docker-compose.monitoring.yml down
```

## Access URLs & Local Defaults

| Tool | URL | Default Local Credentials |
|------|-----|---------------------------|
| FastAPI Metrics | http://localhost:8000/metrics | None (internal/local) |
| Prometheus | http://localhost:9090 | None |
| Grafana | http://localhost:3000 | `admin` / `admin` (override via `GF_SECURITY_ADMIN_USER` / `GF_SECURITY_ADMIN_PASSWORD`) |
| cAdvisor | http://localhost:8080 | None |
| Node Exporter | http://localhost:9100/metrics | None |

## Provisioned Dashboard Panels

Located in Grafana folder **Pharmacy Expiry Rescue**:
1. API Availability (`up{job="pharmacy-api"}`)
2. Database Health (`pharmacy_db_up`)
3. Pending Human Reviews (`pharmacy_pending_reviews`)
4. HTTP Error Rate (`5xx / total`)
5. HTTP Request Volume (req/s)
6. HTTP Request Latency p95 (s)
7. Bill Uploads & Extractions
8. Claim Drafts, Approvals & Exports
9. Container CPU Usage (cAdvisor)
10. Container Memory Usage (bytes)
11. Host CPU Usage % (Node Exporter)
12. Host Memory Available (bytes)

## Privacy & Cardinality Rules

Prometheus labels are strictly low-cardinality enum values (`file_type`, `outcome`, `path`, `source`, `action`, `target`). Never add medicine names, batch numbers, invoice IDs, customer names, file paths, or API keys as labels.

## Troubleshooting

- **Prometheus target `DOWN`:** Verify the `api` container is healthy on network `pharmacy-net` (`docker compose ps`).
- **Grafana shows "No Data":** Open Prometheus (`http://localhost:9090/targets`) and confirm scrape targets are `UP`. Wait 15–30s after first traffic.
- **Windows Docker Desktop cAdvisor/Node Exporter limits:** Some Linux host `/rootfs` paths behave differently under Docker Desktop WSL2; verify full host metrics on a Linux Docker host.
