# Inicia los servicios con imágenes YA construidas. Nunca construye ni aplica migraciones (G-F).
#   ./scripts/Start-Local.ps1                     # la versión registrada en .deploy/current.json (o los punteros :local/:latest)
#   ./scripts/Start-Local.ps1 -Revision <sha12>   # una versión ya construida por Deploy-Local.ps1 (también para recuperar)
#   ./scripts/Start-Local.ps1 -Log                # registra en logs/ (espera a Docker)
# Para desplegar una versión nueva: ./scripts/Deploy-Local.ps1 -Ref <rama|tag> -Commit <sha>.
# Antes de arrancar comprueba que la imagen conoce la revisión de la base y que no hay migraciones pendientes;
# si algo no cuadra se detiene sin tocar los servicios en marcha.
param([switch]$Log, [switch]$NoBuild, [string]$Revision, [string]$Project = 'ai-job-hunter', [string[]]$ComposeFile = @())
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'DeployLib.ps1')
$repoRoot = Split-Path -Parent $PSScriptRoot
if ($Log) { Start-ScriptLog $repoRoot 'inicio' }
$names = Get-DeployNames $Project
$exitCode = 0
try {
    if ($NoBuild) { Write-Host '(-NoBuild ya no es necesario: Start-Local nunca construye.)' }
    Initialize-DockerCli
    Wait-DockerEngine 600

    # Qué imágenes arrancar.
    $state = Get-DeployState $repoRoot
    if ($Revision) {
        if ($Revision -notmatch '^[0-9a-fA-F]{7,40}$') { throw '-Revision debe ser un SHA (7 a 40 caracteres hexadecimales).' }
        $tag = $Revision.Substring(0, [Math]::Min(12, $Revision.Length)).ToLower()
        $images = @{ Backend = "$($names.BackendRepo):$tag"; Web = "$($names.WebRepo):$tag" }
        $expected = $Revision.ToLower()
        $origin = "revisión $tag"
    }
    elseif ($state) {
        $images = @{ Backend = $state.backend_image; Web = $state.web_image }
        $expected = $state.commit
        $origin = "despliegue registrado ($($state.ref) @ $($state.commit.Substring(0, 12)))"
    }
    else {
        $images = @{ Backend = $names.BackendPointer; Web = $names.WebPointer }
        $expected = $null
        $origin = 'punteros :local/:latest (sin despliegue registrado: ejecuta Deploy-Local.ps1 para fijar una versión)'
    }
    Write-Host "Imágenes: $($images.Backend) y $($images.Web) — $origin"
    foreach ($image in $images.Values) {
        if (-not (Get-ImageId $image)) { throw "No existe la imagen $image. Construye la versión con ./scripts/Deploy-Local.ps1 -Ref <rama|tag> -Commit <sha>." }
        $label = Get-ImageLabel $image 'org.opencontainers.image.revision'
        if ($expected -and -not ($label -and $label.StartsWith($expected))) {
            throw "La imagen $image declara la revisión '$label', no $($expected): no se arranca una imagen que no corresponde al commit."
        }
        if (-not $expected -and $label -and $label -ne 'dev') { Write-Host "    $image corresponde al commit $label" }
    }

    # Compatibilidad con la base (sin migrar).
    if ((Invoke-ComposeFor $repoRoot $Project $ComposeFile $images @('up', '-d', '--no-build', '--no-deps', 'db')) -ne 0) { throw 'No se pudo iniciar la base.' }
    Wait-ContainerHealthy $names.Db 180
    $current = Get-DbRevision $repoRoot $names.Db
    $plan = Test-MigrationCompatibility (Get-ImageMigrations $images.Backend) $current
    if (-not $plan.Compatible) { throw "No se arranca: $($plan.Reason)" }
    if ($plan.Pending.Count -gt 0) {
        throw "La imagen requiere migraciones pendientes ($($plan.Pending -join ', ')). Start-Local no migra: usa ./scripts/Deploy-Local.ps1."
    }
    Write-Host "    Base en $($current): compatible y sin migraciones pendientes"

    # Arranque (sin construir; sin el servicio migrate porque no hay nada que migrar).
    if ((Invoke-ComposeFor $repoRoot $Project $ComposeFile $images @('up', '-d', '--no-build', '--no-deps', 'api', 'pilot-ats', 'web')) -ne 0) {
        throw 'docker compose up falló.'
    }
    Wait-ContainerHealthy $names.Api 300
    $health = Get-ApiHealth $names.Api
    Write-Host "AI Job Hunter está en marcha (revisión $($health.revision)): http://localhost:3000"
    if ($Revision) {
        # Cambio explícito de versión (por ejemplo, para recuperar): queda registrado y los punteros la siguen.
        Invoke-DockerQuiet tag $images.Backend $names.BackendPointer
        Invoke-DockerQuiet tag $images.Web $names.WebPointer
        Save-DeployState $repoRoot ([ordered]@{ commit = (Get-ImageLabel $images.Backend 'org.opencontainers.image.revision')
                                                ref = (Get-ImageLabel $images.Backend 'org.opencontainers.image.ref.name')
                                                deployed_at = (Get-Date).ToString('o'); backend_image = $images.Backend; web_image = $images.Web; alembic = $current })
        Add-DeployRecord $repoRoot ([ordered]@{ started = (Get-Date).ToString('o'); project = $Project; result = 'started_revision'; revision = $tag; alembic = $current })
    }
}
catch {
    $exitCode = 1
    Write-Warning "No se pudo iniciar: $($_.Exception.Message)"
}
finally {
    if ($Log) { Stop-Transcript | Out-Null }
}
exit $exitCode
