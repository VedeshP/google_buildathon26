<#
.SYNOPSIS
  Start the whole Saakshi stack on localhost, each service in its own PowerShell window.

    mock-upi     http://localhost:8090
    saakshi-api  http://localhost:8000   (docs at /docs)
    bazaar-mcp   http://localhost:8080   (MCP at /mcp)
    shop-agent   http://localhost:8070   (POST /chat)

  Reads .env from the repo root (copy .env.example). STORE=memory needs nothing else;
  STORE=postgres needs `docker compose -f infra/docker-compose.yml up -d` first.
#>
param([switch]$NoAgents)

$Root = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$Py = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Py)) { throw "Create the venv first: py -3.11 -m venv .venv; .venv\Scripts\python -m pip install -e "".[dev,agents,cloud]""" }

$services = @(
    @{ Name = "mock-upi";    Args = "-m uvicorn saakshi.rails.mock_upi:app --port 8090" },
    @{ Name = "saakshi-api"; Args = "-m uvicorn saakshi.api.main:app --port 8000" },
    @{ Name = "bazaar-mcp";  Args = "-m uvicorn demo.mcp_server.server:app --port 8080" }
)
if (-not $NoAgents) { $services += @{ Name = "shop-agent"; Args = "-m uvicorn demo.agents.service:app --port 8070" } }

foreach ($s in $services) {
    $cmd = "`$Host.UI.RawUI.WindowTitle = '$($s.Name)'; Set-Location '$Root'; & '$Py' $($s.Args)"
    Start-Process powershell -ArgumentList "-NoExit", "-Command", $cmd | Out-Null
    Write-Host "started $($s.Name)"
    Start-Sleep -Milliseconds 800
}
Write-Host "`nHealth checks: http://localhost:8000/health  http://localhost:8080/health  http://localhost:8090/health"
