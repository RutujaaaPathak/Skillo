# Starts the practice copy on whatever network this computer is on now.
# Run it again after changing Wi-Fi: the address is different on each network.
Set-Location (Join-Path $PSScriptRoot '..')

function Test-Docker { docker info *> $null; $LASTEXITCODE -eq 0 }
if (-not (Test-Docker)) {
    Write-Host 'Starting Docker Desktop. This can take a minute or two...'
    Start-Process "$env:ProgramFiles\Docker\Docker\Docker Desktop.exe"
    $until = (Get-Date).AddMinutes(5)
    while (-not (Test-Docker)) {
        if ((Get-Date) -gt $until) { Write-Host 'Docker did not start. Open Docker Desktop and try again.' -ForegroundColor Red; exit 1 }
        Start-Sleep 3
    }
}

$net = Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway -and $_.NetAdapter.Status -eq 'Up' } |
    Sort-Object { $_.NetIPv4Interface.InterfaceMetric } | Select-Object -First 1
if (-not $net) { Write-Host 'This computer is not on a network. Connect to Wi-Fi first.' -ForegroundColor Red; exit 1 }
$env:DEMO_IP = @($net.IPv4Address)[0].IPAddress
$site = "https://$($env:DEMO_IP):8443"

Write-Host 'Starting Skillo...'
docker compose --progress quiet -p skillo-trial -f compose.yaml -f demo/demo.yaml up -d
if ($LASTEXITCODE -ne 0) { Write-Host 'Skillo did not start. The reason is above.' -ForegroundColor Red; exit 1 }

$ready = $false
foreach ($try in 1..30) {
    curl.exe -sk -f -o NUL "$site/api/security/health"
    if ($LASTEXITCODE -eq 0) { $ready = $true; break }
    Start-Sleep 2
}
if (-not $ready) { Write-Host 'Skillo started but does not answer yet. Wait a minute and run this again.' -ForegroundColor Red; exit 1 }

Write-Host "`nSkillo is ready. Open this on both devices:`n" -ForegroundColor Green
Write-Host "    $site`n" -ForegroundColor Cyan
Write-Host "Both devices must be on this network: $($net.NetProfile.Name)"
Start-Process $site
