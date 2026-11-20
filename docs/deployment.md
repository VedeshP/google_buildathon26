# Saakshi on Google Cloud: deployment runbook

Google-only stack. Region `asia-south1` (Mumbai) for everything, except Gemini,
which is called through Vertex AI's `global` endpoint.

## 1. What runs where

```
                 Gemini app / Gemini CLI          Browser
                          │ HTTPS /mcp               │ HTTPS
                          ▼                          ▼
┌──────────────────────── Google Cloud project ──────────────────────────────────┐
│                                                                                │
│  Cloud Run: bazaar-mcp ─────────► Cloud Run: saakshi-api ◄──── Firebase Hosting│
│  (Bazaar store + MCP server        (Guard, Witness, cases,       (React site)  │
│   + Saakshi middleware)             live run events)                           │
│        │          │                   │   │    │    │                          │
│        │          ▼                   │   │    │    └──► Vertex AI (Gemini)    │
│        │   Cloud Run: mock-upi        │   │    └──────► Cloud KMS (Ed25519)    │
│        │   (private)                  │   └──► Pub/Sub ──► BigQuery            │
│        ▼                              ▼                                        │
│  Secret Manager (Razorpay keys)   AlloyDB (case files, orders, disputes)       │
│                                    via private IP + Direct VPC egress          │
│                                                                                │
│  Cloud Run: shop-agent (our ADK agent) ──► Vertex AI, calls bazaar-mcp         │
│  Cloud Build + Artifact Registry build every image. Logging + Trace observe.   │
└────────────────────────────────────────────────────────────────────────────────┘
                          │ HTTPS (test keys)
                          ▼
                 Razorpay test mode (outside Google; sandbox only)
```

| Cloud Run service | Code | Public? | Talks to |
| --- | --- | --- | --- |
| `saakshi-api` | `saakshi/api/` | yes (website reads it; write endpoints need a token) | AlloyDB, KMS, Pub/Sub, Vertex AI, BigQuery |
| `bazaar-mcp` | `demo/bazaar/` + `demo/mcp_server/` | yes (Gemini app needs a public HTTPS URL) | saakshi-api, mock-upi, Razorpay, AlloyDB |
| `mock-upi` | `saakshi/rails/mock_upi.py` | **no** (only bazaar-mcp and saakshi-api may call it) | nothing |
| `shop-agent` | `demo/agents/shopping/` | yes (website chat) | Vertex AI, bazaar-mcp |

## 2. One-time setup

### 2.1 Install and sign in (your laptop)

```powershell
winget install --id Google.CloudSDK -e
```

Open a new terminal, then:

```powershell
gcloud init
```

```powershell
gcloud auth application-default login
```

The second login gives local code (ADK, google-genai, BigQuery client) your
credentials through Application Default Credentials, so no Gemini API key is needed.

### 2.2 Project and billing (console, manual)

1. Create a project at console.cloud.google.com (for example `saakshi-buildathon`).
   AlloyDB's free trial is one per project, only for projects that never used AlloyDB.
2. Link a billing account (buildathon credits, if you have them).
3. Billing → Budgets & alerts → create a budget (for example ₹2,000) with email
   alerts at 50 / 90 / 100 %.

### 2.3 Run the setup script

```powershell
.\infra\gcp\setup.ps1 -ProjectId saakshi-buildathon
```

It is safe to re-run. It enables the APIs, creates the Artifact Registry repo,
service accounts and roles, empty secrets, the KMS signing key, the BigQuery
dataset and tables, the Pub/Sub topic with its BigQuery subscription, and the
private-services-access range that AlloyDB needs.

### 2.4 Add secret values (you type them, nothing is stored on disk)

```powershell
.\infra\gcp\add-secret.ps1 -ProjectId saakshi-buildathon -Name razorpay-key-id
```

Repeat for `razorpay-key-secret`, `razorpay-webhook-secret`, `alloydb-password`
(after 2.5) and `saakshi-api-token` (any long random string).

### 2.5 AlloyDB free trial cluster (console, manual)

1. AlloyDB → Create cluster → **Free trial cluster**.
2. Cluster ID `saakshi`, region `asia-south1`, network `default`.
   The private services access range `alloydb-psa` is already set up by the script.
3. Set the `postgres` password, then store it with `add-secret.ps1 -Name alloydb-password`.
4. When the cluster is ready: AlloyDB → `saakshi` → **AlloyDB Studio** → sign in as
   `postgres` → paste and run `infra/schema.sql`.

Trial limits to remember: 30 days, then 15 days of grace before deletion; no backups;
8 vCPU fixed. Local development keeps using Postgres in Docker with the same SQL.

### 2.6 Firebase Hosting (when the website exists)

```powershell
npm install -g firebase-tools
```

```powershell
firebase login
```

Add Firebase to the same GCP project in the Firebase console, then
`firebase init hosting` inside `web/`.

## 3. Deploying a service

Each service has a Dockerfile under `infra/docker/`. Cloud Build builds it, stores the
image in Artifact Registry and Cloud Run runs it. The deploy scripts come with each
service; the pattern is:

```powershell
gcloud run deploy saakshi-api --source . --region asia-south1 `
  --service-account saakshi-api@PROJECT.iam.gserviceaccount.com `
  --network default --subnet default --vpc-egress private-ranges-only `
  --set-secrets RAZORPAY_KEY_ID=razorpay-key-id:latest `
  --set-env-vars GOOGLE_GENAI_USE_VERTEXAI=TRUE,GOOGLE_CLOUD_LOCATION=global `
  --allow-unauthenticated
```

`--network/--subnet/--vpc-egress` is Direct VPC egress: it lets the service reach
AlloyDB's private IP without a Serverless VPC Access connector.

## 4. Checklist

- [ ] gcloud installed, `gcloud init` and application-default login done
- [ ] project created, billing linked, budget alert set
- [ ] `setup.ps1` finished without errors other than "already exists"
- [ ] secrets added: razorpay-key-id, razorpay-key-secret, razorpay-webhook-secret, saakshi-api-token
- [ ] AlloyDB trial cluster created, `alloydb-password` secret added, `schema.sql` run in AlloyDB Studio
- [ ] `bq ls saakshi` shows `case_events` and `eval_runs`
