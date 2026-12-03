# Fase 10: prueba de aceptación del flujo completo + medición de límites, en un entorno aislado (ajh-accept).
#   ./scripts/Test-Acceptance.ps1            # aceptación + medición; resultados en logs/aceptacion-*.json
#   ./scripts/Test-Acceptance.ps1 -SkipBenchmark
#   ./scripts/Test-Acceptance.ps1 -Keep      # no destruye el entorno al terminar (para inspeccionarlo)
# Usa una base vacía propia, datos controlados y solo el ATS piloto: no toca tus datos ni sale a internet.
param([switch]$SkipBenchmark, [switch]$Keep)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'BackupCrypto.ps1')
$repoRoot = Split-Path -Parent $PSScriptRoot
Initialize-DockerCli
$compose = @('compose', '-p', 'ajh-accept', '-f', (Join-Path $repoRoot 'docker-compose.yml'), '-f', (Join-Path $repoRoot 'docker-compose.acceptance.yml'))
$api = 'ajh-accept-api-1'
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$output = [ordered]@{ fecha = (Get-Date).ToString('o') }
$exitCode = 0

function Invoke-InApi([string]$Script) {
    $previous = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try { $lines = & docker exec -w /tmp -e PYTHONPATH=/app -e PYTHONDONTWRITEBYTECODE=1 $api python "/tmp/tests_acceptance/$Script" 2>&1 | ForEach-Object { "$_" } }
    finally { $ErrorActionPreference = $previous }
    $json = $lines | Where-Object { $_.StartsWith('{') } | Select-Object -Last 1
    if (-not $json) { throw "$Script no devolvió resultados: $($lines | Select-Object -Last 5)" }
    return @{ Code = $LASTEXITCODE; Data = ($json | ConvertFrom-Json) }
}

Push-Location $repoRoot
try {
    Invoke-DockerQuiet @compose down -v --remove-orphans
    Write-Host 'Levantando el entorno de aceptación aislado (base vacía, ATS piloto, API sin puertos ni tareas)...'
    Invoke-Docker @compose up -d db pilot-ats
    Wait-ContainerHealthy 'ajh-accept-db-1' 180
    Invoke-Docker @compose up -d migrate api
    Wait-ContainerHealthy $api 240
    $tar = Join-Path $env:SystemRoot 'System32\tar.exe'
    & cmd.exe /c "`"$tar`" -cf - -C `"$(Join-Path $repoRoot 'backend')`" --exclude=__pycache__ tests_acceptance | docker exec -i $api tar -xf - -C /tmp"
    if ($LASTEXITCODE -ne 0) { throw 'No se pudieron copiar los scripts de aceptación.' }

    Write-Host 'Prueba de aceptación del flujo completo...'
    $acceptance = Invoke-InApi 'acceptance.py'
    $output['aceptacion'] = $acceptance.Data
    foreach ($s in $acceptance.Data.aceptacion) {
        Write-Host ("  {0} {1} ({2} s) — {3}" -f $(if ($s.ok) { '✓' } else { '✗' }), $s.paso, $s.segundos, $s.detalle)
    }
    if (-not $acceptance.Data.ok) { $exitCode = 1 }

    if (-not $SkipBenchmark) {
        Write-Host 'Medición de límites (5.000 ofertas, 500 correos, CV y tamaños)...'
        $output['limites'] = (Invoke-InApi 'benchmark.py').Data.benchmark
        $output['limites'] | ConvertTo-Json -Depth 6 | Write-Host
    }
    # Búsqueda real: duración y consultas de las ejecuciones registradas en el sistema en uso (solo lectura).
    $id = Get-DbIdentity $repoRoot
    $query = "select json_build_object('ejecuciones', count(*), 'duracion_media_s', round(avg(extract(epoch from finished_at - started_at))::numeric, 1), 'duracion_max_s', round(max(extract(epoch from finished_at - started_at))::numeric, 1), 'consultas_media', round(avg(requests_made)::numeric, 1), 'ofertas_media', round(avg(offers_seen)::numeric, 1)) from discovery_runs where source = 'getonbrd' and status in ('ok', 'partial') and finished_at is not null"
    $output['busqueda_real'] = ((& docker exec ai-job-hunter-db-1 psql -U $id.User -d $id.Db -Atc $query) -join '') | ConvertFrom-Json
}
catch {
    $exitCode = 1
    Write-Warning "Aceptación interrumpida: $($_.Exception.Message)"
    $output['error'] = $_.Exception.Message
}
finally {
    if (-not $Keep) { Invoke-DockerQuiet @compose down -v --remove-orphans; Write-Host 'Entorno de aceptación eliminado.' }
    Pop-Location
    $logs = Join-Path $repoRoot 'logs'
    New-Item -ItemType Directory -Path $logs -Force | Out-Null
    $file = Join-Path $logs "aceptacion-$stamp.json"
    $output | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $file -Encoding UTF8
    Write-Host "Resultados: $file"
}
exit $exitCode
