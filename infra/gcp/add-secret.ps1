<#
.SYNOPSIS
  Adds a new version to a Secret Manager secret. You type the value; it is never
  echoed, logged or left on disk (a temp file is written without a trailing
  newline and deleted immediately).

.EXAMPLE
  .\infra\gcp\add-secret.ps1 -ProjectId saakshi-buildathon -Name razorpay-key-id
#>
param(
    [Parameter(Mandatory = $true)][string]$ProjectId,
    [Parameter(Mandatory = $true)][string]$Name
)

$secure = Read-Host -AsSecureString "Value for $Name"
$bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
$tmp = [IO.Path]::GetTempFileName()
try {
    $plain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
    if ([string]::IsNullOrEmpty($plain)) { throw "Empty value, nothing added." }
    [IO.File]::WriteAllText($tmp, $plain)
    $plain = $null
    gcloud secrets versions add $Name --project $ProjectId --data-file $tmp
    if ($LASTEXITCODE -eq 0) { Write-Host "Added a new version of $Name." -ForegroundColor Green }
}
finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
    Remove-Item $tmp -Force -ErrorAction SilentlyContinue
}
