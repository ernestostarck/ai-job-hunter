# Restauración de un respaldo cifrado.
#   ./scripts/Restore-Local.ps1 -Latest -VerifyOnly   # restaura la base en un PostgreSQL temporal y cuenta registros
#   ./scripts/Restore-Local.ps1 -Latest -Drill        # simulacro completo: base + archivos + migraciones + rol + API aislada
#   ./scripts/Restore-Local.ps1 -File backups\x.ajhbak # REEMPLAZA la base y los archivos actuales (pide escribir RESTAURAR)
# Ninguna verificación toca los datos en uso. Cada resultado queda en backup_runs.
# G-F.1: con respaldos de formato 2, -VerifyOnly compara la revisión Alembic y todos los conteos del manifiesto con la
# base restaurada y restaura el ATS piloto en un volumen temporal para verificarlo. La prueba integral (estructura,
# triggers, compatibilidad y API aislada) es ./scripts/Test-Restore.ps1. -Project y -PassphraseFile solo sirven para
# entornos de prueba aislados.
param([string]$File, [switch]$Latest, [switch]$VerifyOnly, [switch]$Drill, [switch]$Force, [switch]$Log,
      [string]$Project = 'ai-job-hunter', [string]$PassphraseFile, [string]$ToolImage)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'BackupLib.ps1')
$repoRoot = Split-Path -Parent $PSScriptRoot
if ($Log) { Start-ScriptLog $repoRoot ($(if ($Drill) { 'simulacro' } else { 'restauracion' })) }
Initialize-DockerCli
$kind = if ($Drill) { 'drill' } elseif ($VerifyOnly) { 'verify' } else { 'restore' }
if (($Drill -or -not $VerifyOnly) -and $Project -ne 'ai-job-hunter') { throw '-Project solo se admite con -VerifyOnly.' }
$dbContainer = "$Project-db-1"
$id = Get-DbIdentity $repoRoot
$staging = $null
$exitCode = 0
$fileName = ''
$version = ''

function Get-Counts([string]$Container, [string]$User, [string]$Db) {
    $query = "select 'experiencias='||(select count(*) from experiences)||', competencias='||(select count(*) from skills)||', ofertas='||(select count(*) from job_offers)||', paquetes='||(select count(*) from application_packages)||', postulaciones='||(select count(*) from applications)||', envíos='||(select count(*) from submissions)||', auditoría='||(select count(*) from audit_events)"
    return ((& docker exec $Container psql -U $User -d $Db -Atc $query) -join '').Trim()
}

try {
    # G-F.3: todo lo descifrado o extraído queda en una carpeta privada creada ya protegida y validada; si no se puede
    # garantizar, la operación se detiene antes de descifrar.
    Invoke-AjhResidueSweep
    $staging = New-AjhPrivateDirectory -Purpose 'restore'
    if ($Log) { Wait-DockerEngine 300; Wait-ContainerHealthy $dbContainer 300 }
    if ($Latest) {
        $newest = Get-ChildItem -LiteralPath (Join-Path $repoRoot 'backups') -Filter 'ai-job-hunter-*.ajhbak' | Sort-Object Name -Descending | Select-Object -First 1
        if (-not $newest) { throw 'No hay respaldos en backups/.' }
        $File = $newest.FullName
    }
    if (-not $File) { throw 'Indica -File <respaldo.ajhbak> o -Latest.' }
    $File = (Resolve-Path -LiteralPath $File).Path
    $fileName = Split-Path $File -Leaf
    if ($PassphraseFile) { $passphrase = ([IO.File]::ReadAllText((Resolve-Path -LiteralPath $PassphraseFile).Path)).Trim() }
    else { $passphrase = Get-BackupPassphrase $repoRoot }

    Write-Host 'Verificando autenticidad y descifrando...'
    if (Test-Path -LiteralPath "$File.sha256") {
        $recorded = ((Get-Content -Raw -LiteralPath "$File.sha256").Trim() -split '\s+')[0].ToLowerInvariant()
        if ((Get-FileSha256 $File) -ne $recorded) { throw 'El SHA-256 del archivo no coincide con el registrado al respaldar.' }
    }
    $archive = Join-Path $staging 'backup.tar'
    Unprotect-BackupFile $File $archive $passphrase
    Expand-AjhBackupArchive $archive $staging      # solo los miembros esperados; nada fuera de la carpeta privada
    Remove-Item -LiteralPath $archive -Force        # el tar completo sin cifrar no se conserva más de lo necesario
    $manifest = Get-Content -Raw -Encoding UTF8 (Join-Path $staging 'manifest.json') | ConvertFrom-Json
    foreach ($name in @($manifest.files.PSObject.Properties.Name)) {
        if ($script:BackupArchiveMembers -notcontains $name) { throw "El manifiesto declara una parte inesperada: $name" }
        if ((Get-FileSha256 (Join-Path $staging $name)) -ne $manifest.files.$name) { throw "Hash SHA-256 distinto en ${name}: respaldo alterado." }
    }
    $version = $manifest.alembic_version
    $isV2 = $manifest.format -eq $script:BackupFormat
    Write-Host "Respaldo íntegro: creado $($manifest.created_at), migración $version, formato $(if ($manifest.format) { $manifest.format } else { 'ai-job-hunter-backup/1' })."
    $fileCount = ((& docker run --rm --network none -v "${staging}:/in:ro" alpine:3 sh -c 'tar tzf /in/app_data.tgz | grep -c -v "/$"') -join '').Trim()

    if ($VerifyOnly) {
        $probe = 'ajh-restore-probe-' + [guid]::NewGuid().ToString('N').Substring(0, 8)
        $image = (& docker inspect $dbContainer --format '{{.Config.Image}}').Trim()
        Invoke-Docker run -d --name $probe --network none -e POSTGRES_PASSWORD=probe -e POSTGRES_USER=probe -e POSTGRES_DB=probe $image
        try {
            $ready = $false
            for ($i = 0; $i -lt 60 -and -not $ready; $i++) { Start-Sleep -Milliseconds 500; Invoke-DockerQuiet exec $probe pg_isready -U probe -d probe; $ready = ($LASTEXITCODE -eq 0) }
            if (-not $ready) { throw 'El PostgreSQL de prueba no arrancó.' }
            Start-Sleep -Seconds 2
            Invoke-Docker cp (Join-Path $staging 'database.dump') "${probe}:/tmp/db.dump"
            Invoke-Docker exec $probe pg_restore -U probe -d probe --no-owner --no-privileges --exit-on-error /tmp/db.dump
            $counts = Get-Counts $probe 'probe' 'probe'
            $checks = ''
            if ($isV2) {
                # G-F.1: la base restaurada debe tener exactamente la revisión y los conteos del manifiesto.
                $restored = Get-DbCounts $probe 'probe' 'probe'
                if ($restored.alembic_version -ne $version) { throw "La base restaurada está en '$($restored.alembic_version)', el manifiesto dice '$version'." }
                $diff = @(Compare-BackupCounts $manifest.database $restored | Where-Object { -not $_.Coincide })
                if ($diff.Count) { throw "Conteos distintos del manifiesto: $(($diff | Select-Object -First 5 | ForEach-Object { "$($_.Clave) $($_.Manifiesto)->$($_.Restaurado)" }) -join '; ')" }
                $checks = ", conteos del manifiesto coinciden"
            }
        }
        finally { Invoke-DockerQuiet rm -f $probe }
        if ($isV2 -and $manifest.pilot.included) {
            # El ATS piloto se restaura en un volumen temporal propio: nunca en el volumen en uso.
            $volume = 'ajh-verify-pilot-' + [guid]::NewGuid().ToString('N').Substring(0, 8)
            if (-not $ToolImage) { $ToolImage = Get-PilotToolImage $Project }
            if (-not $ToolImage) { throw 'No hay imagen con Python para verificar el ATS piloto.' }
            Invoke-Docker volume create $volume
            try { $pilotResult = Restore-PilotData $volume $ToolImage $staging $manifest.pilot }
            finally { Invoke-DockerQuiet volume rm -f $volume }
            if (-not $pilotResult.ok) { throw "ATS piloto: $($pilotResult.problems -join '; ')" }
            $checks += ", ATS piloto íntegro ($($pilotResult.restored.tables.applications) postulaciones)"
        }
        elseif ($isV2) { $checks += ", ATS piloto no incluido ($($manifest.pilot.reason))" }
        $detail = "Restauración de prueba: $counts, archivos=$fileCount$checks"
        Write-BackupRun $repoRoot 'verify' 'ok' $fileName 0 $version $detail '' $dbContainer
        Write-Host "$detail. Tus datos actuales no se modificaron."
        return
    }

    if ($Drill) {
        # Recuperación completa en un proyecto aislado: lo mismo que haría una reinstalación tras perder el equipo.
        $compose = @('compose', '-p', 'ajh-drill', '-f', (Join-Path $repoRoot 'docker-compose.yml'), '-f', (Join-Path $repoRoot 'docker-compose.drill.yml'))
        Push-Location $repoRoot
        try {
            Invoke-DockerQuiet @compose down -v --remove-orphans
            Write-Host 'Simulacro: levantando una base vacía aislada...'
            Invoke-Docker @compose up -d db
            Wait-ContainerHealthy 'ajh-drill-db-1' 180
            Invoke-Docker cp (Join-Path $staging 'database.dump') 'ajh-drill-db-1:/tmp/db.dump'
            # Los permisos del rol de la API los vuelve a aplicar el servicio migrate.
            Invoke-Docker exec ajh-drill-db-1 pg_restore -U $id.User -d $id.Db --no-owner --no-privileges --exit-on-error /tmp/db.dump
            if ($isV2) {
                # G-F.1: antes de migrar, la copia debe conservar su revisión y sus conteos originales.
                $restored = Get-DbCounts 'ajh-drill-db-1' $id.User $id.Db
                if ($restored.alembic_version -ne $version) { throw "La base restaurada está en '$($restored.alembic_version)', el manifiesto dice '$version'." }
                $diff = @(Compare-BackupCounts $manifest.database $restored | Where-Object { -not $_.Coincide })
                if ($diff.Count) { throw "Conteos distintos del manifiesto: $(($diff | Select-Object -First 5 | ForEach-Object { "$($_.Clave) $($_.Manifiesto)->$($_.Restaurado)" }) -join '; ')" }
            }
            Invoke-Docker run --rm --network none -v ajh-drill_app_data:/data -v "${staging}:/in:ro" alpine:3 tar xzpf /in/app_data.tgz -C /data
            $owner = ((& docker run --rm --entrypoint id ai-job-hunter-backend:local -u) -join '').Trim()
            Invoke-Docker run --rm --network none -v ajh-drill_app_data:/data alpine:3 chown -R "${owner}:${owner}" /data
            Write-Host 'Simulacro: migraciones, rol de la API y arranque de la API aislada...'
            Invoke-Docker @compose up -d migrate api
            Wait-ContainerHealthy 'ajh-drill-api-1' 240
            $check = @'
import json, urllib.request
from pathlib import Path
from sqlalchemy import text
from app.core.config import settings
from app.database import engine, SessionLocal
from app.models import ApplicationPackage, CVVersion
token = open('/run/secrets/api_token').read().strip()
def get(path):
    return json.load(urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:8000' + path, headers={'Authorization': 'Bearer ' + token}), timeout=30))
health = get('/api/health')
metrics = get('/api/metrics')
with engine.connect() as conn:
    user = conn.execute(text('select current_user')).scalar()
with SessionLocal() as db:
    files = [Path(p.cv_path) for p in db.query(ApplicationPackage).all()] + [Path(c.file_path) for c in db.query(CVVersion).all()]
missing = [str(f) for f in files if not f.is_file()]
print(json.dumps({'health': health.get('status'), 'rol': user, 'ofertas_vigentes': metrics['funnel'][0]['value'],
                  'archivos_revisados': len(files), 'archivos_faltantes': len(missing)}))
assert user == settings.postgres_app_user and not missing, missing[:5]
'@
            $result = (($check | & docker exec -i ajh-drill-api-1 python -) -join '').Trim()
            if ($LASTEXITCODE -ne 0) { throw "La API restaurada no pasó la verificación: $result" }
            $counts = Get-Counts 'ajh-drill-db-1' $id.User $id.Db
            $detail = "Simulacro completo correcto: $counts, archivos=$fileCount; API aislada: $result"
            Write-BackupRun $repoRoot 'drill' 'ok' $fileName 0 $version $detail
            Write-Host $detail
        }
        finally {
            Invoke-DockerQuiet @compose down -v --remove-orphans
            Pop-Location
            Write-Host 'Simulacro: entorno aislado eliminado. Tus datos actuales no se modificaron.'
        }
        return
    }

    if (-not $Force) {
        $answer = Read-Host "Esto REEMPLAZA la base de datos y los archivos actuales por el respaldo del $($manifest.created_at). Escribe RESTAURAR para continuar"
        if ($answer -ne 'RESTAURAR') { Write-Host 'Cancelado.'; return }
    }
    Write-Host 'Deteniendo la API y el ATS piloto...'
    Invoke-DockerQuiet stop ai-job-hunter-api-1 ai-job-hunter-pilot-ats-1
    Invoke-Docker cp (Join-Path $staging 'database.dump') ai-job-hunter-db-1:/tmp/ajh-restore.dump
    Invoke-Docker exec ai-job-hunter-db-1 pg_restore -U $id.User -d $id.Db --clean --if-exists --single-transaction --exit-on-error /tmp/ajh-restore.dump
    Invoke-Docker exec ai-job-hunter-db-1 rm -f /tmp/ajh-restore.dump
    Invoke-Docker run --rm --network none -v ai-job-hunter_app_data:/data -v "${staging}:/in:ro" alpine:3 sh -c 'find /data -mindepth 1 -delete && tar xzpf /in/app_data.tgz -C /data'
    if ($isV2 -and $manifest.pilot.included) {
        # G-F.1: el ATS piloto vuelve al estado del respaldo (con el servicio detenido). Se vacía y se verifica al restaurar.
        $tool = if ($ToolImage) { $ToolImage } else { Get-PilotToolImage 'ai-job-hunter' }
        if (-not $tool) { throw 'No hay imagen con Python para restaurar el ATS piloto.' }
        Invoke-Docker run --rm --network none -v ai-job-hunter_pilot_data:/data alpine:3 find /data -mindepth 1 -delete
        $pilotResult = Restore-PilotData 'ai-job-hunter_pilot_data' $tool $staging $manifest.pilot
        if (-not $pilotResult.ok) { throw "ATS piloto: $($pilotResult.problems -join '; ')" }
    }
    Write-Host 'Aplicando migraciones y permisos, e iniciando los servicios...'
    & (Join-Path $PSScriptRoot 'Compose-Local.ps1') up -d
    if ($LASTEXITCODE -ne 0) { throw 'No se pudieron iniciar los servicios tras restaurar.' }
    Wait-ContainerHealthy 'ai-job-hunter-api-1' 240
    Write-BackupRun $repoRoot 'restore' 'ok' $fileName 0 $version "Restauración completa: $(Get-Counts 'ai-job-hunter-db-1' $id.User $id.Db)"
    Write-Host 'Restauración completada y verificada.'
}
catch {
    $exitCode = 1
    Write-Warning "Falló ($kind): $($_.Exception.Message)"
    Write-BackupRun $repoRoot $kind 'failed' $fileName 0 $version $_.Exception.Message '' $dbContainer
}
finally {
    if ($staging) {
        $cleanup = Remove-AjhPrivateDirectory -Path $staging
        if (-not $cleanup.Removed) { $exitCode = 1; Write-Warning 'La limpieza de la carpeta de trabajo no terminó: revisa la advertencia anterior.' }
    }
    Remove-AjhDockerConfig
    if ($Log) { Stop-Transcript | Out-Null }
}
exit $exitCode
