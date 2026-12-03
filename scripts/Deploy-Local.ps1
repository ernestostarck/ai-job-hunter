# G-F: despliegue controlado desde un commit explícito (nunca desde el árbol de trabajo).
#
#   ./scripts/Deploy-Local.ps1 -Ref <rama|tag> -Commit <sha>            # despliega
#   ./scripts/Deploy-Local.ps1 -Ref <rama|tag> -Commit <sha> -PlanOnly  # solo lectura: verifica el plan sin cambiar nada
#
# G-F.1: -PlanOnly es estrictamente de solo lectura. No construye ni etiqueta imágenes, no crea ni arranca contenedores
# (tampoco la base: si no está en marcha, el plan no se puede verificar y se detiene), no migra, no respalda y no escribe
# archivos del proyecto (ni logs/despliegues.jsonl, ni .deploy/, ni transcripción con -Log). Lo que no puede comprobar sin
# efectos (construir, leer las migraciones desde dentro de una imagen nueva) lo sustituye por una validación estática
# del commit y lo indica.
#
# Pasos (cada uno falla de forma segura; hasta el paso 8 los servicios en marcha no se tocan):
#   1. Git: árbol limpio (sin cambios staged, unstaged ni archivos sin seguimiento) y -Ref apuntando exactamente a -Commit.
#   2. Configuración y secretos: existen y no están vacíos (nunca se imprimen).
#   3. Base: responde; su revisión Alembic existe en las migraciones del commit (si no, la base va por delante: se detiene).
#   4. Respaldo cifrado y verificado (solo producción; un entorno de prueba puede omitirlo con -SkipBackup).
#   5. Construcción de backend (api, migrate, pilot-ats) y web desde `git archive <commit>`, etiquetadas :<sha12> con labels OCI.
#   6. Verificación de etiquetas y de la compatibilidad de migraciones con la imagen recién construida.
#   7. Migraciones en un contenedor efímero (db_compat + alembic upgrade head + rol). Si fallan, nada más cambia.
#   8. Arranque ordenado de api, pilot-ats y web con la imagen exacta del commit.
#   9. Salud y versión real (/api/health y /version.json deben informar el commit), configuración de Gmail y política intactas.
#  10. Registro (logs/despliegues.jsonl) y punteros :local/:latest + .deploy/current.json (solo si todo salió bien).
# Si la API o el panel no quedan sanos y en este despliegue NO se aplicó ninguna migración, se vuelve solo a las imágenes
# anteriores. Si ya se aplicaron migraciones no hay vuelta automática: ver docs/operaciones/despliegue.md (nunca downgrade).
param(
    [Parameter(Mandatory = $true)][string]$Ref,
    [Parameter(Mandatory = $true)][string]$Commit,
    [string]$Project = 'ai-job-hunter',
    [string[]]$ComposeFile = @(),
    [switch]$SkipBackup,
    [switch]$PlanOnly,
    [int]$HealthSeconds = 300,
    [switch]$Log
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'DeployLib.ps1')
$repoRoot = Split-Path -Parent $PSScriptRoot
if ($Log -and $PlanOnly) { Write-Warning '-Log se ignora con -PlanOnly (el plan no escribe archivos del proyecto).'; $Log = $false }
if ($Log) { Start-ScriptLog $repoRoot 'despliegue' }
$names = Get-DeployNames $Project
$started = Get-Date
$record = [ordered]@{ started = $started.ToString('o'); project = $Project; ref = $Ref; commit = $null; result = 'failed'; step = 'preflight'
                      db_before = $null; db_after = $null; images = $null; backup = $null; migrations_applied = @(); error = $null }
$workDir = $null
$migrated = $false
$servicesTouched = $false
$exitCode = 0

function Step([string]$Name, [string]$Text) { $record.step = $Name; Write-Host "[$Name] $Text" }
function Test-GitRef([string]$FullName) { Invoke-Native git -C $repoRoot show-ref --verify --quiet $FullName | Out-Null; return ($LASTEXITCODE -eq 0) }
function Fail([string]$Text) { throw $Text }

# ---------------------------------------------------------------- OPS.10-K: verificación del respaldo previo
# Recogida de datos (solo lectura) separada de la evaluación (sin efectos), para poder probarla en Test-Deploy.
function Get-BackupResidueState {
    # Carpetas ajh-backup-*/ajh-restore-* en la carpeta temporal y recursos Docker de la verificación aislada.
    # Lanza si no puede consultarlos: nunca se da por limpio lo que no se pudo comprobar.
    $base = Get-AjhTempBase
    $temp = @(Get-ChildItem -LiteralPath $base -Directory -Force -ErrorAction Stop |
              Where-Object { $_.Name -like 'ajh-backup-*' -or $_.Name -like 'ajh-restore-*' } | ForEach-Object { $_.Name })
    $probes = @(Invoke-Native docker ps -a --filter 'name=ajh-restore-probe-' --format '{{.Names}}')
    if ($LASTEXITCODE -ne 0) { throw 'No se pudieron consultar los contenedores de Docker.' }
    $volumes = @(Invoke-Native docker volume ls --filter 'name=ajh-verify-pilot-' --format '{{.Name}}')
    if ($LASTEXITCODE -ne 0) { throw 'No se pudieron consultar los volúmenes de Docker.' }
    return [ordered]@{ Temp = @($temp | Sort-Object -Unique)
                       Probes = @($probes | Where-Object { $_ -like 'ajh-restore-probe-*' } | Sort-Object -Unique)
                       Volumes = @($volumes | Where-Object { $_ -like 'ajh-verify-pilot-*' } | Sort-Object -Unique) }
}

function Get-BackupRunsMaxId([string]$RepoRoot, [string]$DbContainer) {
    $id = Get-DbIdentity $RepoRoot
    $value = ((Invoke-Native docker exec $DbContainer psql -U $id.User -d $id.Db -X -tAc 'SELECT coalesce(max(id), 0) FROM backup_runs') -join '').Trim()
    if ($LASTEXITCODE -ne 0 -or $value -notmatch '^\d+$') { throw "No se pudo consultar backup_runs ($DbContainer)." }
    return [long]$value
}

function Get-BackupRunsAfter([string]$RepoRoot, [string]$DbContainer, [long]$AfterId) {
    # Filas de backup_runs posteriores a la fotografía previa (por id: sin depender de relojes).
    $id = Get-DbIdentity $RepoRoot
    $sql = "SELECT id || '|' || kind || '|' || status || '|' || coalesce(file_name, '') FROM backup_runs WHERE id > $AfterId ORDER BY id"
    $lines = @(Invoke-Native docker exec $DbContainer psql -U $id.User -d $id.Db -X -tAc $sql)
    if ($LASTEXITCODE -ne 0) { throw "No se pudo consultar backup_runs ($DbContainer)." }
    return @($lines | Where-Object { $_.Trim() } | ForEach-Object {
        $parts = $_.Trim() -split '\|', 4
        if ($parts.Count -ne 4 -or $parts[0] -notmatch '^\d+$') { throw "Respuesta inesperada de backup_runs: no se puede verificar el respaldo." }
        [pscustomobject]@{ Id = [long]$parts[0]; Kind = $parts[1]; Status = $parts[2]; File = $parts[3] } })
}

function Test-BackupOutcome {
    # Evalúa el respaldo recién hecho. Devuelve los problemas (vacío = aceptable), el archivo atribuido y los recursos que
    # ya existían antes del respaldo (se informan, nunca se borran ni se atribuyen a esta ejecución).
    param([Parameter(Mandatory = $true)]$Before, [Parameter(Mandatory = $true)]$After, [string[]]$BackupsBefore = @(),
          [Parameter(Mandatory = $true)][string]$BackupDir, [Parameter(Mandatory = $true)][datetime]$Started, $Runs = @())
    $problems = New-Object System.Collections.Generic.List[string]
    $preexisting = New-Object System.Collections.Generic.List[string]
    $file = $null
    $new = @(Get-ChildItem -LiteralPath $BackupDir -Filter 'ai-job-hunter-*.ajhbak' -File -ErrorAction SilentlyContinue |
             Where-Object { $BackupsBefore -notcontains $_.Name -and $_.LastWriteTime -ge $Started })
    if ($new.Count -eq 0) { $problems.Add('no se encontró un archivo de respaldo nuevo') }
    elseif ($new.Count -gt 1) { $problems.Add("hay $($new.Count) archivos de respaldo nuevos: no se puede atribuir uno a esta ejecución") }
    else {
        $file = $new[0]
        if ($file.Length -le 0) { $problems.Add("el respaldo $($file.Name) está vacío") }
        $sidecar = "$($file.FullName).sha256"
        if (-not (Test-Path -LiteralPath $sidecar -PathType Leaf)) { $problems.Add("falta $($file.Name).sha256") }
        else {
            $recorded = (((Get-Content -Raw -LiteralPath $sidecar) -as [string]).Trim() -split '\s+')[0].ToLowerInvariant()
            if ((Get-FileSha256 $file.FullName) -ne $recorded) { $problems.Add("el SHA-256 de $($file.Name) no coincide con su .sha256") }
        }
    }
    $runs = @($Runs | Where-Object { $_ })
    $name = if ($file) { $file.Name } else { $null }
    foreach ($run in $runs) {
        if ($run.Status -ne 'ok') { $problems.Add("backup_runs #$($run.Id): $($run.Kind) con estado '$($run.Status)'") }
        if ($name -and $run.File -ne $name) { $problems.Add("backup_runs #$($run.Id) corresponde a otro archivo ($($run.File))") }
    }
    if ($name) {
        if (-not @($runs | Where-Object { $_.Kind -eq 'backup' -and $_.Status -eq 'ok' -and $_.File -eq $name }).Count) { $problems.Add("falta el registro 'backup ok' de $name") }
        if (-not @($runs | Where-Object { $_.Kind -eq 'verify' -and $_.Status -eq 'ok' -and $_.File -eq $name }).Count) { $problems.Add("falta el registro 'verify ok' de $name") }
    }
    $labels = @{ Temp = 'carpeta temporal'; Probes = 'contenedor de verificación'; Volumes = 'volumen de verificación' }
    foreach ($key in @('Temp', 'Probes', 'Volumes')) {
        $old = @($Before[$key]); $now = @($After[$key])
        foreach ($item in $now) {
            if ($old -contains $item) { $preexisting.Add("$($labels[$key]) $item") }
            else { $problems.Add("$($labels[$key]) nueva que debía eliminarse y sigue presente: $item") }
        }
    }
    return [pscustomobject]@{ Problems = @($problems); File = $name; Preexisting = @($preexisting) }
}

try {
    Initialize-DockerCli
    Wait-DockerEngine 120

    # 1. Git ---------------------------------------------------------------------------------------------------------
    Step 'git' 'Verificando el repositorio y el commit...'
    $dirty = @(Invoke-Native git -C $repoRoot status --porcelain --untracked-files=normal)
    if ($LASTEXITCODE -ne 0) { Fail 'No se pudo leer el estado de Git.' }
    if ($dirty.Count -gt 0) {
        $staged = @($dirty | Where-Object { $_ -match '^[MADRC]' }).Count
        $untracked = @($dirty | Where-Object { $_ -like '??*' }).Count
        Fail "El árbol de trabajo no está limpio ($staged con cambios preparados, $($dirty.Count - $staged - $untracked) sin preparar, $untracked sin seguimiento). Confirma o descarta los cambios antes de desplegar."
    }
    if ($Commit -notmatch '^[0-9a-fA-F]{7,40}$') { Fail '-Commit debe ser un SHA de 7 a 40 caracteres hexadecimales.' }
    $kind = if (Test-GitRef "refs/tags/$Ref") { 'tag' } elseif (Test-GitRef "refs/heads/$Ref") { 'rama' } else { $null }
    if (-not $kind) { Fail "La referencia '$Ref' no es una rama ni un tag de este repositorio." }
    $sha = ((Invoke-Native git -C $repoRoot rev-parse --verify --quiet "$Ref^{commit}") -join '').Trim()
    if ($LASTEXITCODE -ne 0 -or -not $sha) { Fail "La referencia '$Ref' no apunta a un commit válido." }
    if (-not $sha.StartsWith($Commit.ToLower())) { Fail "La referencia '$Ref' apunta a $sha, no a $Commit. Revisa el commit aprobado." }
    $short = $sha.Substring(0, 12)
    $record.commit = $sha
    $current = ((Invoke-Native git -C $repoRoot branch --show-current) -join '').Trim()
    Write-Host "    Referencia: $Ref ($kind) -> $sha"
    Write-Host "    Rama en el árbol de trabajo: $current (no se usa: se construye desde el commit)"
    $commitGraph = Get-CommitMigrations $repoRoot $sha
    if ($commitGraph.Count -eq 0) { Fail "El commit $short no contiene migraciones." }
    $images = @{ Backend = "$($names.BackendRepo):$short"; Web = "$($names.WebRepo):$short" }
    $record.images = $images
    Write-Host "    Imágenes: $($images.Backend) y $($images.Web)"

    # 2. Configuración y secretos ------------------------------------------------------------------------------------
    Step 'config' 'Verificando configuración y secretos (sin mostrarlos)...'
    if (-not (Test-Path -LiteralPath (Join-Path $repoRoot '.env'))) { Fail 'Falta .env (copia .env.example).' }
    $files = @('-f', (Join-Path $repoRoot 'docker-compose.yml')); foreach ($f in $ComposeFile) { $files += @('-f', $f) }
    $config = (Invoke-Native docker compose --project-directory $repoRoot -p $Project @files config --format json) -join "`n"
    if ($LASTEXITCODE -ne 0) { Fail 'docker compose config falló: revisa los archivos Compose y .env.' }
    $secrets = ($config | ConvertFrom-Json).secrets
    foreach ($property in $secrets.PSObject.Properties) {
        $path = $property.Value.file
        if (-not (Test-Path -LiteralPath $path)) { Fail "Falta el secreto '$($property.Name)'." }
        if ($property.Name -notin @('smtp_password', 'gmail_client') -and (Get-Item -LiteralPath $path).Length -eq 0) { Fail "El secreto '$($property.Name)' está vacío." }
    }
    Write-Host "    $(@($secrets.PSObject.Properties).Count) secretos presentes"

    # 3. Base ----------------------------------------------------------------------------------------------------------
    Step 'base' 'Comprobando la base y su revisión...'
    if ($PlanOnly) {
        # Sin compose up: el plan solo consulta una base que ya esté en marcha.
        $dbState = ((Invoke-Native docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' $names.Db) -join '').Trim()
        if ($LASTEXITCODE -ne 0 -or $dbState -ne 'healthy') {
            Fail "La base ($($names.Db)) no está en marcha y sana (estado: $(if ($dbState) { $dbState } else { 'no existe' })). -PlanOnly no la inicia: la compatibilidad de migraciones no se puede verificar."
        }
    }
    else {
        # OPS.10-K: el despliegue nunca crea ni recrea la base. Debe existir; si está detenida, --no-recreate la arranca tal
        # cual (mismo contenedor y volumen). Una diferencia de configuración pendiente se aplica en el siguiente arranque en
        # frío (Start-Local tras Compose-Local stop), con los servicios detenidos y un respaldo ya hecho.
        $dbInfo = ((Invoke-Native docker inspect -f '{{.Id}}|{{.State.Status}}|{{if .State.Health}}{{.State.Health.Status}}{{end}}' $names.Db) -join '').Trim()
        if ($LASTEXITCODE -ne 0 -or -not $dbInfo) {
            Fail "La base ($($names.Db)) no existe. El despliegue no la crea ni la recrea: créala antes (instalación nueva: Compose-Local.ps1 up -d db) y vuelve a ejecutar."
        }
        $dbId, $dbStatus, $dbHealth = $dbInfo -split '\|', 3
        if ($dbStatus -eq 'running' -and $dbHealth -eq 'unhealthy') { Fail "La base ($($names.Db)) existe pero no está sana: el despliegue no continúa." }
        if ((Invoke-ComposeFor $repoRoot $Project $ComposeFile $null @('up', '-d', '--no-build', '--no-deps', '--no-recreate', 'db')) -ne 0) { Fail 'No se pudo iniciar la base.' }
        Wait-ContainerHealthy $names.Db 180
        $dbIdAfter = ((Invoke-Native docker inspect -f '{{.Id}}' $names.Db) -join '').Trim()
        if ($dbIdAfter -ne $dbId) { Fail "El contenedor de la base cambió durante el paso 3 ($($dbId.Substring(0, 12)) -> $dbIdAfter): no se esperaba ninguna recreación." }
    }
    $dbBefore = Get-DbRevision $repoRoot $names.Db
    $record.db_before = $dbBefore
    $plan = Test-MigrationCompatibility $commitGraph $dbBefore
    if (-not $plan.Compatible) { Fail "Incompatible con el commit ${short}: $($plan.Reason)" }
    Write-Host "    Base en '$(if ($dbBefore) { $dbBefore } else { 'sin migraciones' })'; el commit llega a $($plan.Head); pendientes: $(if ($plan.Pending) { $plan.Pending -join ', ' } else { 'ninguna' })"
    if ($PlanOnly) {
        # 5-6 en modo plan: validación estática (sin docker build ni contenedores efímeros).
        Step 'plan' 'Validando el commit y las imágenes sin construir ni ejecutar nada...'
        foreach ($dockerfile in @('backend/Dockerfile', 'frontend/Dockerfile')) {
            $content = (Invoke-Native git -C $repoRoot show "${sha}:$dockerfile") -join "`n"
            if ($LASTEXITCODE -ne 0) { Fail "El commit $short no contiene $dockerfile." }
            if ($content -notmatch 'ARG AJH_REVISION' -or $content -notmatch 'org\.opencontainers\.image\.revision=\$AJH_REVISION') {
                Fail "$dockerfile del commit $short no declara la etiqueta OCI de revisión: la imagen no sería trazable."
            }
        }
        foreach ($dir in @('backend', 'frontend')) {
            $listed = @(Invoke-Native git -C $repoRoot ls-tree --name-only $sha "$dir/")
            if ($LASTEXITCODE -ne 0 -or $listed.Count -eq 0) { Fail "git archive no tendría contexto de construcción para $dir en $short." }
        }
        $composeServices = @(($config | ConvertFrom-Json).services.PSObject.Properties.Name)
        foreach ($service in @('db', 'migrate', 'api', 'pilot-ats', 'web')) {
            if ($composeServices -notcontains $service) { Fail "La configuración Compose no define el servicio '$service'." }
        }
        foreach ($image in $images.Values) {
            if (Get-ImageId $image) {
                $revision = Get-ImageLabel $image 'org.opencontainers.image.revision'
                if ($revision -ne $sha) { Fail "La imagen existente $image declara la revisión '$revision', no $sha." }
                Write-Host "    $image ya existe y declara el commit (no se reconstruye en el plan)."
            }
            else { Write-Host "    $image no existe: el despliegue la construiría desde git archive $short." }
        }
        Write-Host "    Migraciones del commit a aplicar: $(if ($plan.Pending) { $plan.Pending -join ', ' } else { 'ninguna' })"
        Write-Host '    Limitación: el plan no construye, así que no comprueba que la construcción termine ni lee las migraciones desde la imagen (el despliegue sí lo hace en el paso 6).'
        $record.result = 'planned'
        Write-Host 'Plan verificado sin cambios en el entorno. Para desplegar, ejecuta el mismo comando sin -PlanOnly.'
        return
    }
    $snapshotBefore = Get-DbSnapshot $repoRoot $names.Db
    $scheduleBefore = if ((Get-ContainerImageId $names.Api)) { Get-ApiSchedule $names.Api } else { $null }
    $previous = @{ Backend = $null; Web = $null }

    # 4. Respaldo -----------------------------------------------------------------------------------------------------
    if ($SkipBackup) {
        if ($Project -eq $script:DeployProductionProject) { Fail '-SkipBackup no está permitido en producción.' }
        Write-Host '[respaldo] Omitido (entorno de prueba).'
    }
    elseif (-not $PlanOnly) {
        Step 'respaldo' 'Respaldo cifrado y verificado antes de cambiar nada...'
        if ($Project -ne $script:DeployProductionProject) { Fail 'El respaldo automático solo existe para producción; usa -SkipBackup en un entorno de prueba.' }
        # OPS.10-K: fotografía previa (solo lectura) para atribuir con certeza lo que deje este respaldo.
        $backupDir = Join-Path $repoRoot 'backups'
        $residuesBefore = Get-BackupResidueState
        $backupsBefore = @(Get-ChildItem -LiteralPath $backupDir -Filter 'ai-job-hunter-*.ajhbak' -File -ErrorAction SilentlyContinue | ForEach-Object { $_.Name })
        $runsMaxBefore = Get-BackupRunsMaxId $repoRoot $names.Db
        & (Join-Path $PSScriptRoot 'Backup-Local.ps1') -Verify
        if ($LASTEXITCODE -ne 0) { Fail 'El respaldo previo falló: el despliegue no continúa.' }
        # Verificación obligatoria antes de construir: archivo nuevo y no vacío, SHA-256 frente a su .sha256, filas
        # 'backup ok' y 'verify ok' del mismo archivo y ningún temporal nuevo (Restore-Local -VerifyOnly puede no reflejar
        # en su código de salida un fallo de limpieza: aquí se comprueba directamente).
        $outcome = Test-BackupOutcome -Before $residuesBefore -After (Get-BackupResidueState) -BackupsBefore $backupsBefore `
                                      -BackupDir $backupDir -Started $started -Runs (Get-BackupRunsAfter $repoRoot $names.Db $runsMaxBefore)
        foreach ($item in $outcome.Preexisting) { Write-Warning "Ya existía antes del respaldo (no se toca ni se atribuye a este despliegue): $item" }
        if ($outcome.Problems.Count) { Fail "La verificación del respaldo no es satisfactoria: $($outcome.Problems -join '; '). El despliegue no continúa." }
        $latest = Get-Item -LiteralPath (Join-Path $backupDir $outcome.File)
        $record.backup = $latest.Name
        Write-Host "    Respaldo: $($latest.Name) ($([math]::Round($latest.Length / 1KB)) KB); SHA-256, backup_runs y temporales verificados"
    }

    # 5. Construcción desde el commit ---------------------------------------------------------------------------------
    Step 'construccion' "Construyendo desde git archive $short..."
    # G-F.3: el código que se compila se extrae en una carpeta privada (nadie más puede alterarlo antes del build).
    Invoke-AjhResidueSweep
    $workDir = New-AjhPrivateDirectory -Purpose 'deploy'
    $zip = Join-Path $workDir 'source.zip'
    Invoke-Native git -C $repoRoot archive --format=zip -o $zip $sha | Out-Null
    if ($LASTEXITCODE -ne 0) { Fail 'git archive falló.' }
    Expand-Archive -LiteralPath $zip -DestinationPath (Join-Path $workDir 'src')
    $labels = @('--build-arg', "AJH_REVISION=$sha", '--build-arg', "AJH_REF=$Ref")
    foreach ($target in @(@{ Tag = $images.Backend; Dir = 'backend' }, @{ Tag = $images.Web; Dir = 'frontend' })) {
        $output = Invoke-Native docker build -q @labels -t $target.Tag (Join-Path (Join-Path $workDir 'src') $target.Dir)
        if ($LASTEXITCODE -ne 0) { $output | Select-Object -Last 15 | ForEach-Object { Write-Host "    $_" }; Fail "La construcción de $($target.Tag) falló." }
        Write-Host "    $($target.Tag) -> $(($output | Select-Object -Last 1))"
    }

    # 6. Verificación de etiquetas y compatibilidad ------------------------------------------------------------------
    Step 'verificacion' 'Verificando etiquetas y migraciones de las imágenes...'
    foreach ($image in $images.Values) {
        $revision = Get-ImageLabel $image 'org.opencontainers.image.revision'
        if ($revision -ne $sha) { Fail "La imagen $image declara la revisión '$revision', no $sha." }
    }
    $imagePlan = Test-MigrationCompatibility (Get-ImageMigrations $images.Backend) $dbBefore
    if (-not $imagePlan.Compatible) { Fail "Incompatible con la imagen $($images.Backend): $($imagePlan.Reason)" }
    if ($imagePlan.Head -ne $plan.Head) { Fail "La imagen llega a $($imagePlan.Head), pero el commit declara $($plan.Head)." }
    $record.image_ids = @{ backend = (Get-ImageId $images.Backend); web = (Get-ImageId $images.Web) }
    Write-Host "    Etiquetas correctas; migraciones a aplicar: $(if ($imagePlan.Pending) { $imagePlan.Pending -join ', ' } else { 'ninguna' })"

    # 7. Migraciones ---------------------------------------------------------------------------------------------------
    # G-F.1: las imágenes en uso se marcan como :previous recién aquí (despliegue real, justo antes del primer cambio),
    # nunca en el plan. Conservan además su propia etiqueta; sirven para volver atrás si el arranque falla sin migraciones.
    foreach ($pair in @(@{ C = $names.Api; Repo = $names.BackendRepo; Key = 'Backend' }, @{ C = $names.Web; Repo = $names.WebRepo; Key = 'Web' })) {
        $id = Get-ContainerImageId $pair.C
        if ($id) { Invoke-DockerQuiet tag $id "$($pair.Repo):previous"; $previous[$pair.Key] = "$($pair.Repo):previous" }
    }
    $record.previous_images = @{ backend = $previous.Backend; web = $previous.Web }
    Step 'migracion' 'Aplicando migraciones con la imagen nueva (contenedor efímero)...'
    $code = Invoke-ComposeFor $repoRoot $Project $ComposeFile $images @('run', '--rm', '--no-deps', '-T', 'migrate')
    $dbAfterMigrate = Get-DbRevision $repoRoot $names.Db
    $record.migrations_applied = @($imagePlan.Pending | Where-Object { $_ })
    if ($dbAfterMigrate -ne $dbBefore) { $migrated = $true }
    if ($code -ne 0) {
        $record.db_after = $dbAfterMigrate
        Fail "Las migraciones fallaron (código $code). La base quedó en '$dbAfterMigrate'; los servicios en marcha no se tocaron."
    }
    if ($dbAfterMigrate -ne $imagePlan.Head) { Fail "Tras migrar, la base está en '$dbAfterMigrate' y no en $($imagePlan.Head)." }

    # 8. Arranque ordenado --------------------------------------------------------------------------------------------
    Step 'arranque' 'Arrancando api, pilot-ats y web con la imagen del commit...'
    $servicesTouched = $true
    if ((Invoke-ComposeFor $repoRoot $Project $ComposeFile $images @('up', '-d', '--no-build', '--no-deps', 'api', 'pilot-ats')) -ne 0) { Fail 'No se pudo arrancar la API.' }
    Wait-ContainerHealthy $names.Api $HealthSeconds
    if ((Invoke-ComposeFor $repoRoot $Project $ComposeFile $images @('up', '-d', '--no-build', '--no-deps', 'web')) -ne 0) { Fail 'No se pudo arrancar el panel.' }

    # 9. Salud y verificación funcional -------------------------------------------------------------------------------
    Step 'salud' 'Comprobando salud, versión real y estado operativo...'
    Wait-ContainerHealthy $names.Pilot 180
    $health = Get-ApiHealth $names.Api
    if ($health.revision -ne $sha) { Fail "La API responde con la revisión '$($health.revision)', no $sha." }
    $version = (Wait-HttpInContainer $names.Web 'http://127.0.0.1:8080/version.json') | ConvertFrom-Json
    if ($version.revision -ne $sha) { Fail "El panel informa la revisión '$($version.revision)', no $sha." }
    $index = Wait-HttpInContainer $names.Web 'http://127.0.0.1:8080/'
    if ($index -notmatch '<div id="root">') { Fail 'El panel no sirve la aplicación.' }
    foreach ($pair in @(@{ C = $names.Api; I = $record.image_ids.backend }, @{ C = $names.Pilot; I = $record.image_ids.backend }, @{ C = $names.Web; I = $record.image_ids.web })) {
        if ((Get-ContainerImageId $pair.C) -ne $pair.I) { Fail "$($pair.C) no está usando la imagen construida." }
    }
    $apiCount = @(Invoke-Native docker ps --filter "label=com.docker.compose.project=$Project" --filter 'label=com.docker.compose.service=api' -q).Count
    if ($apiCount -ne 1) { Fail "Hay $apiCount contenedores de API: debe haber exactamente uno (la sincronización de Gmail no se debe duplicar)." }
    $snapshotAfter = Get-DbSnapshot $repoRoot $names.Db
    if ($snapshotBefore -and $snapshotAfter) {
        if ($snapshotAfter.policy_id -ne $snapshotBefore.policy_id -or $snapshotAfter.policy_mode -ne $snapshotBefore.policy_mode -or $snapshotAfter.paused -ne $snapshotBefore.paused) {
            Fail 'La política de autonomía o su parada cambiaron durante el despliegue.'
        }
        if ($snapshotBefore.gmail_watermark -and (-not $snapshotAfter.gmail_watermark -or [datetime]$snapshotAfter.gmail_watermark -lt [datetime]$snapshotBefore.gmail_watermark)) {
            Fail 'El checkpoint de Gmail retrocedió: eso abriría una recuperación histórica no autorizada.'
        }
    }
    $scheduleAfter = Get-ApiSchedule $names.Api
    if ($scheduleBefore -and $scheduleAfter -and (($scheduleBefore | ConvertTo-Json -Compress) -ne ($scheduleAfter | ConvertTo-Json -Compress))) {
        Fail "La configuración de la sincronización programada cambió: antes $($scheduleBefore | ConvertTo-Json -Compress), ahora $($scheduleAfter | ConvertTo-Json -Compress)."
    }
    $record.db_after = Get-DbRevision $repoRoot $names.Db
    Write-Host "    API y panel en $short; base en $($record.db_after); política, parada y checkpoint de Gmail intactos"

    # 10. Registro y punteros -----------------------------------------------------------------------------------------
    Step 'registro' 'Registrando el despliegue...'
    Invoke-DockerQuiet tag $images.Backend $names.BackendPointer
    Invoke-DockerQuiet tag $images.Web $names.WebPointer
    Save-DeployState $repoRoot ([ordered]@{ commit = $sha; ref = $Ref; deployed_at = (Get-Date).ToString('o'); backend_image = $images.Backend
                                            web_image = $images.Web; alembic = $record.db_after })
    $record.result = 'ok'
    Write-Host "Despliegue completado: $Ref @ $short (base $($record.db_after))."
}
catch {
    $exitCode = 1
    $record.error = $_.Exception.Message
    Write-Warning "Despliegue fallido en el paso '$($record.step)': $($_.Exception.Message)"
    if ($servicesTouched -and -not $migrated -and $previous -and $previous.Backend) {
        # Sin migraciones aplicadas en este despliegue: volver a las imágenes anteriores es seguro.
        Write-Warning 'No se aplicó ninguna migración: volviendo a las imágenes anteriores...'
        $back = @{ Backend = $previous.Backend; Web = $previous.Web }
        if ((Invoke-ComposeFor $repoRoot $Project $ComposeFile $back @('up', '-d', '--no-build', '--no-deps', 'api', 'pilot-ats', 'web')) -eq 0) {
            try { Wait-ContainerHealthy $names.Api $HealthSeconds; $record.rollback = 'previous_images'; Write-Warning 'Servicios restaurados con las imágenes anteriores.' }
            catch { $record.rollback = 'failed'; Write-Warning 'La API no quedó sana con las imágenes anteriores: sigue docs/operaciones/despliegue.md.' }
        }
        else { $record.rollback = 'failed'; Write-Warning 'No se pudieron restaurar las imágenes anteriores: sigue docs/operaciones/despliegue.md.' }
    }
    elseif ($migrated) {
        $record.rollback = 'none_migrations_applied'
        Write-Warning 'Ya se aplicaron migraciones: no hay vuelta automática ni downgrade. Sigue docs/operaciones/despliegue.md (sección Recuperación).'
    }
}
finally {
    $record.finished = (Get-Date).ToString('o')
    if ($PlanOnly) { Write-Host "Plan: resultado '$($record.result)'$(if ($record.error) { " ($($record.error))" }) (no se registra en logs/despliegues.jsonl)." }
    else { try { Add-DeployRecord $repoRoot $record } catch { Write-Warning 'No se pudo escribir logs/despliegues.jsonl.' } }
    if ($workDir) {
        $cleanup = Remove-AjhPrivateDirectory -Path $workDir
        if (-not $cleanup.Removed) { $exitCode = 1; Write-Warning 'La limpieza de la carpeta de construcción no terminó: revisa la advertencia anterior.' }
    }
    Remove-AjhDockerConfig
    if ($Log) { Stop-Transcript | Out-Null }
}
exit $exitCode
