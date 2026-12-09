# Proposed deployment (reference; nothing is deployed)

Local and demo: `docker compose up --build` (README). For production the same images map to:

| Component | AWS | Notes |
|-----------|-----|-------|
| frontend | S3 + CloudFront (static build) or the nginx image on ECS | `/api` routed to the ALB; SSE needs buffering off and idle timeout > `SSE_MAX_SECONDS` (300 s) |
| backend | ECS Fargate service behind an ALB | stateless; `alembic upgrade head` as a one-off task before rollout |
| worker | separate ECS Fargate service (same image, `python -m travel.worker`) | scale on queue depth; safe to run N replicas (`SKIP LOCKED` + leases) |
| MCP server | ECS service, **private** (only the backend reaches it) | no public listener |
| PostgreSQL | RDS PostgreSQL Multi-AZ, automated backups, PITR | replaces compose `db` |
| Documents | S3 bucket (private, SSE-KMS) replacing the file functions in `services/documents.py` | SHA-256 + size stay in the DB |
| Secrets | Secrets Manager → task env (`JWT_SECRET`, `LLM_API_KEY`, DB URL) | rotate JWT secret with a key-id plan |
| Provider | the real supplier API over HTTPS; the mock is never deployed | `PROVIDER_BASE_URL`/`PROVIDER_TOKEN` |
| Observability | CloudWatch Logs (structured, no PII/tokens), metrics: job lag, booking `unknown` count, 409 rate, SSE connections | alarms on dead jobs and old `unknown` bookings |
| Network | private subnets for tasks/RDS, ALB public, WAF in front, TLS via ACM | |

Evolution when load grows (each is a localized change, not a configuration switch): SQS instead of the Postgres queue,
per-item versions instead of per-trip, shared rate limiting (Redis/ElastiCache) for the assistant,
event-table pruning, real IdP (OIDC) replacing seeded users.

Not covered: IaC (Terraform/CDK) — deliberately omitted because it could not be verified here.
