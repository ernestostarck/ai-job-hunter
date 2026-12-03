# Respaldo cifrado de la base de datos, de los archivos (CV, paquetes, envíos y comprobantes) y del ATS piloto.
# Uso:
#   ./scripts/Backup-Local.ps1                       # respaldo en backups/ (retención 14)
#   ./scripts/Backup-Local.ps1 -Verify               # además lo restaura en un PostgreSQL temporal para comprobarlo
#   ./scripts/Backup-Local.ps1 -Verify -Log          # modo tarea programada (registro en logs/)
#   ./scripts/Backup-Local.ps1 -CopyTo "D:\Respaldos" # copia fuera del equipo (también: BACKUP_COPY_TO en .env)
# Cada resultado (correcto o fallido) queda en la tabla backup_runs y se ve en el panel y en el reporte diario.
#
# G-F.1 (formato ai-job-hunter-backup/2):
# - el volcado y los conteos del manifiesto salen de la MISMA instantánea de PostgreSQL (pg_export_snapshot), así que
#   coinciden exactamente con lo respaldado aunque la API siga escribiendo;
# - el manifiesto trae identificador, revisión Alembic, conteos por tabla, cola y pasadas de Gmail por estado,
#   integraciones por estado, checkpoint de Gmail y último evento de auditoría (sin secretos, tokens ni contenido);
# - incluye el ATS piloto (pilot_data) con la API de copia en línea de SQLite y su verificación de integridad;
# - junto al .ajhbak queda <archivo>.sha256 con el SHA-256 del archivo cifrado.
# -Project y -PassphraseFile existen para probarlo en entornos aislados (Test-Restore.ps1); en producción no se usan.
param([string]$Destination, [int]$Keep = 14, [switch]$Verify, [string]$CopyTo, [switch]$Log,
      [string]$Project = 'ai-job-hunter', [string]$PassphraseFile, [string]$ToolImage)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'BackupLib.ps1')
$repoRoot = Split-Path -Parent $PSScriptRoot
if ($Log) { Start-ScriptLog $repoRoot 'respaldo' }
Initialize-DockerCli
if (-not $Destination) { $Destination = Join-Path $repoRoot 'backups' }
if (-not $CopyTo -and $Project -eq 'ai-job-hunter') { $CopyTo = Get-EnvValue $repoRoot 'BACKUP_COPY_TO' }
New-Item -ItemType Directory -Path $Destination -Force | Out-Null
$id = Get-DbIdentity $repoRoot
$dbContainer = "$Project-db-1"
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$backupId = "$stamp-" + [guid]::NewGuid().ToString('N').Substring(0, 8)
$staging = $null
$target = Join-Path $Destination "ai-job-hunter-$stamp.ajhbak"
$version = ''
$exitCode = 0
try {
    # G-F.3: carpeta de trabajo privada (usuario + SYSTEM, creada ya protegida y validada) ANTES de generar cualquier dato.
    # Si no se puede garantizar, New-AjhPrivateDirectory lanza y el respaldo se detiene sin volcar nada.
    Invoke-AjhResidueSweep
    $staging = New-AjhPrivateDirectory -Purpose 'backup'
    Write-Host 'Carpeta de trabajo privada creada y verificada.'
    if ($Log) { Wait-DockerEngine 300; Wait-ContainerHealthy $dbContainer 300 }
    if ($PassphraseFile) {
        $passphrase = ([IO.File]::ReadAllText((Resolve-Path -LiteralPath $PassphraseFile).Path)).Trim()
        if ($passphrase.Length -lt 16) { throw 'La frase de paso debe tener al menos 16 caracteres.' }
    }
    else { $passphrase = Get-BackupPassphrase $repoRoot -CreateIfMissing }

    Write-Host 'Volcando la base de datos (volcado y conteos de una misma instantánea)...'
    $counts = Invoke-ConsistentDump $dbContainer $id $staging
    $version = [string]$counts.alembic_version

    Write-Host 'Copiando archivos (CV, paquetes, envíos y comprobantes)...'
    Invoke-Docker run --rm --network none -v "${Project}_app_data:/data:ro" -v "${staging}:/out" alpine:3 tar czf /out/app_data.tgz -C /data .

    Write-Host 'Copiando el ATS piloto (copia en línea de SQLite)...'
    if (-not $ToolImage) { $ToolImage = Get-PilotToolImage $Project }
    $pilotDir = Join-Path $staging 'pilot'
    try { $pilot = Backup-PilotData "${Project}_pilot_data" $ToolImage $pilotDir }
    catch { $pilot = [ordered]@{ included = $false; reason = $_.Exception.Message } }
    if (-not $pilot.included) { Write-Warning "El ATS piloto no se incluyó: $($pilot.reason)" }

    $files = [ordered]@{ 'database.dump' = Get-FileSha256 (Join-Path $staging 'database.dump'); 'app_data.tgz' = Get-FileSha256 (Join-Path $staging 'app_data.tgz') }
    $parts = @('manifest.json', 'database.dump', 'app_data.tgz')
    if ($pilot.included) {
        foreach ($name in @('pilot.db', 'pilot_files.tgz')) {
            Move-Item -LiteralPath (Join-Path $pilotDir $name) (Join-Path $staging $name)
            $files[$name] = Get-FileSha256 (Join-Path $staging $name)
            if ($files[$name] -ne $pilot.sha256.$name) { throw "El SHA-256 de $name cambió después de la copia." }
            $parts += $name
        }
    }
    $manifest = [ordered]@{
        format = $script:BackupFormat; backup_id = $backupId; created_at = (Get-Date).ToString('o'); alembic_version = $version
        consistency = 'pg_dump --snapshot con los conteos calculados en la misma transacción REPEATABLE READ'
        database = $counts; pilot = $pilot; files = $files
    }
    [IO.File]::WriteAllText((Join-Path $staging 'manifest.json'), ($manifest | ConvertTo-Json -Depth 8), (New-Object Text.UTF8Encoding $false))

    $archive = Join-Path $staging 'backup.tar'
    & (Join-Path $env:SystemRoot "System32/tar.exe") -cf $archive -C $staging @parts
    if ($LASTEXITCODE -ne 0) { throw 'No se pudo empaquetar el respaldo.' }
    Write-Host 'Cifrando...'
    Protect-BackupFile $archive $target $passphrase
    $archiveSha = Get-FileSha256 $target
    [IO.File]::WriteAllText("$target.sha256", "$archiveSha  $(Split-Path $target -Leaf)`n", (New-Object Text.UTF8Encoding $false))

    $old = Get-ChildItem -LiteralPath $Destination -Filter 'ai-job-hunter-*.ajhbak' | Sort-Object Name -Descending | Select-Object -Skip $Keep
    foreach ($file in $old) { Remove-Item -LiteralPath $file.FullName -Force; Remove-Item -LiteralPath "$($file.FullName).sha256" -Force -ErrorAction SilentlyContinue }
    $size = (Get-Item $target).Length
    $copied = ''
    if ($CopyTo) {
        # El archivo ya está cifrado y autenticado: puede copiarse a un disco externo o una carpeta sincronizada.
        New-Item -ItemType Directory -Path $CopyTo -Force | Out-Null
        Copy-Item -LiteralPath $target -Destination $CopyTo -Force
        Copy-Item -LiteralPath "$target.sha256" -Destination $CopyTo -Force
        if ((Get-FileSha256 (Join-Path $CopyTo (Split-Path $target -Leaf))) -ne $archiveSha) { throw "La copia en $CopyTo no coincide con el original." }
        $oldCopies = Get-ChildItem -LiteralPath $CopyTo -Filter 'ai-job-hunter-*.ajhbak' | Sort-Object Name -Descending | Select-Object -Skip $Keep
        foreach ($file in $oldCopies) { Remove-Item -LiteralPath $file.FullName -Force; Remove-Item -LiteralPath "$($file.FullName).sha256" -Force -ErrorAction SilentlyContinue }
        $copied = $CopyTo
    }
    $pilotNote = if ($pilot.included) { "ATS piloto incluido ($($pilot.tables.applications) postulaciones)" } else { "ATS piloto NO incluido: $($pilot.reason)" }
    Write-BackupRun $repoRoot 'backup' 'ok' (Split-Path $target -Leaf) $size $version "Respaldo cifrado $backupId (SHA-256 $($archiveSha.Substring(0, 16))…, retención $Keep); $pilotNote" $copied $dbContainer
    Write-Host "Respaldo cifrado listo: $target ($([math]::Round($size / 1MB, 2)) MB, migración $version, id $backupId)$(if ($copied) { "; copia en $copied" })."

    if ($Verify) {
        # La verificación registra su propio resultado; si falla, el respaldo sigue siendo válido pero se avisa.
        $verifyArgs = @{ File = $target; VerifyOnly = $true; Project = $Project }
        if ($PassphraseFile) { $verifyArgs.PassphraseFile = $PassphraseFile }
        if ($ToolImage) { $verifyArgs.ToolImage = $ToolImage }
        & (Join-Path $PSScriptRoot 'Restore-Local.ps1') @verifyArgs
        if ($LASTEXITCODE -ne 0) { $exitCode = 1; Write-Warning 'El respaldo se creó, pero su verificación falló (ver backup_runs).' }
    }
}
catch {
    $exitCode = 1
    Write-Warning "Respaldo fallido: $($_.Exception.Message)"
    Write-BackupRun $repoRoot 'backup' 'failed' (Split-Path $target -Leaf) 0 $version $_.Exception.Message '' $dbContainer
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
