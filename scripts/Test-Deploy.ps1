# G-F: pruebas del despliegue controlado en un entorno DESECHABLE.
#   ./scripts/Test-Deploy.ps1
# - Clona este repositorio en una carpeta temporal y le copia los cambios sin confirmar (los commits de prueba se crean
#   SOLO en ese clon, con una identidad ficticia; el repositorio real no cambia).
# - Usa un proyecto Compose propio (ajh-deploytest): base, volúmenes, redes, imágenes (ajh-deploytest-*) y secretos
#   aleatorios propios; sin puertos publicados, sin tareas programadas y sin Gmail. Nunca toca ai-job-hunter.
# - Al terminar elimina los contenedores, redes y volúmenes del proyecto de prueba (datos de prueba). Las imágenes de
#   prueba y la carpeta temporal se conservan (se indica dónde) para poder revisarlas.
param([string]$Project = 'ajh-deploytest', [int]$HealthSeconds = 90)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'DeployLib.ps1')
$repoRoot = Split-Path -Parent $PSScriptRoot
if ($Project -eq $script:DeployProductionProject) { throw 'Test-Deploy no puede usar el proyecto de producción.' }
Initialize-DockerCli
Wait-DockerEngine 120
$names = Get-DeployNames $Project
$results = New-Object System.Collections.Generic.List[object]
$work = New-AjhPrivateDirectory -Purpose 'deploytest'   # G-F.3: privada; se conserva al terminar para revisarla
$clone = Join-Path $work 'repo'
$override = Join-Path $work 'override.yml'
$id = @{ User = 'jobhunter'; Db = 'ai_job_hunter' }

function Check([string]$Name, [bool]$Ok, [string]$Detail = '') {
    $results.Add([pscustomobject]@{ Prueba = $Name; Resultado = $(if ($Ok) { 'OK' } else { 'FALLA' }); Detalle = $Detail })
    Write-Host ("  [{0}] {1}{2}" -f $(if ($Ok) { 'OK' } else { 'FALLA' }), $Name, $(if ($Detail) { " — $Detail" } else { '' }))
}
function RandomHex([int]$Bytes) { $b = New-Object byte[] $Bytes; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b); -join ($b | ForEach-Object { $_.ToString('x2') }) }
function GitC { $out = Invoke-Native git -C $clone @args; if ($LASTEXITCODE -ne 0) { throw "git $($args -join ' ') falló: $out" }; return $out }
function CommitAll([string]$Message) {
    GitC add -A | Out-Null
    Invoke-Native git -C $clone -c user.name='Prueba despliegue' -c user.email='prueba@example.invalid' commit -q -m $Message | Out-Null
    return ((GitC rev-parse HEAD) -join '').Trim()
}
function Run([string]$ScriptName, [string[]]$Arguments) {
    $script = Join-Path $clone "scripts\$ScriptName"
    $previous = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try { $out = & powershell -NoProfile -ExecutionPolicy Bypass -File $script @Arguments 2>&1 | ForEach-Object { "$_" } }
    finally { $ErrorActionPreference = $previous }
    return @{ Code = $LASTEXITCODE; Output = ($out -join "`n") }
}
function Deploy([string]$Ref, [string]$Sha) { Run 'Deploy-Local.ps1' @('-Ref', $Ref, '-Commit', $Sha, '-Project', $Project, '-ComposeFile', $override, '-SkipBackup', '-HealthSeconds', "$HealthSeconds") }
function StartLocal([string[]]$Extra = @()) { Run 'Start-Local.ps1' (@('-Project', $Project, '-ComposeFile', $override) + $Extra) }
function Sql([string]$Query) { ((Invoke-Native docker exec $names.Db psql -U $id.User -d $id.Db -tAc $Query) -join '').Trim() }
function Compose([hashtable]$Images, [string[]]$Arguments) { Invoke-ComposeFor $clone $Project @($override) $Images $Arguments }
function LastRecord { (Get-Content -Encoding UTF8 (Join-Path $clone 'logs\despliegues.jsonl') | Select-Object -Last 1) | ConvertFrom-Json }
function Reset-Environment { Compose $null @('down', '-v', '--remove-orphans') | Out-Null }

# ---------------------------------------------------------------- G-F.1: estado del entorno para probar -PlanOnly
function Plan([string]$Ref, [string]$Sha, [string[]]$Extra = @()) { Run 'Deploy-Local.ps1' (@('-Ref', $Ref, '-Commit', $Sha, '-Project', $Project, '-ComposeFile', $override, '-PlanOnly') + $Extra) }
function UnixNow { [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() }
# Huella del contenido de la base: por tabla, filas y md5 de todas las filas ordenadas (sin funciones propias: solo lectura).
$fingerprintSql = "SELECT string_agg(t.table_name || '=' || (xpath('/row/h/text()', query_to_xml(format('SELECT count(*) || '':'' || md5(coalesce(string_agg(x::text, ''|'' ORDER BY x::text), '''')) AS h FROM %I x', t.table_name), false, true, '')))[1]::text, ' ' ORDER BY t.table_name) FROM information_schema.tables t WHERE t.table_schema = 'public' AND t.table_type = 'BASE TABLE'"
function Get-EnvironmentState {
    $containers = @(Invoke-Native docker ps -aq --no-trunc --filter "label=com.docker.compose.project=$Project") | ForEach-Object {
        (Invoke-Native docker inspect -f '{{.Id}} {{.Name}} {{.Image}} {{.State.Status}} {{.State.StartedAt}} {{.RestartCount}}' $_) -join '' }
    $files = foreach ($dir in @('.deploy', 'logs', 'backups')) {
        $path = Join-Path $clone $dir
        if (Test-Path -LiteralPath $path) { Get-ChildItem -LiteralPath $path -Recurse -File | ForEach-Object { "$($_.FullName.Substring($clone.Length))=$((Get-FileHash -LiteralPath $_.FullName).Hash)" } }
        else { "$dir=ausente" }
    }
    $dbRunning = ((Invoke-Native docker inspect -f '{{.State.Status}}' $names.Db) -join '').Trim() -eq 'running'
    return [ordered]@{
        Imagenes   = (@(Invoke-Native docker images --no-trunc --format '{{.Repository}}:{{.Tag}}={{.ID}}') | Sort-Object) -join ' '
        Contenedores = (@($containers) | Sort-Object) -join ' | '
        Volumenes  = (@(Invoke-Native docker volume ls -q) | Sort-Object) -join ' '
        Redes      = (@(Invoke-Native docker network ls -q --no-trunc) | Sort-Object) -join ' '
        Archivos   = (@($files) | Sort-Object) -join ' '
        Git        = (@(Invoke-Native git -C $clone status --porcelain --untracked-files=all) + @(Invoke-Native git -C $clone rev-parse HEAD)) -join ' '
        Base       = $(if ($dbRunning) { Sql $fingerprintSql } else { 'detenida' })
    }
}
function Get-SideEffectEvents([long]$Since, [long]$Until) {
    # Eventos de Docker con efectos (crear/arrancar/parar contenedores, etiquetar/construir/borrar imágenes, volúmenes, redes).
    # Se ignoran los exec (consultas de solo lectura, healthchecks) y los eventos de producción, que no son de esta prueba.
    $lines = @(Invoke-Native docker events --since "$Since" --until "$Until" --format '{{json .}}')
    $effects = foreach ($line in $lines) {
        try { $event = $line | ConvertFrom-Json } catch { continue }
        $action = [string]$event.Action
        if ($action -like 'exec_*' -or $action -like 'health_status*') { continue }
        $attributes = $event.Actor.Attributes
        $name = [string]$attributes.name
        $composeProject = [string]$attributes.'com.docker.compose.project'
        if ($composeProject -eq $script:DeployProductionProject -or $name -like "$($script:DeployProductionProject)*") { continue }
        if ($event.Type -in @('container', 'image', 'volume', 'network', 'builder')) { "$($event.Type) $action $name" }
    }
    return @($effects)
}
function Test-PlanWithoutSideEffects([string]$Label, [scriptblock]$Action) {
    # Ejecuta el plan comparando el estado completo antes y después y los eventos de Docker de ese intervalo.
    $before = Get-EnvironmentState
    $since = UnixNow
    $r = & $Action
    Start-Sleep -Seconds 1
    $until = UnixNow + 1
    $after = Get-EnvironmentState
    $labels = @{ Imagenes = 'no cambia etiquetas ni identificadores de imágenes'; Contenedores = 'no crea, inicia, detiene ni recrea contenedores'
                 Volumenes = 'no crea ni borra volúmenes'; Redes = 'no crea ni borra redes'
                 Archivos = 'no escribe .deploy/, logs/ (registro ni transcripción) ni backups/'; Git = 'no cambia el repositorio'
                 Base = 'no modifica la base (contenido idéntico, sin migraciones)' }
    foreach ($key in $before.Keys) { Check "PlanOnly ($Label): $($labels[$key])" ($before[$key] -eq $after[$key]) '' }
    $events = Get-SideEffectEvents $since $until
    Check "PlanOnly ($Label): Docker no registra operaciones con efectos" ($events.Count -eq 0) (($events | Select-Object -First 5) -join '; ')
    return $r
}

try {
    # ---------------------------------------------------------------- preparación
    Write-Host "Preparando el entorno desechable en $work ..."
    New-Item -ItemType Directory -Path (Join-Path $work 'secrets') -Force | Out-Null
    Invoke-Native git clone --quiet --no-hardlinks $repoRoot $clone | Out-Null
    foreach ($line in (Invoke-Native git -C $repoRoot status --porcelain --untracked-files=all)) {
        $path = $line.Substring(3); if ($path -match ' -> ') { $path = ($path -split ' -> ')[1] }
        $source = Join-Path $repoRoot $path; $target = Join-Path $clone $path
        if (Test-Path -LiteralPath $source -PathType Leaf) { New-Item -ItemType Directory -Path (Split-Path $target) -Force | Out-Null; Copy-Item -LiteralPath $source $target -Force }
        elseif (Test-Path -LiteralPath $target) { GitC rm -q -- $path | Out-Null }
    }
    GitC checkout -q -b deploy-test | Out-Null
    $c1 = CommitAll 'G-F: candidato de prueba'
    GitC branch main origin/main | Out-Null
    $mainSha = ((GitC rev-parse main) -join '').Trim()
    Copy-Item (Join-Path $clone '.env.example') (Join-Path $clone '.env')
    $secretFiles = @{ postgres_password = RandomHex 24; postgres_app_password = RandomHex 24; api_token = RandomHex 32; gmail_token_key = RandomHex 32; smtp_password = ''; gmail_client = '' }
    $yaml = "services:`n  api:`n    ports: !reset []`n    environment:`n      SCHEDULER_ENABLED: `"false`"`n  web:`n    ports: !reset []`nsecrets:`n"
    foreach ($key in $secretFiles.Keys) {
        $ext = if ($key -eq 'gmail_client') { 'json' } else { 'txt' }
        $file = Join-Path $work "secrets\$key.$ext"
        [IO.File]::WriteAllText($file, $secretFiles[$key], (New-Object Text.UTF8Encoding $false))
        $yaml += "  ${key}:`n    file: $($file -replace '\\', '/')`n"
    }
    [IO.File]::WriteAllText($override, $yaml, (New-Object Text.UTF8Encoding $false))
    Reset-Environment
    $c1s = $c1.Substring(0, 12)
    Write-Host "Candidato C1 = $c1s (copia del árbol de trabajo); main = $($mainSha.Substring(0, 12))"

    # ---------------------------------------------------------------- OPS.10-K: comprobaciones estáticas
    Write-Host 'OPS.10-K: la base no se recrea y el respaldo se verifica antes de construir:'
    $deployPath = Join-Path $clone 'scripts\Deploy-Local.ps1'
    $deployText = Get-Content -Raw -Encoding UTF8 $deployPath
    $dbUps = @([regex]::Matches($deployText, "@\('up'[^)]*'db'\)") | ForEach-Object { $_.Value })
    Check 'El paso 3 usa --no-recreate para la base' ($dbUps.Count -eq 1 -and $dbUps[0] -eq "@('up', '-d', '--no-build', '--no-deps', '--no-recreate', 'db')") ($dbUps -join ' ; ')
    Check 'El despliegue no fuerza ni intenta recrear la base como recuperación' ($deployText -notmatch 'force-recreate' -and $deployText -notmatch "'rm',\s*'-f'[^)]*Db") ''
    $posVerify = $deployText.IndexOf('Test-BackupOutcome -Before'); $posBuild = $deployText.IndexOf("New-AjhPrivateDirectory -Purpose 'deploy'")
    $posPrevious = $deployText.IndexOf('$($pair.Repo):previous'); $posMigrate = $deployText.IndexOf("'run', '--rm', '--no-deps', '-T', 'migrate'")
    $posStart = $deployText.IndexOf("'up', '-d', '--no-build', '--no-deps', 'api', 'pilot-ats'")
    Check 'La verificación del respaldo ocurre antes de construir, etiquetar :previous, migrar y arrancar servicios' ($posVerify -gt 0 -and $posVerify -lt $posBuild -and $posBuild -lt $posPrevious -and $posPrevious -lt $posMigrate -and $posMigrate -lt $posStart) "$posVerify < $posBuild < $posPrevious < $posMigrate < $posStart"
    Check 'Una verificación no satisfactoria detiene el despliegue (Fail)' ($deployText -match 'if \(\$outcome\.Problems\.Count\) \{ Fail ') ''

    # Funciones de la verificación extraídas con el analizador (sin ejecutar Deploy-Local.ps1).
    $parseErrors = $null
    $deployAst = [System.Management.Automation.Language.Parser]::ParseFile($deployPath, [ref]$null, [ref]$parseErrors)
    $wanted = @('Get-BackupResidueState', 'Get-BackupRunsMaxId', 'Get-BackupRunsAfter', 'Test-BackupOutcome')
    $fnAsts = @($deployAst.FindAll({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $wanted -contains $n.Name }, $true))
    Check 'Deploy-Local.ps1 sin errores de sintaxis y con las 4 funciones de verificación' (@($parseErrors).Count -eq 0 -and $fnAsts.Count -eq 4) "$($fnAsts.Count) funciones"
    foreach ($fn in $fnAsts) { . ([scriptblock]::Create($fn.Extent.Text)) }

    $bk = Join-Path $work 'respaldos-prueba'
    $t0 = (Get-Date).AddMinutes(-1)
    $none = @{ Temp = @(); Probes = @(); Volumes = @() }
    function Reset-Backups { if (Test-Path $bk) { Remove-Item -LiteralPath $bk -Recurse -Force }; New-Item -ItemType Directory -Path $bk | Out-Null }
    function New-TestBackup([string]$Name, [byte[]]$Bytes = [byte[]](1..64), [string]$Hash = 'real') {
        $path = Join-Path $bk $Name; [IO.File]::WriteAllBytes($path, $Bytes)
        if ($Hash -eq 'real') { $Hash = Get-FileSha256 $path }
        if ($Hash) { [IO.File]::WriteAllText("$path.sha256", "$Hash  $Name`n", (New-Object Text.UTF8Encoding $false)) }
    }
    function RunsFor([string]$Name, [string[]]$Kinds = @('backup', 'verify'), [string]$Status = 'ok') {
        $i = 0; @($Kinds | ForEach-Object { $i++; [pscustomobject]@{ Id = $i; Kind = $_; Status = $Status; File = $Name } })
    }
    function Outcome($Before, $After, $Runs, [string[]]$BackupsBefore = @()) {
        Test-BackupOutcome -Before $Before -After $After -BackupsBefore $BackupsBefore -BackupDir $bk -Started $t0 -Runs $Runs
    }
    $f1 = 'ai-job-hunter-20990101-000001.ajhbak'; $f2 = 'ai-job-hunter-20990101-000002.ajhbak'
    $hexA = RandomHex 16; $hexB = RandomHex 16

    Reset-Backups; New-TestBackup $f1
    $o = Outcome $none $none (RunsFor $f1); Check 'Respaldo correcto y sin residuos: continúa' ($o.Problems.Count -eq 0 -and $o.File -eq $f1) ($o.Problems -join '; ')
    Reset-Backups
    $o = Outcome $none $none (RunsFor $f1); Check 'Sin archivo de respaldo: se detiene' ($o.Problems -match 'no se encontró un archivo de respaldo nuevo').Count ($o.Problems -join '; ')
    Reset-Backups; New-TestBackup $f1 ([byte[]]@())
    $o = Outcome $none $none (RunsFor $f1); Check 'Archivo vacío: se detiene' (@($o.Problems -match 'está vacío').Count -eq 1) ($o.Problems -join '; ')
    Reset-Backups; New-TestBackup $f1 ([byte[]](1..64)) ('0' * 64)
    $o = Outcome $none $none (RunsFor $f1); Check 'SHA-256 incorrecto: se detiene' (@($o.Problems -match 'no coincide con su .sha256').Count -eq 1) ($o.Problems -join '; ')
    Reset-Backups; New-TestBackup $f1 ([byte[]](1..64)) ''
    $o = Outcome $none $none (RunsFor $f1); Check 'Sin archivo .sha256: se detiene' (@($o.Problems -match 'falta .*\.sha256').Count -eq 1) ($o.Problems -join '; ')
    Reset-Backups; New-TestBackup $f1
    $o = Outcome $none $none (RunsFor $f1 @('verify')); Check "Sin registro 'backup ok': se detiene" (@($o.Problems -match "falta el registro 'backup ok'").Count -eq 1) ($o.Problems -join '; ')
    $o = Outcome $none $none (RunsFor $f1 @('backup')); Check "Sin registro 'verify ok': se detiene" (@($o.Problems -match "falta el registro 'verify ok'").Count -eq 1) ($o.Problems -join '; ')
    $o = Outcome $none $none (RunsFor $f2); Check 'Registros de otro archivo: se detiene' (@($o.Problems -match 'corresponde a otro archivo').Count -eq 2 -and @($o.Problems -match 'falta el registro').Count -eq 2) ($o.Problems -join '; ')
    $o = Outcome $none $none (@(RunsFor $f1) + @([pscustomobject]@{ Id = 9; Kind = 'verify'; Status = 'failed'; File = $f1 })); Check 'Un registro fallido del respaldo: se detiene' (@($o.Problems -match "estado 'failed'").Count -eq 1) ($o.Problems -join '; ')
    $o = Outcome $none @{ Temp = @("ajh-backup-$hexA"); Probes = @(); Volumes = @() } (RunsFor $f1); Check 'Carpeta ajh-backup-* nueva persistente: se detiene' (@($o.Problems -match "ajh-backup-$hexA").Count -eq 1) ($o.Problems -join '; ')
    $o = Outcome $none @{ Temp = @("ajh-restore-$hexA"); Probes = @(); Volumes = @() } (RunsFor $f1); Check 'Carpeta ajh-restore-* nueva persistente: se detiene' (@($o.Problems -match "ajh-restore-$hexA").Count -eq 1) ($o.Problems -join '; ')
    $o = Outcome $none @{ Temp = @(); Probes = @('ajh-restore-probe-1234abcd'); Volumes = @() } (RunsFor $f1); Check 'Contenedor ajh-restore-probe-* nuevo persistente: se detiene' (@($o.Problems -match 'ajh-restore-probe-1234abcd').Count -eq 1) ($o.Problems -join '; ')
    $o = Outcome $none @{ Temp = @(); Probes = @(); Volumes = @('ajh-verify-pilot-1234abcd') } (RunsFor $f1); Check 'Volumen ajh-verify-pilot-* nuevo persistente: se detiene' (@($o.Problems -match 'ajh-verify-pilot-1234abcd').Count -eq 1) ($o.Problems -join '; ')
    $old = @{ Temp = @("ajh-restore-$hexB"); Probes = @('ajh-restore-probe-0000aaaa'); Volumes = @('ajh-verify-pilot-0000aaaa') }
    $o = Outcome $old $old (RunsFor $f1); Check 'Recursos que ya existían: se informan, no se atribuyen ni detienen' ($o.Problems.Count -eq 0 -and $o.Preexisting.Count -eq 3) ($o.Preexisting -join '; ')
    Reset-Backups; New-TestBackup $f1; New-TestBackup $f2
    $o = Outcome $none $none (RunsFor $f2); Check 'Dos archivos nuevos (pertenencia ambigua): se detiene' (@($o.Problems -match 'no se puede atribuir').Count -eq 1) ($o.Problems -join '; ')
    $o = Outcome $none $none (RunsFor $f1) @($f1, $f2); Check 'Un archivo anterior no se atribuye a esta ejecución' (@($o.Problems -match 'no se encontró un archivo de respaldo nuevo').Count -eq 1) ($o.Problems -join '; ')

    # Recogida de datos: carpetas reales en una base temporal de prueba (nunca la real) y errores de Docker/PostgreSQL.
    $residueDir = Join-Path $work "ajh-backup-$hexB"; New-Item -ItemType Directory -Path $residueDir | Out-Null
    $env:AJH_PRIVATE_TEMP_BASE = $work
    try { $state = Get-BackupResidueState } finally { Remove-Item Env:AJH_PRIVATE_TEMP_BASE -ErrorAction SilentlyContinue }
    Check 'La fotografía de residuos ve las carpetas ajh-backup-* y no las borra' (@($state.Temp) -contains "ajh-backup-$hexB" -and (Test-Path $residueDir)) (@($state.Temp) -join ', ')
    Remove-Item -LiteralPath $residueDir -Force
    $dockerError = $null; try { & { function Invoke-Native { $global:LASTEXITCODE = 1; 'error simulado' }; $null = Get-BackupResidueState } } catch { $dockerError = $_.Exception.Message }
    Check 'Error al consultar Docker: se detiene (no se da por limpio)' ($dockerError -match 'No se pudieron consultar') $dockerError
    $pgError = $null; try { & { function Invoke-Native { $global:LASTEXITCODE = 2; 'error simulado' }; $null = Get-BackupRunsMaxId $clone 'contenedor-inexistente' } } catch { $pgError = $_.Exception.Message }
    Check 'Error al consultar PostgreSQL: se detiene' ($pgError -match 'No se pudo consultar backup_runs') $pgError
    $odd = $null; try { & { function Invoke-Native { $global:LASTEXITCODE = 0; 'respuesta inesperada' }; $null = Get-BackupRunsAfter $clone 'x' 0 } } catch { $odd = $_.Exception.Message }
    Check 'Respuesta de backup_runs que no se puede interpretar: se detiene' ($odd -match 'no se puede verificar') $odd
    Remove-Item -LiteralPath $bk -Recurse -Force

    # ---------------------------------------------------------------- Git
    Write-Host 'Git y referencia:'
    Add-Content (Join-Path $clone 'README.md') 'cambio sin preparar'
    $r = Deploy 'deploy-test' $c1; Check 'Árbol con cambios sin preparar' ($r.Code -ne 0 -and $r.Output -match 'no está limpio') 'rechazado antes de construir'
    GitC add README.md | Out-Null
    $r = Deploy 'deploy-test' $c1; Check 'Árbol con cambios preparados' ($r.Code -ne 0 -and $r.Output -match '1 con cambios preparados') 'rechazado'
    GitC reset -q --hard | Out-Null
    Set-Content (Join-Path $clone 'archivo-nuevo.txt') 'x'
    $r = Deploy 'deploy-test' $c1; Check 'Árbol con archivo sin seguimiento' ($r.Code -ne 0 -and $r.Output -match 'sin seguimiento') 'rechazado'
    Remove-Item (Join-Path $clone 'archivo-nuevo.txt')
    $r = Deploy 'deploy-test' $mainSha; Check 'Commit distinto del de la referencia' ($r.Code -ne 0 -and $r.Output -match 'no a ') 'rechazado'
    $r = Deploy 'rama-que-no-existe' $c1; Check 'Referencia inexistente' ($r.Code -ne 0 -and $r.Output -match 'no es una rama ni un tag') 'rechazado'
    $r = Deploy 'deploy-test' 'xyz'; Check 'SHA no válido' ($r.Code -ne 0 -and $r.Output -match 'SHA de 7 a 40') 'rechazado'

    # ---------------------------------------------------------------- despliegue limpio desde cero
    Write-Host 'Despliegue desde una base vacía:'
    # OPS.10-K: sin contenedor de base, el despliegue se niega antes de construir y no la crea.
    $imagesNone = @(Invoke-Native docker images -q --filter "reference=$Project-*").Count
    $r = Deploy 'deploy-test' $c1
    $dbAbsent = ((Invoke-Native docker ps -aq --filter "name=^/$($names.Db)$") -join '').Trim()
    Check 'Base ausente: el despliegue se detiene sin crearla ni construir' ($r.Code -ne 0 -and $r.Output -match 'no existe' -and (LastRecord).step -eq 'base' -and -not $dbAbsent -and @(Invoke-Native docker images -q --filter "reference=$Project-*").Count -eq $imagesNone) (LastRecord).error
    Compose $null @('up', '-d', '--no-build', '--no-deps', 'db') | Out-Null   # instalación nueva: la base se crea antes
    Wait-ContainerHealthy $names.Db 180
    $r = Deploy 'deploy-test' $c1
    Check 'Despliegue de C1 sobre base vacía' ($r.Code -eq 0) ($r.Output -split "`n" | Select-Object -Last 1)
    if ($r.Code -ne 0) { Write-Host $r.Output; throw 'El despliegue base falló: no tiene sentido seguir.' }
    $health = Get-ApiHealth $names.Api
    Check 'API informa la revisión desplegada' ($health.revision -eq $c1) $health.revision
    $version = (Wait-HttpInContainer $names.Web 'http://127.0.0.1:8080/version.json') | ConvertFrom-Json
    Check 'Panel informa la revisión desplegada' ($version.revision -eq $c1) $version.revision
    Check 'Base migrada hasta la cabeza' ((Get-DbRevision $clone $names.Db) -eq '0021_gmail_history_audit') (Get-DbRevision $clone $names.Db)
    foreach ($image in @("$($names.BackendRepo):$c1s", "$($names.WebRepo):$c1s")) {
        Check "Etiqueta de revisión en $image" ((Get-ImageLabel $image 'org.opencontainers.image.revision') -eq $c1) (Get-ImageLabel $image 'io.ai-job-hunter.components')
    }
    $backendId = Get-ImageId "$($names.BackendRepo):$c1s"
    Check 'api, pilot-ats y migrate usan la misma imagen del commit' (((Get-ContainerImageId $names.Api) -eq $backendId) -and ((Get-ContainerImageId $names.Pilot) -eq $backendId)) $backendId.Substring(7, 12)
    Check 'Punteros :local/:latest siguen a la versión desplegada' (((Get-ImageId $names.BackendPointer) -eq $backendId) -and ((Get-ImageId $names.WebPointer) -eq (Get-ImageId "$($names.WebRepo):$c1s"))) ''
    $state = Get-DeployState $clone
    Check 'Estado .deploy/current.json registra el commit' ($state.commit -eq $c1) $state.ref
    Check 'Historial de despliegues registra el éxito' ((LastRecord).result -eq 'ok') ((LastRecord).migrations_applied -join ',')

    # Datos que el despliegue nunca debe alterar: política, parada y checkpoint de Gmail (sin conexión real).
    Sql "INSERT INTO email_integrations (provider, status, messages_seen, watermark) VALUES ('gmail', 'disconnected', 0, now() - interval '2 hours') ON CONFLICT (provider) DO UPDATE SET watermark = EXCLUDED.watermark" | Out-Null
    $before = Get-DbSnapshot $clone $names.Db
    $runsBefore = Sql 'SELECT count(*) FROM email_sync_runs'

    Write-Host 'Reintento e inicio sin reconstruir:'
    $r = Deploy 'deploy-test' $c1
    Check 'Reintento del mismo commit (idempotente)' ($r.Code -eq 0 -and @((LastRecord).migrations_applied).Count -eq 0) 'sin migraciones pendientes'
    $after = Get-DbSnapshot $clone $names.Db
    Check 'El despliegue no cambia la política ni la parada' ($after.policy_id -eq $before.policy_id -and $after.policy_mode -eq $before.policy_mode -and $after.paused -eq $before.paused) "política $($after.policy_id) / $($after.policy_mode)"
    Check 'El despliegue no mueve el checkpoint de Gmail (sin recuperación histórica)' ($after.gmail_watermark -eq $before.gmail_watermark) "$($after.gmail_watermark)"
    Check 'El despliegue no crea pasadas de sincronización' ((Sql 'SELECT count(*) FROM email_sync_runs') -eq $runsBefore) ''
    $schedule = Get-ApiSchedule $names.Api
    Check 'Configuración de la sincronización conservada' ($schedule.gmail_poll_minutes -eq 5 -and $schedule.gmail_lookback_days -eq 30) ($schedule | ConvertTo-Json -Compress)
    $imagesBefore = @(Invoke-Native docker images -q --filter "reference=$Project-*").Count
    $apiBefore = (Invoke-Native docker inspect -f '{{.Id}}' $names.Api) -join ''
    $r = StartLocal
    Check 'Start-Local arranca sin construir' ($r.Code -eq 0 -and @(Invoke-Native docker images -q --filter "reference=$Project-*").Count -eq $imagesBefore) 'sin imágenes nuevas'
    Check 'Start-Local no recrea servicios que ya corren con la misma imagen' (((Invoke-Native docker inspect -f '{{.Id}}' $names.Api) -join '') -eq $apiBefore) ''
    $apiCount = @(Invoke-Native docker ps --filter "label=com.docker.compose.project=$Project" --filter 'label=com.docker.compose.service=api' -q).Count
    Check 'Un solo contenedor de API (la sincronización no se duplica)' ($apiCount -eq 1) "$apiCount"

    # ---------------------------------------------------------------- OPS.10-K: la base existente no se recrea
    Write-Host 'Base existente con configuración desfasada (como producción tras OPS.7):'
    $drift = Join-Path $work 'deriva.yml'
    [IO.File]::WriteAllText($drift, "services:`n  db:`n    labels:`n      ajh.prueba.deriva: `"1`"`n", (New-Object Text.UTF8Encoding $false))
    Invoke-ComposeFor $clone $Project @($override, $drift) $null @('up', '-d', '--no-build', '--no-deps', 'db') | Out-Null
    Wait-ContainerHealthy $names.Db 180
    Wait-ContainerHealthy $names.Api 180
    $composeBase = @('compose', '--project-directory', $clone, '-p', $Project, '-f', (Join-Path $clone 'docker-compose.yml'), '-f', $override, '--dry-run', 'up', '-d', '--no-build', '--no-deps')
    $dryPlain = (Invoke-Native docker @composeBase 'db') -join ' '
    $dryNoRecreate = (Invoke-Native docker @composeBase '--no-recreate' 'db') -join ' '
    Check 'Simulación aislada: sin --no-recreate la base se recrearía (la prueba es significativa)' ($dryPlain -match 'Recreate') ''
    Check 'Simulación aislada: con --no-recreate la base no se recrea' ($dryNoRecreate -notmatch 'Recreate') ''
    $dbIdBefore = ((Invoke-Native docker inspect -f '{{.Id}}' $names.Db) -join '').Trim()
    $volumeBefore = ((Invoke-Native docker volume inspect -f '{{.Name}} {{.CreatedAt}}' "$($Project)_postgres_data") -join '').Trim()
    $appsBefore = Sql 'SELECT count(*) FROM applications'
    $r = Deploy 'deploy-test' $c1
    Check 'Base existente y sana: el despliegue continúa' ($r.Code -eq 0) ($r.Output -split "`n" | Select-Object -Last 1)
    Check 'El contenedor de la base conserva su identidad (no se recrea)' (((Invoke-Native docker inspect -f '{{.Id}}' $names.Db) -join '').Trim() -eq $dbIdBefore) $dbIdBefore.Substring(0, 12)
    Check 'El volumen de la base no se elimina ni se sustituye' (((Invoke-Native docker volume inspect -f '{{.Name}} {{.CreatedAt}}' "$($Project)_postgres_data") -join '').Trim() -eq $volumeBefore -and (Sql 'SELECT count(*) FROM applications') -eq $appsBefore) $volumeBefore

    Write-Host 'Base existente que no está sana:'
    $sick = Join-Path $work 'enferma.yml'
    [IO.File]::WriteAllText($sick, "services:`n  db:`n    healthcheck:`n      test: [`"CMD`", `"false`"]`n      interval: 1s`n      timeout: 1s`n      retries: 1`n      start_period: 0s`n", (New-Object Text.UTF8Encoding $false))
    Invoke-ComposeFor $clone $Project @($override, $sick) $null @('up', '-d', '--no-build', '--no-deps', 'db') | Out-Null
    $deadline = (Get-Date).AddSeconds(60)
    while ((Get-Date) -lt $deadline -and ((Invoke-Native docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{end}}' $names.Db) -join '').Trim() -ne 'unhealthy') { Start-Sleep -Seconds 1 }
    $sickId = ((Invoke-Native docker inspect -f '{{.Id}}' $names.Db) -join '').Trim()
    $apiSick = ((Invoke-Native docker inspect -f '{{.Id}}' $names.Api) -join '').Trim()
    $imagesSick = @(Invoke-Native docker images -q --filter "reference=$Project-*").Count
    $r = Deploy 'deploy-test' $c1
    Check 'Base no sana: el despliegue se detiene en el paso 3' ($r.Code -ne 0 -and $r.Output -match 'no está sana' -and (LastRecord).step -eq 'base') (LastRecord).error
    Check 'Base no sana: no se recrea como recuperación, no se construye y la API no se toca' (((Invoke-Native docker inspect -f '{{.Id}}' $names.Db) -join '').Trim() -eq $sickId -and ((Invoke-Native docker inspect -f '{{.Id}}' $names.Api) -join '').Trim() -eq $apiSick -and @(Invoke-Native docker images -q --filter "reference=$Project-*").Count -eq $imagesSick) ''
    Compose $null @('up', '-d', '--no-build', '--no-deps', 'db') | Out-Null   # vuelta a la configuración normal (solo en la prueba)
    Wait-ContainerHealthy $names.Db 180
    Wait-ContainerHealthy $names.Api 180

    # ---------------------------------------------------------------- G-F.1: -PlanOnly estrictamente de solo lectura
    Write-Host '-PlanOnly sin efectos:'
    GitC checkout -q -b deploy-plan | Out-Null
    Add-Content (Join-Path $clone 'docs\operaciones\despliegue.md') "`n<!-- prueba de plan: commit sin imágenes construidas -->"
    $c4 = CommitAll 'prueba: commit sin imágenes construidas'
    GitC checkout -q deploy-test | Out-Null
    $r = Test-PlanWithoutSideEffects 'C1, imágenes existentes, con -Log' { Plan 'deploy-test' $c1 @('-Log') }
    Check 'PlanOnly de C1 termina bien e informa el plan' ($r.Code -eq 0 -and $r.Output -match 'sin cambios en el entorno' -and $r.Output -match 'ya existe y declara el commit') ''
    $r = Test-PlanWithoutSideEffects 'commit sin imágenes' { Plan 'deploy-plan' $c4 }
    Check 'PlanOnly de un commit nuevo no construye sus imágenes' ($r.Code -eq 0 -and $r.Output -match 'no existe: el despliegue la construiría' -and -not (Get-ImageId "$($names.BackendRepo):$($c4.Substring(0, 12))") -and -not (Get-ImageId "$($names.WebRepo):$($c4.Substring(0, 12))")) ''
    Invoke-DockerQuiet stop $names.Db
    $r = Test-PlanWithoutSideEffects 'base detenida' { Plan 'deploy-test' $c1 }
    Check 'PlanOnly con la base detenida se niega y no la inicia' ($r.Code -ne 0 -and $r.Output -match 'no la inicia' -and ((Invoke-Native docker inspect -f '{{.State.Status}}' $names.Db) -join '') -ne 'running') ''
    Invoke-DockerQuiet start $names.Db
    Wait-ContainerHealthy $names.Db 180
    Wait-ContainerHealthy $names.Api 180

    # ---------------------------------------------------------------- imágenes que no corresponden
    Write-Host 'Imágenes y compatibilidad:'
    Invoke-DockerQuiet tag "$($names.BackendRepo):$c1s" "$($names.BackendRepo):aaaaaaaaaaaa"
    Invoke-DockerQuiet tag "$($names.WebRepo):$c1s" "$($names.WebRepo):aaaaaaaaaaaa"
    $r = StartLocal @('-Revision', 'aaaaaaaaaaaa')
    Check 'Imagen con SHA distinto del esperado' ($r.Code -ne 0 -and $r.Output -match 'declara la revisión') 'rechazada'
    $apiNow = (Invoke-Native docker inspect -f '{{.Id}}' $names.Api) -join ''
    $r = Deploy 'main' $mainSha
    Check 'Rama sin las migraciones de la base (main con base en 0021)' ($r.Code -ne 0 -and $r.Output -match 'no conoce') 'rechazado antes de construir'
    Check 'Los servicios en marcha no se tocaron' (((Invoke-Native docker inspect -f '{{.Id}}' $names.Api) -join '') -eq $apiNow) ''
    if (Get-ImageId 'ai-job-hunter-backend:gmail-gb') {
        $legacy = Test-MigrationCompatibility (Get-ImageMigrations 'ai-job-hunter-backend:gmail-gb') '0021_gmail_history_audit'
        Check 'Imagen sin la migración 0021 (G-B) contra base en 0021' (-not $legacy.Compatible) $legacy.Reason
    }
    Sql "UPDATE alembic_version SET version_num = '0099_futura'" | Out-Null
    $r = Deploy 'deploy-test' $c1
    Check 'Base por delante de la imagen (despliegue)' ($r.Code -ne 0 -and $r.Output -match 'no conoce') 'rechazado'
    $r = StartLocal
    Check 'Base por delante de la imagen (Start-Local)' ($r.Code -ne 0 -and $r.Output -match 'no conoce') 'rechazado'
    Sql "UPDATE alembic_version SET version_num = '0021_gmail_history_audit'" | Out-Null
    Check 'Servicios intactos tras los rechazos' (((Invoke-Native docker inspect -f '{{.Id}}' $names.Api) -join '') -eq $apiNow) ''

    # ---------------------------------------------------------------- migración fallida
    Write-Host 'Migración fallida:'
    GitC checkout -q -b deploy-fail | Out-Null
    $bad = "from alembic import op`nrevision = `"0022_prueba_falla`"`ndown_revision = `"0021_gmail_history_audit`"`nbranch_labels = None`ndepends_on = None`n`ndef upgrade():`n    op.execute(`"CREATE TABLE prueba_falla (id int)`")`n    op.execute(`"SELECT 1/0`")`n`ndef downgrade():`n    pass`n"
    [IO.File]::WriteAllText((Join-Path $clone 'backend\migrations\versions\0022_prueba_falla.py'), $bad, (New-Object Text.UTF8Encoding $false))
    $c2 = CommitAll 'prueba: migración que falla'
    $r = Test-PlanWithoutSideEffects 'migración pendiente' { Plan 'deploy-fail' $c2 }
    Check 'PlanOnly informa la migración pendiente sin aplicarla' ($r.Code -eq 0 -and $r.Output -match '0022_prueba_falla' -and (Get-DbRevision $clone $names.Db) -eq '0021_gmail_history_audit' -and (Sql "SELECT to_regclass('prueba_falla') IS NULL") -eq 't') ''
    $r = Deploy 'deploy-fail' $c2
    Check 'Migración fallida detiene el despliegue' ($r.Code -ne 0 -and (LastRecord).step -eq 'migracion') (LastRecord).error
    Check 'La base queda en la revisión anterior (transacción revertida)' ((Get-DbRevision $clone $names.Db) -eq '0021_gmail_history_audit' -and (Sql "SELECT to_regclass('prueba_falla') IS NULL") -eq 't') ''
    Check 'La API sigue en C1 tras la migración fallida' ((Get-ApiHealth $names.Api).revision -eq $c1) ''

    # ---------------------------------------------------------------- servicio que no arranca
    Write-Host 'Servicio que no arranca (vuelta a las imágenes anteriores):'
    GitC checkout -q deploy-test | Out-Null
    GitC checkout -q -b deploy-broken | Out-Null
    Add-Content (Join-Path $clone 'backend\app\main.py') "`nraise RuntimeError('fallo simulado de arranque')"
    $c3 = CommitAll 'prueba: API que no arranca'
    $r = Deploy 'deploy-broken' $c3
    $record = LastRecord
    Check 'API que no queda sana detiene el despliegue' ($r.Code -ne 0 -and $record.step -eq 'arranque') $record.error
    Check 'Sin migraciones aplicadas: vuelve solo a las imágenes anteriores' ($record.rollback -eq 'previous_images') "$($record.rollback)"
    Check 'La API vuelve a responder con C1' ((Get-ApiHealth $names.Api).revision -eq $c1) ''
    Check 'El estado registrado sigue siendo C1' ((Get-DeployState $clone).commit -eq $c1) ''
    $kept = @("$($names.BackendRepo):$c1s", "$($names.BackendRepo):$($c2.Substring(0, 12))", "$($names.BackendRepo):$($c3.Substring(0, 12))", "$($names.BackendRepo):previous") | Where-Object { Get-ImageId $_ }
    Check 'Las imágenes anteriores se conservan' ($kept.Count -eq 4) ($kept -join ', ')
    GitC checkout -q deploy-test | Out-Null

    # ---------------------------------------------------------------- bases en 0019 y 0020
    foreach ($start in @('0019_email_sync_items', '0020_email_sync_next_attempt')) {
        Write-Host "Base existente en ${start}:"
        Reset-Environment
        Compose $null @('up', '-d', '--no-build', '--no-deps', 'db') | Out-Null
        Wait-ContainerHealthy $names.Db 180
        Compose @{ Backend = "$($names.BackendRepo):$c1s" } @('run', '--rm', '--no-deps', '-T', '--entrypoint', 'alembic', 'migrate', 'upgrade', $start) | Out-Null
        Check "Base preparada en $start" ((Get-DbRevision $clone $names.Db) -eq $start) ''
        $r = StartLocal @('-Revision', $c1s)
        Check "Start-Local no migra (pendientes desde $start)" ($r.Code -ne 0 -and $r.Output -match 'migraciones pendientes') 'rechazado'
        $r = Deploy 'deploy-test' $c1
        $applied = @((LastRecord).migrations_applied)
        Check "Despliegue desde $start" ($r.Code -eq 0 -and (Get-DbRevision $clone $names.Db) -eq '0021_gmail_history_audit') ("aplicadas: " + ($applied -join ', '))
    }
}
catch {
    Check 'Ejecución del arnés' $false $_.Exception.Message
}
finally {
    Write-Host 'Eliminando contenedores, redes y volúmenes del proyecto de prueba...'
    try { Reset-Environment } catch { Write-Warning 'No se pudo limpiar el proyecto de prueba.' }
    Remove-AjhDockerConfig
    $failed = @($results | Where-Object Resultado -eq 'FALLA').Count
    Write-Host ''
    $results | Format-Table -AutoSize -Wrap | Out-String -Width 220 | Write-Host
    Write-Host ("Resultado: {0} de {1} pruebas OK. Clon temporal: {2}" -f ($results.Count - $failed), $results.Count, $work)
}
exit $(if ($failed) { 1 } else { 0 })
