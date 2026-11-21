<#
.SYNOPSIS
  One-time Google Cloud setup for Saakshi. Safe to re-run: "already exists" warnings are fine.

.EXAMPLE
  .\infra\gcp\setup.ps1 -ProjectId saakshi-buildathon

.NOTES
  Needs: gcloud installed, `gcloud init` done, billing linked to the project.
  Does NOT create the AlloyDB cluster (do that in the console as a free trial
  cluster, see docs/deployment.md 2.5) and never touches secret values.
#>
param(
    [Parameter(Mandatory = $true)][string]$ProjectId,
    [string]$Region = "asia-south1"
)

$ErrorActionPreference = "Continue"
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")

function Write-Step([string]$Message) { Write-Host "`n==> $Message" -ForegroundColor Cyan }

function Invoke-Cloud([string]$What, [scriptblock]$Command) {
    & $Command
    if ($LASTEXITCODE -ne 0) {
        Write-Warning "$What exited with $LASTEXITCODE (fine if the resource already exists)"
    }
}

# ------------------------------------------------------------------ project
Write-Step "Project $ProjectId, region $Region"
gcloud config set project $ProjectId | Out-Null
gcloud config set run/region $Region | Out-Null
$ProjectNumber = (gcloud projects describe $ProjectId --format "value(projectNumber)")
if (-not $ProjectNumber) { throw "Cannot read project $ProjectId. Check the ID and that you are signed in." }
Write-Host "Project number: $ProjectNumber"

# ------------------------------------------------------------------ APIs
Write-Step "Enabling APIs (takes a minute or two)"
$Apis = @(
    "run.googleapis.com", "cloudbuild.googleapis.com", "artifactregistry.googleapis.com",
    "alloydb.googleapis.com", "compute.googleapis.com", "servicenetworking.googleapis.com",
    "bigquery.googleapis.com", "pubsub.googleapis.com", "secretmanager.googleapis.com",
    "cloudkms.googleapis.com", "aiplatform.googleapis.com", "iam.googleapis.com",
    "cloudtrace.googleapis.com", "logging.googleapis.com",
    "firebase.googleapis.com", "firebasehosting.googleapis.com", "modelarmor.googleapis.com"
)
Invoke-Cloud "enable APIs" { gcloud services enable @Apis }

# ------------------------------------------------------------------ images
Write-Step "Artifact Registry repo 'saakshi'"
Invoke-Cloud "artifact repo" {
    gcloud artifacts repositories create saakshi --repository-format docker --location $Region `
        --description "Saakshi container images"
}

# `gcloud run deploy --source` builds with the Compute Engine default service account.
$ComputeSa = "$ProjectNumber-compute@developer.gserviceaccount.com"
Invoke-Cloud "run.builder for Cloud Build" {
    gcloud projects add-iam-policy-binding $ProjectId --member "serviceAccount:$ComputeSa" `
        --role roles/run.builder --condition None --quiet | Out-Null
}

# ------------------------------------------------------------------ service accounts
Write-Step "Service accounts and roles"
$Roles = @{
    "saakshi-api" = @(
        "roles/alloydb.client", "roles/serviceusage.serviceUsageConsumer",
        "roles/secretmanager.secretAccessor", "roles/pubsub.publisher",
        "roles/aiplatform.user", "roles/bigquery.dataViewer", "roles/bigquery.jobUser", "roles/modelarmor.user",
        "roles/cloudtrace.agent", "roles/logging.logWriter"
    )
    "bazaar-mcp"  = @(
        "roles/alloydb.client", "roles/serviceusage.serviceUsageConsumer",
        "roles/secretmanager.secretAccessor", "roles/pubsub.publisher",
        "roles/cloudtrace.agent", "roles/logging.logWriter"
    )
    "shop-agent"  = @(
        "roles/aiplatform.user", "roles/secretmanager.secretAccessor",
        "roles/cloudtrace.agent", "roles/logging.logWriter"
    )
    "mock-upi"    = @("roles/logging.logWriter")
}
foreach ($sa in $Roles.Keys) {
    $email = "$sa@$ProjectId.iam.gserviceaccount.com"
    Invoke-Cloud "service account $sa" {
        gcloud iam service-accounts create $sa --display-name "Saakshi $sa"
    }
    foreach ($role in $Roles[$sa]) {
        Invoke-Cloud "$sa -> $role" {
            gcloud projects add-iam-policy-binding $ProjectId --member "serviceAccount:$email" `
                --role $role --condition None --quiet | Out-Null
        }
    }
}
# mock-upi stays private; run.invoker on it is granted to callers after its first deploy:
#   gcloud run services add-iam-policy-binding mock-upi --member serviceAccount:bazaar-mcp@... --role roles/run.invoker

# ------------------------------------------------------------------ secrets (empty; values via add-secret.ps1)
Write-Step "Secret Manager secrets (names only)"
$Secrets = @("razorpay-key-id", "razorpay-key-secret", "razorpay-webhook-secret",
             "alloydb-password", "saakshi-api-token")
foreach ($s in $Secrets) {
    Invoke-Cloud "secret $s" { gcloud secrets create $s --replication-policy automatic }
}

# ------------------------------------------------------------------ KMS signing key
Write-Step "Cloud KMS keyring 'saakshi' and Ed25519 key 'case-signer'"
Invoke-Cloud "keyring" { gcloud kms keyrings create saakshi --location $Region }
Invoke-Cloud "signing key" {
    gcloud kms keys create case-signer --keyring saakshi --location $Region `
        --purpose asymmetric-signing --default-algorithm ec-sign-ed25519 --protection-level software
}
foreach ($role in @("roles/cloudkms.signerVerifier", "roles/cloudkms.publicKeyViewer")) {
    Invoke-Cloud "kms $role" {
        gcloud kms keys add-iam-policy-binding case-signer --keyring saakshi --location $Region `
            --member "serviceAccount:saakshi-api@$ProjectId.iam.gserviceaccount.com" --role $role | Out-Null
    }
}

# ------------------------------------------------------------------ BigQuery
Write-Step "BigQuery dataset 'saakshi' and tables"
Invoke-Cloud "dataset" { bq --location $Region mk --dataset "${ProjectId}:saakshi" }
Invoke-Cloud "case_events" {
    bq mk --table --time_partitioning_field ts "${ProjectId}:saakshi.case_events" `
        (Join-Path $RepoRoot "infra\bigquery\case_events.json")
}
Invoke-Cloud "eval_runs" {
    bq mk --table --time_partitioning_field ts "${ProjectId}:saakshi.eval_runs" `
        (Join-Path $RepoRoot "infra\bigquery\eval_runs.json")
}

# ------------------------------------------------------------------ Pub/Sub -> BigQuery
Write-Step "Pub/Sub topic 'case-events' with a BigQuery subscription"
Invoke-Cloud "pubsub service agent" { gcloud beta services identity create --service pubsub.googleapis.com | Out-Null }
$PubsubAgent = "service-$ProjectNumber@gcp-sa-pubsub.iam.gserviceaccount.com"
Invoke-Cloud "pubsub agent -> bigquery.dataEditor" {
    gcloud projects add-iam-policy-binding $ProjectId --member "serviceAccount:$PubsubAgent" `
        --role roles/bigquery.dataEditor --condition None --quiet | Out-Null
}
Invoke-Cloud "topic" { gcloud pubsub topics create case-events }
Invoke-Cloud "bigquery subscription" {
    gcloud pubsub subscriptions create case-events-to-bq --topic case-events `
        --bigquery-table "${ProjectId}:saakshi.case_events" --use-table-schema --drop-unknown-fields
}

# ------------------------------------------------------------------ network for AlloyDB private IP
Write-Step "VPC 'default' and private services access for AlloyDB"
gcloud compute networks describe default --format "value(name)" 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) {
    Invoke-Cloud "default network" { gcloud compute networks create default --subnet-mode auto }
}
Invoke-Cloud "psa range" {
    gcloud compute addresses create alloydb-psa --global --purpose VPC_PEERING `
        --prefix-length 16 --network default
}
Invoke-Cloud "psa peering" {
    gcloud services vpc-peerings connect --service servicenetworking.googleapis.com `
        --ranges alloydb-psa --network default
}

# ------------------------------------------------------------------ done
Write-Step "Done. Manual steps left:"
Write-Host @"
 1. Add secret values:   .\infra\gcp\add-secret.ps1 -ProjectId $ProjectId -Name razorpay-key-id
                         (repeat for razorpay-key-secret, razorpay-webhook-secret, saakshi-api-token)
 2. AlloyDB console:     Create cluster -> Free trial cluster, id 'saakshi', region $Region, network 'default'
 3. Store the password:  .\infra\gcp\add-secret.ps1 -ProjectId $ProjectId -Name alloydb-password
 4. AlloyDB Studio:      run infra\schema.sql as postgres
 5. Check:               bq ls saakshi    and    gcloud kms keys list --keyring saakshi --location $Region
"@
