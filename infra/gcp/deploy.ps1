<#
.SYNOPSIS
  Build with Cloud Build and deploy all five Cloud Run services (4 backend + website).

.EXAMPLE
  .\infra\gcp\deploy.ps1 -ProjectId mystic-creek-515304-s8 -GeminiModel gemini-3.8-flash -AgentModel gemini-3.5-flash-lite -PaymentRail razorpay
  .\infra\gcp\deploy.ps1 ... -Tag v1 -SkipBuild        # redeploy an image already built with tag v1
  .\infra\gcp\deploy.ps1 ... -Tag v1 -BuildOnly        # only build and push the backend image

.NOTES
  Needs setup.ps1 and create-alloydb.ps1 done, and the saakshi-api-token secret added.
  Services: mock-upi (private), saakshi-api, bazaar-mcp, shop-agent, saakshi-web (public).
  saakshi-api and bazaar-mcp run as a single instance (in-memory live events and demo state).
#>
param(
    [Parameter(Mandatory = $true)][string]$ProjectId,
    [string]$GeminiModel = "gemini-3.8-flash",
    [string]$AgentModel = "",
    [string]$Region = "asia-south1",
    [ValidateSet("mock", "razorpay")][string]$PaymentRail = "mock",
    [string]$Tag = (Get-Date -Format "yyyyMMdd-HHmmss"),
    [switch]$SkipBuild,
    [switch]$BuildOnly,
    [switch]$SkipWeb
)

# gcloud writes progress to stderr; with "Stop", Windows PowerShell would treat that as a failure.
# Every gcloud call is checked with Assert-Ok (exit code) instead.
$ErrorActionPreference = "Continue"
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$Image = "$Region-docker.pkg.dev/$ProjectId/saakshi/saakshi:$Tag"
$WebImage = "$Region-docker.pkg.dev/$ProjectId/saakshi/saakshi-web:$Tag"
if (-not $AgentModel) { $AgentModel = $GeminiModel }
function Get-Sa([string]$n) { "$n@$ProjectId.iam.gserviceaccount.com" }
function Write-Step([string]$m) { Write-Host "`n==> $m" -ForegroundColor Cyan }
function Assert-Ok([string]$what) { if ($LASTEXITCODE -ne 0) { throw "$what failed (exit $LASTEXITCODE)" } }
function Test-Secret([string]$name) {
    $v = gcloud secrets versions list $name --project $ProjectId --filter "state=ENABLED" --format "value(name)" 2>$null
    return [bool]$v
}
function Get-Url([string]$svc) { gcloud run services describe $svc --project $ProjectId --region $Region --format "value(status.url)" }

# ------------------------------------------------------------------ build backend image
if (-not $SkipBuild) {
    Write-Step "Building $Image with Cloud Build (a few minutes)"
    gcloud builds submit $RepoRoot --project $ProjectId --region $Region --tag $Image
    Assert-Ok "Cloud Build"
}
if ($BuildOnly) { Write-Host "Built $Image"; return }

# ------------------------------------------------------------------ preflight
Write-Step "Preflight"
if (-not (Test-Secret "saakshi-api-token")) { throw "Add the saakshi-api-token secret first (see docs/deployment.md)." }
if (-not (Test-Secret "alloydb-password")) { throw "alloydb-password secret is empty. Run create-alloydb.ps1 first." }
$Razorpay = ""
if ($PaymentRail -eq "razorpay") {
    if (-not ((Test-Secret "razorpay-key-id") -and (Test-Secret "razorpay-key-secret"))) {
        throw "PaymentRail razorpay needs razorpay-key-id and razorpay-key-secret secrets."
    }
    $Razorpay = ",RAZORPAY_KEY_ID=razorpay-key-id:latest,RAZORPAY_KEY_SECRET=razorpay-key-secret:latest"
}
$RazorpayX = ""
if (Test-Secret "razorpayx-account-number") { $RazorpayX = ",RAZORPAYX_ACCOUNT_NUMBER=razorpayx-account-number:latest" }
$Webhook = ""
if (Test-Secret "razorpay-webhook-secret") { $Webhook = ",RAZORPAY_WEBHOOK_SECRET=razorpay-webhook-secret:latest" }
else { Write-Warning "razorpay-webhook-secret is empty: /webhooks/razorpay will reject events until you add it and redeploy." }

$AlloyUri = "projects/$ProjectId/locations/$Region/clusters/saakshi/instances/saakshi-primary"
$KmsVersion = "projects/$ProjectId/locations/$Region/keyRings/saakshi/cryptoKeys/case-signer/cryptoKeyVersions/1"
$Vertex = "GOOGLE_GENAI_USE_VERTEXAI=TRUE,GOOGLE_CLOUD_PROJECT=$ProjectId,GOOGLE_CLOUD_LOCATION=global,GEMINI_MODEL=$GeminiModel"

# ------------------------------------------------------------------ mock-upi (private)
Write-Step "Deploying mock-upi (private)"
gcloud run deploy mock-upi --project $ProjectId --region $Region --image $Image `
    --service-account (Get-Sa "mock-upi") --no-allow-unauthenticated `
    --set-env-vars "SERVICE=mock-upi,MOCK_RAIL_DELAY_MS=300" --min-instances 1 --max-instances 1 --memory 512Mi --quiet
Assert-Ok "deploy mock-upi"
$MockUrl = Get-Url "mock-upi"
# website URL for approval links (exists after the first full deploy; stable afterwards)
$WebUrlKnown = (gcloud run services describe saakshi-web --project $ProjectId --region $Region --format "value(status.url)" 2>$null)
foreach ($caller in @("bazaar-mcp", "shop-agent", "saakshi-api")) {
    gcloud run services add-iam-policy-binding mock-upi --project $ProjectId --region $Region `
        --member "serviceAccount:$(Get-Sa $caller)" --role roles/run.invoker --quiet | Out-Null
}

# ------------------------------------------------------------------ saakshi-api
Write-Step "Deploying saakshi-api (AlloyDB over private IP, KMS signing, Pub/Sub -> BigQuery)"
gcloud run deploy saakshi-api --project $ProjectId --region $Region --image $Image `
    --service-account (Get-Sa "saakshi-api") --allow-unauthenticated `
    --network default --subnet default --vpc-egress private-ranges-only `
    --set-env-vars "SERVICE=api,STORE=alloydb,ALLOYDB_INSTANCE_URI=$AlloyUri,ALLOYDB_IP_TYPE=PRIVATE,SIGNER=kms,KMS_KEY_VERSION=$KmsVersion,ANALYTICS=pubsub,PUBSUB_TOPIC=case-events,MODEL_ARMOR_TEMPLATE=projects/$ProjectId/locations/$Region/templates/saakshi-pi,PENDING_TTL_MIN=1440,$Vertex" `
    --set-secrets "ALLOYDB_PASSWORD=alloydb-password:latest,SAAKSHI_API_TOKEN=saakshi-api-token:latest" `
    --min-instances 1 --max-instances 1 --timeout 3600 --memory 1Gi --quiet
Assert-Ok "deploy saakshi-api"
$ApiUrl = Get-Url "saakshi-api"

# ------------------------------------------------------------------ bazaar-mcp
Write-Step "Deploying bazaar-mcp (public MCP endpoint at /mcp, Razorpay webhook at /webhooks/razorpay)"
gcloud run deploy bazaar-mcp --project $ProjectId --region $Region --image $Image `
    --service-account (Get-Sa "bazaar-mcp") --allow-unauthenticated `
    --set-env-vars "SERVICE=mcp,SAAKSHI_API_URL=$ApiUrl,MOCK_UPI_URL=$MockUrl,MOCK_UPI_AUTH=idtoken,PAYMENT_RAIL=$PaymentRail,RAZORPAY_MODE=checkout,WEB_URL=$WebUrlKnown,BAZAAR_DEFAULT_SCENARIO=free_play" `
    --set-secrets "SAAKSHI_API_TOKEN=saakshi-api-token:latest$Razorpay$Webhook$RazorpayX" `
    --min-instances 1 --max-instances 1 --timeout 600 --memory 1Gi --quiet
Assert-Ok "deploy bazaar-mcp"
$McpUrl = Get-Url "bazaar-mcp"

# ------------------------------------------------------------------ shop-agent
Write-Step "Deploying shop-agent (our hosted ADK agents)"
gcloud run deploy shop-agent --project $ProjectId --region $Region --image $Image `
    --service-account (Get-Sa "shop-agent") --allow-unauthenticated `
    --set-env-vars "SERVICE=agents,SAAKSHI_API_URL=$ApiUrl,BAZAAR_URL=$McpUrl,BAZAAR_MCP_URL=$McpUrl/mcp,MOCK_UPI_URL=$MockUrl,MOCK_UPI_AUTH=idtoken,PAYMENT_RAIL=$PaymentRail,RAZORPAY_MODE=checkout,AGENT_MODEL=$AgentModel,$Vertex" `
    --set-secrets "SAAKSHI_API_TOKEN=saakshi-api-token:latest$Razorpay$RazorpayX" `
    --max-instances 2 --timeout 600 --memory 1Gi --quiet
Assert-Ok "deploy shop-agent"
$AgentUrl = Get-Url "shop-agent"

# ------------------------------------------------------------------ website
$WebUrl = "(skipped)"
if (-not $SkipWeb) {
    Write-Step "Building the website against the deployed URLs"
    $WebDir = Join-Path $RepoRoot "web"
    @"
VITE_SAAKSHI_API_URL=$ApiUrl
VITE_BAZAAR_URL=$McpUrl
VITE_AGENTS_URL=$AgentUrl
"@ | Set-Content -Encoding ascii (Join-Path $WebDir ".env.production")
    Push-Location $WebDir
    try {
        npm install --no-audit --no-fund | Out-Null
        npm run build
        Assert-Ok "web build"
    } finally { Pop-Location }
    gcloud builds submit $WebDir --project $ProjectId --region $Region --tag $WebImage
    Assert-Ok "web image build"
    Write-Step "Deploying saakshi-web"
    gcloud run deploy saakshi-web --project $ProjectId --region $Region --image $WebImage `
        --allow-unauthenticated --port 8080 --max-instances 2 --memory 256Mi --quiet
    Assert-Ok "deploy saakshi-web"
    $WebUrl = Get-Url "saakshi-web"
}

Write-Step "Deployed"
Write-Host "website     : $WebUrl"
Write-Host "saakshi-api : $ApiUrl      ($ApiUrl/health, $ApiUrl/docs)"
Write-Host "bazaar-mcp  : $McpUrl/mcp  (MCP URL for the Gemini app / Gemini CLI)"
Write-Host "webhook     : $McpUrl/webhooks/razorpay  (paste into Razorpay test-mode webhooks)"
Write-Host "shop-agent  : $AgentUrl"
Write-Host "mock-upi    : $MockUrl     (private)"
