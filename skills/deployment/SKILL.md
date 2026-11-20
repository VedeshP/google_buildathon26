---
name: deployment
description: Google Cloud deployment of Saakshi (Cloud Run services, AlloyDB, BigQuery via Pub/Sub, Vertex AI Gemini, Cloud KMS, Secret Manager, Artifact Registry, Firebase Hosting). Load when writing Dockerfiles, deploy scripts, cloud config, or code that talks to a Google Cloud service.
---

# Deployment (Google Cloud only)

Human runbook: `docs/deployment.md`. Setup script: `infra/gcp/setup.ps1`.

## Fixed choices

| Need | Service | Notes for code |
| --- | --- | --- |
| Compute | Cloud Run (4 services: `saakshi-api`, `bazaar-mcp`, `mock-upi`, `shop-agent`) | Listen on `$PORT`. Stateless; anything that must survive goes to AlloyDB. |
| Case files, orders, disputes | AlloyDB for PostgreSQL | `google-cloud-alloydb-connector[asyncpg]`, `ip_type="PRIVATE"`. Local dev uses Docker Postgres through `DATABASE_URL`. Same SQL (`infra/schema.sql`). |
| Events, metrics, eval runs | BigQuery dataset `saakshi` | Never write rows directly from the request path. Publish JSON to Pub/Sub topic `case-events`; a BigQuery subscription writes to `case_events` using the table schema. Eval runs write to `eval_runs` with the BigQuery client. |
| LLM | Vertex AI Gemini | `GOOGLE_GENAI_USE_VERTEXAI=TRUE`, `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION=global`. No API keys on Cloud Run; the service account has `roles/aiplatform.user`. |
| Signing | Cloud KMS key `case-signer` (keyring `saakshi`, `asia-south1`), `EC_SIGN_ED25519` | PureEdDSA: send the **raw bytes** of the case hash as `data`, not a digest. Signature is 64 raw bytes; store base64. Local: Ed25519 key from `cryptography`. Same `Signer` interface. |
| Secrets | Secret Manager | Mounted as env vars with `--set-secrets`. Code reads `os.environ` only. |
| Images | Cloud Build + Artifact Registry repo `saakshi` | `gcloud run deploy --source`. |
| Website | Firebase Hosting | Static Vite build. Calls Cloud Run URLs directly (CORS on saakshi-api); SSE goes straight to Cloud Run, not through Hosting rewrites. |
| Observability | Cloud Logging, Cloud Trace | Log JSON to stdout. ADK traces export to Cloud Trace. |

## Service-to-service auth

- `mock-upi` is private. Callers fetch a Google ID token for its URL
  (`google.oauth2.id_token.fetch_id_token`) and send `Authorization: Bearer`.
- `bazaar-mcp` → `saakshi-api` sends `X-Saakshi-Token` (secret `saakshi-api-token`).
- `bazaar-mcp` is public because the Gemini app needs a public HTTPS URL; MCP-level
  auth (bearer token or OAuth) is enforced in the app.

## Service accounts

`saakshi-api`, `bazaar-mcp`, `shop-agent`, `mock-upi`, one per service. Roles are
granted in `infra/gcp/setup.ps1`; add a role there, never ad hoc in the console.

## Region

`asia-south1` for all resources. Gemini via `global`.
