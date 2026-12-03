# Run the backend test suite inside the running API container (tests are not part of the production image).
# Usage: ./scripts/Test-Local.ps1
$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
$env:DOCKER_CONFIG = Join-Path ([IO.Path]::GetTempPath()) 'ai-job-hunter-docker-cli'
$env:DOCKER_HOST = 'npipe:////./pipe/docker_engine'
$backend = Join-Path $repoRoot 'backend'
$previous = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
try {
    & docker exec ai-job-hunter-api-1 rm -rf /tmp/tests 2>&1 | Out-Null
    # The container filesystem is read-only; /tmp is a tmpfs, so stream the files in with tar (cmd keeps bytes intact).
    & cmd.exe /c "tar -cf - -C `"$backend`" --exclude=__pycache__ tests | docker exec -i ai-job-hunter-api-1 tar -xf - -C /tmp"
    if ($LASTEXITCODE -ne 0) { throw 'No se pudieron copiar los tests al contenedor (¿está corriendo la API?).' }
    & docker exec -w /tmp -e PYTHONPATH=/app -e PYTHONDONTWRITEBYTECODE=1 ai-job-hunter-api-1 python -m unittest discover -s /tmp/tests -t /tmp -v 2>&1 | ForEach-Object { "$_" }
    $code = $LASTEXITCODE
    & docker exec ai-job-hunter-api-1 rm -rf /tmp/tests 2>&1 | Out-Null
}
finally { $ErrorActionPreference = $previous }
if ($code -ne 0) { Write-Host 'Hay tests fallidos.' -ForegroundColor Red } else { Write-Host 'Todos los tests pasaron.' -ForegroundColor Green }
exit $code
