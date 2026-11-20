<#
.SYNOPSIS
  Creates the AlloyDB free trial cluster 'saakshi' and its primary instance, and
  stores the postgres password in Secret Manager (secret 'alloydb-password').

  You type the password once; it is not echoed and not kept in shell history.
  Takes roughly 10-20 minutes in total (cluster, then instance).

.EXAMPLE
  .\infra\gcp\create-alloydb.ps1 -ProjectId mystic-creek-515304-s8
#>
param(
    [Parameter(Mandatory = $true)][string]$ProjectId,
    [string]$Region = "asia-south1",
    [string]$Cluster = "saakshi",
    [string]$Instance = "saakshi-primary"
)

$ErrorActionPreference = "Stop"

$pw1 = Read-Host -AsSecureString "New postgres password (min 8 chars; save it in your password manager)"
$pw2 = Read-Host -AsSecureString "Repeat password"
$b1 = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($pw1)
$b2 = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($pw2)
$tmp = [IO.Path]::GetTempFileName()
try {
    $plain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($b1)
    if ($plain -ne [Runtime.InteropServices.Marshal]::PtrToStringBSTR($b2)) { throw "Passwords do not match." }
    if ($plain.Length -lt 8) { throw "Password must be at least 8 characters." }

    Write-Host "`n==> Creating free trial cluster '$Cluster' in $Region (several minutes)..." -ForegroundColor Cyan
    gcloud alloydb clusters create $Cluster --project $ProjectId --region $Region `
        --subscription-type TRIAL --network default --allocated-ip-range-name alloydb-psa `
        --password $plain
    if ($LASTEXITCODE -ne 0) { throw "Cluster creation failed (see the error above)." }

    Write-Host "`n==> Saving the password to Secret Manager (alloydb-password)..." -ForegroundColor Cyan
    [IO.File]::WriteAllText($tmp, $plain)
    $plain = $null
    gcloud secrets versions add alloydb-password --project $ProjectId --data-file $tmp | Out-Null
    if ($LASTEXITCODE -ne 0) { Write-Warning "Could not save the secret. Run add-secret.ps1 -Name alloydb-password later." }
}
finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($b1)
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($b2)
    Remove-Item $tmp -Force -ErrorAction SilentlyContinue
}

Write-Host "`n==> Creating primary instance '$Instance' (8 vCPU basic, the free trial size; several more minutes)..." -ForegroundColor Cyan
gcloud alloydb instances create $Instance --project $ProjectId --region $Region --cluster $Cluster `
    --instance-type PRIMARY --cpu-count 8 --availability-type ZONAL
if ($LASTEXITCODE -ne 0) { throw "Instance creation failed (see the error above). The cluster exists; rerun only this step." }

$ip = gcloud alloydb instances describe $Instance --project $ProjectId --region $Region --cluster $Cluster --format "value(ipAddress)"
Write-Host "`nDone." -ForegroundColor Green
Write-Host "Instance URI : projects/$ProjectId/locations/$Region/clusters/$Cluster/instances/$Instance"
Write-Host "Private IP   : $ip"
Write-Host "Next: Console -> AlloyDB -> $Cluster -> AlloyDB Studio -> sign in as postgres -> run infra\schema.sql"
