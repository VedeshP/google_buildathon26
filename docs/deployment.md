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

### 2.5 AlloyDB free trial cluster

Fastest: run the script. It prompts for a password you choose, creates the free
trial cluster and its 8 vCPU primary instance, and stores the password as the
`alloydb-password` secret:

```powershell
.\infra\gcp\create-alloydb.ps1 -ProjectId mystic-creek-515304-s8
```

Then do step 4 below (AlloyDB Studio). Console alternative:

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

### 2.7 saakshi-api-token (service-to-service secret)

A random string that bazaar-mcp and shop-agent send to saakshi-api (`X-Saakshi-Token`) so only
our own services can write evidence. Nobody types it anywhere else. Generate and store it in one go
(the value is never printed):

```powershell
$t = -join ((48..57)+(65..90)+(97..122) | Get-Random -Count 40 | ForEach-Object {[char]$_}); [IO.File]::WriteAllText("$env:TEMP\sk.txt", $t); gcloud secrets versions add saakshi-api-token --project mystic-creek-515304-s8 --data-file "$env:TEMP\sk.txt"; Remove-Item "$env:TEMP\sk.txt"; Remove-Variable t
```

### 2.8 Razorpay webhook (after the first deploy)

1. Invent a webhook secret (any long random string) and store it:
   `.\infra\gcp\add-secret.ps1 -ProjectId mystic-creek-515304-s8 -Name razorpay-webhook-secret`
2. Razorpay dashboard (Test Mode) → Account & Settings → Webhooks → Add new webhook:
   URL `<bazaar-mcp URL>/webhooks/razorpay`, the same secret, events `payment.captured`,
   `payment.failed`, `refund.processed`.
3. Redeploy so bazaar-mcp picks up the secret: `.\infra\gcp\deploy.ps1 ... -Tag <same tag> -SkipBuild`.

Payments do not depend on the webhook (the rail polls Razorpay); the webhook adds Razorpay's own
events to the live run feed.

### 2.9 Models

`GEMINI_MODEL` (Saakshi: quarantined Guard check, Witness summaries, surrogate replay) and
`AGENT_MODEL` (the demo agents; exact replay re-uses the agent's model). Verified callable in this
project on 20 Nov 2026: `gemini-3.8-flash`, `gemini-3.7-flash`, `gemini-3.5-flash`,
`gemini-3.5-flash-lite`, `gemini-3.1-pro-preview` (the 2.5 family returns 404).

## 3. Deploying

One image (root `Dockerfile`) runs every service; the `SERVICE` env var picks the app
(`saakshi/entrypoint.py`). Cloud Build builds it once into Artifact Registry, then four
Cloud Run services are deployed from it:

```powershell
.\infra\gcp\deploy.ps1 -ProjectId mystic-creek-515304-s8 -GeminiModel <model-id>
```

Add `-PaymentRail razorpay` once the Razorpay secrets are in (it falls back to the mock UPI
switch, and records that it did, if Razorpay cannot be used). `-SkipBuild` redeploys the last image.

What the script configures:

| Service | Identity | Ingress | Key settings |
| --- | --- | --- | --- |
| `mock-upi` | `mock-upi` SA | private (run.invoker for the other 3 SAs) | — |
| `saakshi-api` | `saakshi-api` SA | public | `STORE=alloydb` over Direct VPC egress, `SIGNER=kms`, `ANALYTICS=pubsub`, Vertex Gemini, max 1 instance, 60 min timeout (SSE) |
| `bazaar-mcp` | `bazaar-mcp` SA | public (`/mcp`) | calls saakshi-api with `saakshi-api-token`, mock-upi with an ID token, max 1 instance |
| `shop-agent` | `shop-agent` SA | public | ADK agents on Vertex Gemini |

`--network default --subnet default --vpc-egress private-ranges-only` is Direct VPC egress:
it lets saakshi-api reach AlloyDB's private IP without a Serverless VPC Access connector.
The API creates its tables on startup, so running `schema.sql` by hand is optional.

After deploying, the MCP URL for the Gemini app / Gemini CLI is `<bazaar-mcp URL>/mcp`.

## 4. Checklist

- [ ] gcloud installed, `gcloud init` and application-default login done
- [ ] project created, billing linked, budget alert set
- [ ] `setup.ps1` finished without errors other than "already exists"
- [ ] secrets added: razorpay-key-id, razorpay-key-secret, razorpay-webhook-secret, saakshi-api-token
- [ ] AlloyDB trial cluster created, `alloydb-password` secret added, `schema.sql` run in AlloyDB Studio
- [ ] `bq ls saakshi` shows `case_events` and `eval_runs`
- [ ] `GEMINI_MODEL` chosen (a model ID your project can call on Vertex AI)
- [ ] `deploy.ps1` finished; `<saakshi-api URL>/health` returns `"store": "PostgresStore"`
