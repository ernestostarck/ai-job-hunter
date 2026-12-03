# Auditoría de vulnerabilidades conocidas (fase 9).
#   ./scripts/Audit-Dependencies.ps1          # dependencias Python (pip-audit), npm (npm audit) e imágenes (Trivy: sistema base)
# Requiere internet para descargar las bases de vulnerabilidades. No envía tu código ni tus datos: solo la lista de
# paquetes (pip-audit consulta la base pública de PyPI/OSV) y las bases de Trivy se descargan a un volumen local.
# Resultado: resumen en pantalla y en logs/auditoria-*.log; código de salida 1 si hay vulnerabilidades con arreglo.
param([switch]$SkipImages)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'BackupCrypto.ps1')
$repoRoot = Split-Path -Parent $PSScriptRoot
Start-ScriptLog $repoRoot 'auditoria'
Initialize-DockerCli
$findings = [ordered]@{}
$scan = Join-Path ([IO.Path]::GetTempPath()) 'ajh-scan'
try {
    Write-Host '1/3 Dependencias Python (pip-audit)...'
    $previous = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    $req = Join-Path $repoRoot 'backend\requirements.txt'
    $pip = & docker run --rm -v "${req}:/req/requirements.txt:ro" python:3.12-slim sh -c 'pip install -q --root-user-action=ignore pip-audit >/dev/null 2>&1 && pip-audit -r /req/requirements.txt --progress-spinner off --format json' 2>$null
    $ErrorActionPreference = $previous
    $pipJson = ($pip -join '') | ConvertFrom-Json
    $findings['python'] = @($pipJson.dependencies | Where-Object { $_.vulns.Count -gt 0 } | ForEach-Object { "$($_.name) $($_.version): $(($_.vulns | ForEach-Object { $_.id }) -join ', ')" })

    Write-Host '2/3 Dependencias npm (npm audit)...'
    Push-Location (Join-Path $repoRoot 'frontend')
    $previous = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    $npm = (& npm audit --json 2>$null) -join '' | ConvertFrom-Json
    $ErrorActionPreference = $previous
    Pop-Location
    $findings['npm'] = @($npm.vulnerabilities.PSObject.Properties | ForEach-Object { "$($_.Name): $($_.Value.severity)" })

    if (-not $SkipImages) {
        Write-Host '3/3 Imágenes Docker (Trivy, vulnerabilidades HIGH/CRITICAL con arreglo disponible)...'
        New-Item -ItemType Directory -Path $scan -Force | Out-Null
        foreach ($image in 'ai-job-hunter-backend:local', 'ai-job-hunter-web:latest') {
            $tar = Join-Path $scan (($image -replace '[:/]', '_') + '.tar')
            Invoke-Docker save $image -o $tar
            $previous = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
            $out = (& docker run --rm -v "${scan}:/scan:ro" -v ajh-trivy-cache:/root/.cache aquasec/trivy:latest image --quiet --input "/scan/$(Split-Path $tar -Leaf)" --severity HIGH,CRITICAL --ignore-unfixed --scanners vuln --format json 2>$null) -join ''
            $ErrorActionPreference = $previous
            $result = $out | ConvertFrom-Json
            $findings[$image] = @($result.Results | ForEach-Object { $_.Vulnerabilities } | Where-Object { $_ } |
                ForEach-Object { "$($_.PkgName) $($_.InstalledVersion) -> $($_.FixedVersion): $($_.VulnerabilityID) ($($_.Severity))" } | Sort-Object -Unique)
        }
    }
}
finally {
    Remove-Item -LiteralPath $scan -Recurse -Force -ErrorAction SilentlyContinue
}
$total = 0
foreach ($key in $findings.Keys) {
    $items = $findings[$key]
    $total += $items.Count
    Write-Host ("{0}: {1}" -f $key, $(if ($items.Count) { "$($items.Count) vulnerabilidades" } else { 'sin vulnerabilidades conocidas' }))
    $items | Select-Object -First 15 | ForEach-Object { Write-Host "   - $_" }
}
if ($total) { Write-Host 'Para corregir: actualiza las versiones fijadas (requirements.txt / package-lock.json) o reconstruye las imágenes (./scripts/Update-Local.ps1).' }
Stop-Transcript | Out-Null
exit $(if ($total) { 1 } else { 0 })
