# Plain $args (not an advanced param block) so flags like -d are not parsed as -Debug.
$ComposeArguments = $args
$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
$exitCode = 0
$previousDockerConfig = $env:DOCKER_CONFIG
$previousDockerHost = $env:DOCKER_HOST
# Use an isolated CLI config so Docker never reads the user's locked-down
# %USERPROFILE%\.docker config. Pin this local project to Docker Desktop's standard
# Windows named pipe instead of depending on a context stored in that locked config.
# G-F.3: ese DOCKER_CONFIG es una carpeta temporal PRIVADA (la CLI carga plugins desde ella); se reutiliza la del
# script que llama o se crea una propia que se elimina al terminar.
. (Join-Path $PSScriptRoot 'PrivateTemp.ps1')

try {
    Initialize-AjhDockerConfig
    $env:DOCKER_HOST = 'npipe:////./pipe/docker_engine'
    Push-Location $repoRoot
    try {
        docker compose @ComposeArguments
        $exitCode = $LASTEXITCODE
    }
    finally { Pop-Location }
}
finally {
    Remove-AjhDockerConfig
    if ($null -eq $previousDockerConfig) { Remove-Item Env:DOCKER_CONFIG -ErrorAction SilentlyContinue }
    else { $env:DOCKER_CONFIG = $previousDockerConfig }
    if ($null -eq $previousDockerHost) { Remove-Item Env:DOCKER_HOST -ErrorAction SilentlyContinue }
    else { $env:DOCKER_HOST = $previousDockerHost }
}

exit $exitCode
