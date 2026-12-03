# G-F.1: prueba integral de restauración en un entorno AISLADO. Nunca toca producción.
#
#   ./scripts/Test-Restore.ps1                         # autoprueba: base sintética en 0021 -> Backup-Local -> restauración
#   ./scripts/Test-Restore.ps1 -File backups\x.ajhbak  # restaura un respaldo existente (frase de paso de secrets/)
#
# Entornos: proyectos Compose propios (ajh-restoretest y, en la autoprueba, ajh-restoresrc) con base, volúmenes, redes y
# secretos aleatorios propios; sin puertos publicados, sin tareas programadas (SCHEDULER_ENABLED=false), sin ATS piloto
# para la API, la API solo en redes internas (sin salida a internet) y una clave Gmail aleatoria: el token de Gmail del
# respaldo no se puede descifrar, así que no hay acceso a Gmail. Al terminar se eliminan contenedores, redes, volúmenes,
# etiquetas de imagen y archivos temporales (también si algo falla); solo queda el informe.
#
# Qué comprueba:
#  1. SHA-256 del archivo (.sha256) y de cada parte; descifrado autenticado (HMAC).
#  2. pg_restore --exit-on-error en una sola transacción.
#  3. La revisión Alembic restaurada es la del manifiesto (si no, se detiene: nunca migra para «arreglarla»).
#  4. Estructura: tablas, columnas y tipos, restricciones (PK, FK, CHECK, UNIQUE), índices, triggers, funciones,
#     secuencias, propietarios, permisos y privilegios por defecto, frente a una base de referencia creada con las
#     migraciones hasta la MISMA revisión.
#  5. Datos: todos los conteos del manifiesto (formato 2), incluidos cola y pasadas de Gmail por estado, correos,
#     integraciones, checkpoint y auditoría.
#  6. Triggers de solo inserción: UPDATE y DELETE rechazados (como dueño) y sin cambios persistentes.
#  7. python -m app.db_compat con la imagen G-F, y la API aislada: /api/health, /api/gmail/status, /api/gmail/queue,
#     /api/gmail/runs y /api/audit (códigos, campos y totales), sin modificar la base.
#  8. ATS piloto: restauración en un volumen temporal, integridad, conteos y arranque del servicio.
param([string]$File, [string]$PassphraseFile, [string]$Image, [string]$Project = 'ajh-restoretest',
      [string]$SourceProject = 'ajh-restoresrc', [string]$ReportPath, [int]$HealthSeconds = 180)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'DeployLib.ps1')
. (Join-Path $PSScriptRoot 'BackupLib.ps1')
$repoRoot = Split-Path -Parent $PSScriptRoot
foreach ($p in @($Project, $SourceProject)) { if ($p -eq $script:DeployProductionProject) { throw 'Test-Restore no puede usar el proyecto de producción.' } }
Initialize-DockerCli
Wait-DockerEngine 120

$selfTest = -not $File
# G-F.3: toda la prueba (código, secretos de prueba, respaldo, partes descifradas) vive en una carpeta privada creada ya
# protegida y validada; si no se puede garantizar, la prueba no empieza. El informe va a logs/ (no contiene datos).
Invoke-AjhResidueSweep
$work = New-AjhPrivateDirectory -Purpose 'restoretest'
$composeDir = Join-Path $work 'compose'
$secretsDir = Join-Path $work 'secrets'
$staging = Join-Path $work 'staging'
$override = Join-Path $work 'override.yml'
if (-not $ReportPath) { $ReportPath = Join-Path $repoRoot ("logs\test-restore-" + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.json') }
$identity = Get-DbIdentity $repoRoot
$target = Get-DeployNames $Project
$source = Get-DeployNames $SourceProject
$results = New-Object System.Collections.Generic.List[object]
$report = [ordered]@{ fecha = (Get-Date).ToString('o'); modo = $(if ($selfTest) { 'autoprueba (datos sintéticos)' } else { 'respaldo existente' }) }
$createdTags = @()
$failed = 0

function Check([string]$Section, [string]$Name, [bool]$Ok, [string]$Detail = '') {
    $results.Add([pscustomobject]@{ Seccion = $Section; Prueba = $Name; Resultado = $(if ($Ok) { 'OK' } else { 'FALLA' }); Detalle = $Detail })
    Write-Host ("  [{0}] {1}: {2}{3}" -f $(if ($Ok) { 'OK' } else { 'FALLA' }), $Section, $Name, $(if ($Detail) { " — $Detail" } else { '' }))
}
function Info([string]$Section, [string]$Name, [string]$Detail) {
    $results.Add([pscustomobject]@{ Seccion = $Section; Prueba = $Name; Resultado = 'INFO'; Detalle = $Detail })
    Write-Host "  [INFO] ${Section}: $Name — $Detail"
}
function RandomHex([int]$Bytes) { $b = New-Object byte[] $Bytes; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b); -join ($b | ForEach-Object { $_.ToString('x2') }) }
function Compose([string]$ForProject, [string[]]$Arguments) { Invoke-ComposeFor $composeDir $ForProject @($override) @{ Backend = $script:imageTag } $Arguments }
function SqlLines([string]$Container, [string]$Db, [string]$Query) {
    # Por stdin (sin problemas de comillas en PowerShell 5.1). Lanza si psql falla.
    $previous = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try { $out = @($Query | & docker exec -i $Container psql -X -q -At -v ON_ERROR_STOP=1 -U $identity.User -d $Db -f - 2>&1 | ForEach-Object { "$_" }) }
    finally { $ErrorActionPreference = $previous }
    if ($LASTEXITCODE -ne 0) { throw "psql falló en ${Container}/${Db}: $(($out | Select-Object -Last 3) -join ' ')" }
    return $out
}
function RunScriptWatched([string]$Name, [string[]]$Arguments) {
    # Ejecuta el script en otro proceso y vigila la carpeta temporal: en cuanto aparece una carpeta ajh-* nueva, registra
    # si su ACL ya es la privada esperada (evidencia de que no hay ventana con permisos heredados) y al final si quedó.
    $base = Get-AjhTempBase
    $before = @{}; Get-ChildItem -LiteralPath $base -Directory -Filter 'ajh-*' -Force | ForEach-Object { $before[$_.Name] = $true }
    $stdout = Join-Path $work 'proceso-salida.txt'; $stderr = Join-Path $work 'proceso-errores.txt'
    $argLine = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$(Join-Path $PSScriptRoot $Name)`"") + @($Arguments | ForEach-Object { "`"$_`"" })
    $watcher = New-Object IO.FileSystemWatcher $base
    $watcher.IncludeSubdirectories = $false; $watcher.NotifyFilter = [IO.NotifyFilters]::DirectoryName
    $seen = @{}
    $inspect = {
        param($path)
        $leaf = Split-Path $path -Leaf
        if ($leaf -notlike 'ajh-*' -or $before.ContainsKey($leaf) -or $seen.ContainsKey($leaf)) { return }
        try { $seen[$leaf] = (@(Get-AjhAclProblems $path) -join '; ') } catch { if (Test-Path -LiteralPath $path) { $seen[$leaf] = "no legible: $($_.Exception.Message)" } }
    }
    $proc = Start-Process powershell -ArgumentList $argLine -NoNewWindow -PassThru -RedirectStandardOutput $stdout -RedirectStandardError $stderr
    $null = $proc.Handle
    while (-not $proc.HasExited) {
        $change = $watcher.WaitForChanged([IO.WatcherChangeTypes]::Created, 100)
        if (-not $change.TimedOut) { & $inspect (Join-Path $base $change.Name) }
        Get-ChildItem -LiteralPath $base -Directory -Filter 'ajh-*' -Force -ErrorAction SilentlyContinue | ForEach-Object { & $inspect $_.FullName }
    }
    $proc.WaitForExit(); $watcher.Dispose()
    $output = (@(Get-Content -LiteralPath $stdout, $stderr -Encoding UTF8 -ErrorAction SilentlyContinue) -join "`n")
    Remove-Item -LiteralPath $stdout, $stderr -Force -ErrorAction SilentlyContinue
    return @{ Code = $proc.ExitCode; Output = $output; Seen = $seen; Left = @($seen.Keys | Where-Object { Test-Path -LiteralPath (Join-Path $base $_) }) }
}
function SqlTry([string]$Container, [string]$Db, [string]$Query) {
    # Igual que SqlLines pero devuelve la salida y el código (para comprobar errores esperados).
    $previous = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try { $out = @($Query | & docker exec -i $Container psql -X -q -At -U $identity.User -d $Db -f - 2>&1 | ForEach-Object { "$_" }) }
    finally { $ErrorActionPreference = $previous }
    return @{ Code = $LASTEXITCODE; Output = ($out -join "`n") }
}
function RunScript([string]$Name, [string[]]$Arguments) {
    $previous = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try { $out = & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot $Name) @Arguments 2>&1 | ForEach-Object { "$_" } }
    finally { $ErrorActionPreference = $previous }
    return @{ Code = $LASTEXITCODE; Output = ($out -join "`n") }
}

# Huella del contenido de la base (filas y md5 por tabla), para demostrar que una consulta no cambió nada.
$fingerprintSql = "SELECT string_agg(t.table_name || '=' || (xpath('/row/h/text()', query_to_xml(format('SELECT count(*) || '':'' || md5(coalesce(string_agg(x::text, ''|'' ORDER BY x::text), '''')) AS h FROM %I x', t.table_name), false, true, '')))[1]::text, ' ' ORDER BY t.table_name) FROM information_schema.tables t WHERE t.table_schema = 'public' AND t.table_type = 'BASE TABLE';"

$structureSql = @'
SELECT * FROM (
  SELECT 'tabla|' || table_name || '|' || table_type FROM information_schema.tables WHERE table_schema = 'public'
  UNION ALL SELECT 'columna|' || table_name || '.' || column_name || '|' || data_type || '|' || udt_name || '|' || is_nullable || '|'
         || coalesce(column_default, '') || '|' || coalesce(character_maximum_length::text, '') || '|' || coalesce(numeric_precision::text, '')
    FROM information_schema.columns WHERE table_schema = 'public'
  UNION ALL SELECT 'restriccion|' || rel.relname || '|' || con.conname || '|' || con.contype::text || '|' || pg_get_constraintdef(con.oid)
    FROM pg_constraint con JOIN pg_class rel ON rel.oid = con.conrelid JOIN pg_namespace n ON n.oid = rel.relnamespace WHERE n.nspname = 'public'
  UNION ALL SELECT 'indice|' || indexname || '|' || indexdef FROM pg_indexes WHERE schemaname = 'public'
  UNION ALL SELECT 'trigger|' || c.relname || '|' || t.tgname || '|' || t.tgenabled::text || '|' || pg_get_triggerdef(t.oid)
    FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'public' AND NOT t.tgisinternal
  UNION ALL SELECT 'funcion|' || p.proname || '|' || md5(p.prosrc) FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace WHERE n.nspname = 'public'
  UNION ALL SELECT 'secuencia|' || sequence_name || '|' || data_type || '|' || start_value || '|' || increment || '|' || maximum_value || '|' || cycle_option
    FROM information_schema.sequences WHERE sequence_schema = 'public'
  UNION ALL SELECT 'propietario|' || c.relname || '|' || c.relkind::text || '|' || pg_get_userbyid(c.relowner)
    FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'public' AND c.relkind IN ('r', 'S', 'v', 'm', 'p')
  UNION ALL SELECT 'permiso|' || c.relname || '|' || c.relkind::text || '|' || coalesce(c.relacl::text, '(predeterminado)')
    FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'public' AND c.relkind IN ('r', 'S', 'v', 'm', 'p')
  UNION ALL SELECT 'esquema|public|' || pg_get_userbyid(nspowner) || '|' || coalesce(nspacl::text, '(predeterminado)') FROM pg_namespace WHERE nspname = 'public'
  UNION ALL SELECT 'extension|' || extname || '|' || extversion FROM pg_extension
  UNION ALL SELECT 'privilegios_por_defecto|' || pg_get_userbyid(defaclrole) || '|' || defaclobjtype::text || '|' || coalesce(defaclacl::text, '')
    FROM pg_default_acl
) s ORDER BY 1;
'@

# Comprobación de la API desde dentro del contenedor (el token nunca sale de él). Solo devuelve un resumen:
# códigos, campos faltantes y totales; nunca el contenido de los correos ni direcciones.
$apiCheck = @'
import json, urllib.request, urllib.error
token = open('/run/secrets/api_token').read().strip()
def get(path):
    request = urllib.request.Request('http://127.0.0.1:8000' + path, headers={'Authorization': 'Bearer ' + token})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, None
def missing(obj, keys):
    return sorted(k for k in keys if not isinstance(obj, dict) or k not in obj)
PAGE = ['items', 'total', 'limit', 'offset']
QUEUE_ITEM = ['id', 'gmail_id', 'state', 'attempts', 'last_error', 'discovered_at', 'last_attempt_at', 'next_attempt_at', 'dismissed_at', 'note']
RUN_ITEM = ['id', 'status', 'started_at', 'finished_at', 'listed', 'queued', 'processed', 'ignored', 'linked', 'pending',
            'errors', 'backlog', 'failed', 'checkpoint_before', 'checkpoint_after', 'reason']
AUDIT_ITEM = ['id', 'occurred_at', 'actor', 'method', 'path', 'status_code', 'duration_ms', 'target']
out = {}
code, body = get('/api/health')
out['health'] = {'code': code, 'missing': missing(body, ['status', 'database', 'local_time', 'revision']),
                 'status': (body or {}).get('status'), 'database': (body or {}).get('database'), 'revision': (body or {}).get('revision')}
code, body = get('/api/gmail/status')
out['status'] = {'code': code, 'missing': missing(body, ['configured', 'status', 'queue', 'last_run', 'conflicts', 'counts', 'alerts',
                                                         'messages_seen', 'poll_minutes', 'send_status']),
                 'queue': (body or {}).get('queue'), 'counts': (body or {}).get('counts'), 'has_last_run': bool((body or {}).get('last_run'))}
for state in ('pending', 'failed', 'dismissed'):
    code, body = get('/api/gmail/queue?state=%s&limit=200' % state)
    items = (body or {}).get('items') or []
    out['queue_' + state] = {'code': code, 'missing': missing(body, PAGE), 'total': (body or {}).get('total'),
                             'item_missing': missing(items[0], QUEUE_ITEM) if items else [],
                             'wrong_state': sum(1 for i in items if i.get('state') != state)}
code, body = get('/api/gmail/runs?limit=200')
items = (body or {}).get('items') or []
out['runs'] = {'code': code, 'missing': missing(body, PAGE), 'total': (body or {}).get('total'),
               'item_missing': missing(items[0], RUN_ITEM) if items else []}
code, body = get('/api/audit?limit=500')
body = body if isinstance(body, list) else []
out['audit'] = {'code': code, 'count': len(body), 'first_id': body[0]['id'] if body else None,
                'item_missing': missing(body[0], AUDIT_ITEM) if body else [],
                'descending': all(body[i]['id'] > body[i + 1]['id'] for i in range(len(body) - 1))}
print(json.dumps(out))
'@

$seedSql = @'
BEGIN;
INSERT INTO applications (company, role, job_url, status, submitted_at)
  SELECT 'Empresa Sintética ' || g, 'Cargo de prueba ' || g, 'https://example.invalid/prueba-restauracion/' || g,
         (ARRAY['submitted', 'interview', 'rejected'])[1 + g % 3], now() - g * interval '1 day' FROM generate_series(1, 6) g;
INSERT INTO email_integrations (provider, status, messages_seen, watermark, refresh_token_encrypted, connected_at)
  VALUES ('gmail', 'connected', 42, now() - interval '3 hours', 'sintetico-no-descifrable', now() - interval '10 days'),
         ('gmail_send', 'disconnected', 0, NULL, NULL, NULL);
INSERT INTO email_messages (gmail_id, thread_id, received_at, category, state, application_id, match_score, match_reasons, needs_action)
  SELECT 'sint' || g, 'hilo' || (g % 4), now() - g * interval '1 hour', 'unrelated', (ARRAY['linked', 'pending', 'ignored', 'dismissed'])[1 + g % 4],
         CASE WHEN g % 4 = 0 THEN (SELECT min(id) FROM applications) END, 0, '[]', false FROM generate_series(1, 12) g;
INSERT INTO email_sync_items (integration_id, gmail_id, state, attempts, last_error, dismissed_at)
  SELECT (SELECT id FROM email_integrations WHERE provider = 'gmail'), 'cola' || g, s.state,
         CASE s.state WHEN 'failed' THEN 5 ELSE 0 END, CASE s.state WHEN 'failed' THEN 'GmailError: HTTP 500' END,
         CASE s.state WHEN 'dismissed' THEN now() END
  FROM generate_series(1, 11) g
  CROSS JOIN LATERAL (SELECT CASE WHEN g <= 3 THEN 'pending' WHEN g <= 8 THEN 'done' WHEN g <= 10 THEN 'failed' ELSE 'dismissed' END AS state) s;
INSERT INTO email_sync_runs (integration_id, started_at, finished_at, status, listed, queued, processed, ignored, linked, pending, errors, backlog, failed)
  SELECT (SELECT id FROM email_integrations WHERE provider = 'gmail'), now() - g * interval '5 minutes', now() - g * interval '5 minutes' + interval '1 second',
         s, 10, 1, 1, 1, 0, 0, 0, 3, 2
  FROM unnest(ARRAY['ok', 'ok', 'ok', 'partial', 'error', 'interrupted', 'reauthorize']) WITH ORDINALITY AS t(s, g);
INSERT INTO application_events (application_id, from_status, to_status, source)
  SELECT (SELECT min(id) FROM applications), 'submitted', 'interview', 'email' FROM generate_series(1, 3);
INSERT INTO audit_events (actor, method, path, status_code, duration_ms) SELECT 'prueba', 'POST', '/api/prueba/' || g, 200, g FROM generate_series(1, 150) g;
INSERT INTO audit_events (actor, method, path, status_code, duration_ms, action, email_message_id, from_value, to_value, reason)
  SELECT 'system', 'EVENT', '/gmail/sync', 200, 0, 'message_linked', (SELECT min(id) FROM email_messages), 'pending', 'linked', 'sintético'
  FROM generate_series(1, 5);
INSERT INTO autonomy_policies (actor, config) VALUES ('prueba', '{"mode": "manual"}');
COMMIT;
'@

$writerShell = @'
#!/bin/sh
while [ ! -f /tmp/ajh-stop-writer ]; do
  psql -X -q -U "$1" -d "$2" -c "INSERT INTO audit_events (actor, method, path, status_code, duration_ms) VALUES ('escritor', 'POST', '/api/concurrente', 200, 1)" >/dev/null 2>&1
  sleep 0.05
done
'@

try {
    # ---------------------------------------------------------------- entorno
    Write-Host "Preparando el entorno aislado en $work ..."
    foreach ($dir in @($composeDir, $secretsDir, $staging, (Join-Path $composeDir 'backend'), (Join-Path $composeDir 'frontend'), (Join-Path $work 'backups'))) {
        New-Item -ItemType Directory -Path $dir -Force | Out-Null
    }
    Copy-Item (Join-Path $repoRoot 'docker-compose.yml') $composeDir
    # .env de ejemplo (nunca el real), con la misma identidad de base que usan los scripts.
    $envLines = Get-Content (Join-Path $repoRoot '.env.example') | Where-Object { $_ -notmatch '^POSTGRES_(DB|USER)=' }
    $envLines += @("POSTGRES_DB=$($identity.Db)", "POSTGRES_USER=$($identity.User)")
    [IO.File]::WriteAllText((Join-Path $composeDir '.env'), ($envLines -join "`n") + "`n", (New-Object Text.UTF8Encoding $false))
    $secretValues = @{ postgres_password = RandomHex 24; postgres_app_password = RandomHex 24; api_token = RandomHex 32; gmail_token_key = RandomHex 32; smtp_password = ''; gmail_client = '' }
    $yaml = "services:`n  api:`n    ports: !reset []`n    networks: !override`n      app_net: {}`n      database_net: {}`n    environment:`n      SCHEDULER_ENABLED: `"false`"`n      PILOT_ATS_URL: `"`"`n  web:`n    ports: !reset []`nsecrets:`n"
    foreach ($key in $secretValues.Keys) {
        $path = Join-Path $secretsDir "$key.$(if ($key -eq 'gmail_client') { 'json' } else { 'txt' })"
        [IO.File]::WriteAllText($path, $secretValues[$key], (New-Object Text.UTF8Encoding $false))
        $yaml += "  ${key}:`n    file: $($path -replace '\\', '/')`n"
    }
    [IO.File]::WriteAllText($override, $yaml, (New-Object Text.UTF8Encoding $false))
    foreach ($p in @($Project, $SourceProject)) { Compose $p @('down', '-v', '--remove-orphans') | Out-Null }

    # ---------------------------------------------------------------- imagen G-F
    if ($Image) { $script:imageTag = $Image }
    else {
        $sha = ((Invoke-Native git -C $repoRoot rev-parse HEAD) -join '').Trim()
        $script:imageTag = "$($target.BackendRepo):$($sha.Substring(0, 12))"
        Write-Host "Construyendo la imagen del commit $($sha.Substring(0, 12)) (git archive, etiqueta de prueba $script:imageTag)..."
        $zip = Join-Path $work 'source.zip'
        Invoke-Native git -C $repoRoot archive --format=zip -o $zip $sha | Out-Null
        Expand-Archive -LiteralPath $zip -DestinationPath (Join-Path $work 'src')
        $out = Invoke-Native docker build -q --build-arg "AJH_REVISION=$sha" --build-arg 'AJH_REF=test-restore' -t $script:imageTag (Join-Path $work 'src\backend')
        if ($LASTEXITCODE -ne 0) { throw "No se pudo construir la imagen de prueba: $(($out | Select-Object -Last 3) -join ' ')" }
        $createdTags += $script:imageTag
        Remove-Item -LiteralPath (Join-Path $work 'src'), $zip -Recurse -Force
    }
    $imageRevision = Get-ImageLabel $script:imageTag 'org.opencontainers.image.revision'
    $report.imagen = @{ etiqueta = $script:imageTag; revision = $imageRevision }
    foreach ($pointer in @("$($source.BackendRepo):local", "$($target.BackendRepo):local")) { Invoke-DockerQuiet tag $script:imageTag $pointer; $createdTags += $pointer }

    # ---------------------------------------------------------------- autoprueba: origen sintético y respaldo real
    $passFile = $PassphraseFile
    if ($selfTest) {
        Write-Host 'Autoprueba: base sintética en la cabeza de migraciones (0021) con datos de G-C, cola y pasadas de Gmail...'
        Compose $SourceProject @('up', '-d', '--no-build', '--no-deps', 'db') | Out-Null
        Wait-ContainerHealthy $source.Db 180
        if ((Compose $SourceProject @('run', '--rm', '--no-deps', '-T', 'migrate')) -ne 0) { throw 'No se pudo migrar la base sintética.' }
        SqlLines $source.Db $identity.Db $seedSql | Out-Null
        Invoke-Docker run --rm --network none -v "$($SourceProject)_app_data:/data" alpine:3 sh -c 'mkdir -p /data/cvs && echo sintetico > /data/cvs/cv-sintetico.txt'
        $seed = Invoke-PilotTool $script:imageTag @("$($SourceProject)_pilot_data:/app/data") @('seed-synthetic', '/app/data', '25')
        if ($seed.Code -ne 0) { throw "No se pudo sembrar el ATS piloto sintético: $(($seed.Output | Select-Object -Last 3) -join ' ')" }
        $sourceRevision = (Get-DbRevision $repoRoot $source.Db)
        Check 'origen' 'Base sintética creada en la cabeza de migraciones' ($sourceRevision -eq '0021_gmail_history_audit') $sourceRevision

        # Escrituras concurrentes durante el respaldo (PostgreSQL y SQLite): los conteos del manifiesto deben seguir
        # coincidiendo exactamente con lo restaurado.
        $writerDir = Join-Path $staging 'writer'; New-Item -ItemType Directory -Path $writerDir -Force | Out-Null
        Write-LfFile (Join-Path $writerDir 'writer.sh') $writerShell
        Invoke-Docker cp (Join-Path $writerDir 'writer.sh') "$($source.Db):/tmp/ajh-writer.sh"
        Invoke-Docker exec -d $source.Db sh /tmp/ajh-writer.sh $identity.User $identity.Db
        $pilotWriter = "$SourceProject-pilot-writer"
        Invoke-Docker run -d --name $pilotWriter --network none --read-only --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp `
            -v "$($PSScriptRoot):/ajh-scripts:ro" -v "$($SourceProject)_pilot_data:/app/data" --entrypoint python $script:imageTag /ajh-scripts/pilot_data.py write-loop /app/data 120
        Start-Sleep -Seconds 2

        $passFile = Join-Path $secretsDir 'backup_passphrase.txt'
        [IO.File]::WriteAllText($passFile, (RandomHex 32), (New-Object Text.UTF8Encoding $false))
        Write-Host 'Respaldo con Backup-Local.ps1 -Verify (proyecto de origen aislado, frase de paso de prueba)...'
        $backup = RunScriptWatched 'Backup-Local.ps1' @('-Project', $SourceProject, '-Destination', (Join-Path $work 'backups'), '-PassphraseFile', $passFile, '-ToolImage', $script:imageTag, '-Verify')
        Invoke-DockerQuiet exec $source.Db touch /tmp/ajh-stop-writer
        Invoke-DockerQuiet rm -f $pilotWriter
        # G-F.3: las carpetas de trabajo del respaldo y de su verificación nacieron privadas y no quedaron.
        $observed = @($backup.Seen.Keys | Where-Object { $_ -match '^ajh-(backup|restore|docker)-' })
        $unsafe = @($observed | Where-Object { $backup.Seen[$_] })
        Check 'temporales' 'Las carpetas de trabajo del respaldo y la verificación nacieron privadas (ACL vista al aparecer)' (($observed | Where-Object { $_ -like 'ajh-backup-*' }) -and ($observed | Where-Object { $_ -like 'ajh-restore-*' }) -and $unsafe.Count -eq 0) "$($observed.Count) carpetas observadas: $((@($observed | ForEach-Object { ($_ -split '-')[1] }) | Group-Object | ForEach-Object { "$($_.Name)=$($_.Count)" }) -join ', ')$(if ($unsafe.Count) { "; con problemas: $(($unsafe | ForEach-Object { "$_ ($($backup.Seen[$_]))" }) -join '; ')" })"
        Check 'temporales' 'Ninguna carpeta de trabajo del respaldo quedó en la carpeta temporal' ($backup.Left.Count -eq 0) $(if ($backup.Left.Count) { $backup.Left -join ', ' } else { 'todas eliminadas' })
        Check 'respaldo' 'Backup-Local.ps1 -Verify (incluye Restore-Local -VerifyOnly con conteos y ATS piloto)' ($backup.Code -eq 0) (($backup.Output -split "`n" | Where-Object { $_ -match 'Restauración de prueba|Respaldo cifrado listo|fallid|WARNING' } | Select-Object -Last 2) -join ' | ')
        if ($backup.Code -ne 0) { Write-Host $backup.Output; throw 'El respaldo de la autoprueba falló.' }
        $File = (Get-ChildItem -LiteralPath (Join-Path $work 'backups') -Filter 'ai-job-hunter-*.ajhbak' | Sort-Object Name -Descending | Select-Object -First 1).FullName
        $sourceAfter = Get-DbCounts $source.Db $identity.User $identity.Db
        $pilotAfter = (Invoke-PilotTool $script:imageTag @("$($SourceProject)_pilot_data:/data") @('inspect', '/data')).Json | ConvertFrom-Json
    }
    elseif (-not $passFile) { $passFile = Join-Path $repoRoot 'secrets\backup_passphrase.txt' }

    # ---------------------------------------------------------------- 1. archivo, hash y manifiesto
    $File = (Resolve-Path -LiteralPath $File).Path
    $report.respaldo = [ordered]@{ archivo = (Split-Path $File -Leaf) }
    Write-Host "Restaurando $(Split-Path $File -Leaf) en el proyecto aislado $Project ..."
    $archiveSha = Get-FileSha256 $File
    if (Test-Path -LiteralPath "$File.sha256") {
        $recorded = ((Get-Content -Raw -LiteralPath "$File.sha256").Trim() -split '\s+')[0].ToLowerInvariant()
        Check 'archivo' 'SHA-256 del archivo coincide con el registrado' ($recorded -eq $archiveSha) $archiveSha
    }
    else { Info 'archivo' 'SHA-256 del archivo' "$archiveSha (sin archivo .sha256: respaldo anterior a G-F.1)" }
    $report.respaldo.sha256 = $archiveSha
    $passphrase = ([IO.File]::ReadAllText((Resolve-Path -LiteralPath $passFile).Path)).Trim()
    $archive = Join-Path $staging 'backup.tar'
    Unprotect-BackupFile $File $archive $passphrase
    Remove-Variable passphrase
    Check 'archivo' 'Descifrado autenticado (HMAC)' $true ''
    Expand-AjhBackupArchive $archive $staging      # G-F.3: solo los miembros esperados
    Remove-Item -LiteralPath $archive -Force
    $manifest = Get-Content -Raw -Encoding UTF8 (Join-Path $staging 'manifest.json') | ConvertFrom-Json
    $partsOk = $true
    foreach ($name in @($manifest.files.PSObject.Properties.Name)) { if ((Get-FileSha256 (Join-Path $staging $name)) -ne $manifest.files.$name) { $partsOk = $false } }
    Check 'archivo' 'SHA-256 de cada parte coincide con el manifiesto' $partsOk (@($manifest.files.PSObject.Properties.Name) -join ', ')
    $isV2 = $manifest.format -eq $script:BackupFormat
    $report.respaldo.identificador = $manifest.backup_id
    $report.respaldo.formato = $(if ($manifest.format) { $manifest.format } else { 'ai-job-hunter-backup/1' })
    $report.respaldo.revision_manifiesto = $manifest.alembic_version
    if (-not $isV2) { Info 'archivo' 'Formato' 'ai-job-hunter-backup/1: sin conteos ni ATS piloto en el manifiesto; la integridad de datos no se puede comparar' }
    if (-not $manifest.alembic_version) { throw 'El manifiesto no indica la revisión Alembic.' }

    # ---------------------------------------------------------------- 2. base de referencia y restauración
    Compose $Project @('up', '-d', '--no-build', '--no-deps', 'db') | Out-Null
    Wait-ContainerHealthy $target.Db 180
    SqlLines $target.Db 'postgres' 'CREATE DATABASE reference;' | Out-Null
    Write-Host "Base de referencia: migraciones hasta $($manifest.alembic_version) y rol de la API..."
    $refCode = Compose $Project @('run', '--rm', '--no-deps', '-T', '-e', 'POSTGRES_DB=reference', '--entrypoint', 'sh', 'migrate', '-c',
                                  "alembic upgrade $($manifest.alembic_version) && python -m app.db_roles")
    if ($refCode -ne 0) { throw "No se pudo crear la base de referencia en $($manifest.alembic_version) con la imagen $script:imageTag." }
    # Referencia que pasa por el mismo ciclo pg_dump/pg_restore que el respaldo: PostgreSQL vuelve a escribir algunas
    # expresiones al volcarlas (equivalentes, con otra forma). Si el respaldo es fiel, la base restaurada debe ser
    # idéntica a esta referencia; las diferencias con la referencia directa se informan y se exige que sean solo esas.
    SqlLines $target.Db 'postgres' 'CREATE DATABASE reference_cycle;' | Out-Null
    Invoke-Docker exec $target.Db pg_dump -U $identity.User -d reference -Fc -f /tmp/reference.dump
    Invoke-Docker exec $target.Db pg_restore -U $identity.User -d reference_cycle --exit-on-error --single-transaction /tmp/reference.dump
    Invoke-DockerQuiet exec $target.Db rm -f /tmp/reference.dump
    Invoke-Docker cp (Join-Path $staging 'database.dump') "$($target.Db):/tmp/db.dump"
    $previous = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try { $pgOut = @(& docker exec $target.Db pg_restore -U $identity.User -d $identity.Db --exit-on-error --single-transaction /tmp/db.dump 2>&1 | ForEach-Object { "$_" }) }
    finally { $ErrorActionPreference = $previous }
    $pgCode = $LASTEXITCODE
    Invoke-DockerQuiet exec $target.Db rm -f /tmp/db.dump
    Check 'restauracion' 'pg_restore --exit-on-error --single-transaction' ($pgCode -eq 0) (($pgOut | Select-Object -Last 2) -join ' ')
    if ($pgCode -ne 0) { throw 'pg_restore falló: no tiene sentido seguir.' }

    # ---------------------------------------------------------------- 3. revisión Alembic (sin migrar nunca)
    $restoredRevision = (Get-DbRevision $repoRoot $target.Db)
    $report.respaldo.revision_restaurada = $restoredRevision
    Check 'revision' 'La revisión restaurada es la del manifiesto (sin migraciones)' ($restoredRevision -eq $manifest.alembic_version) "manifiesto $($manifest.alembic_version), restaurada $restoredRevision"
    if ($restoredRevision -ne $manifest.alembic_version) { throw 'La revisión restaurada no coincide con el manifiesto: se detiene sin migrar.' }

    # ---------------------------------------------------------------- 4. estructura frente a la referencia
    $restoredStructure = SqlLines $target.Db $identity.Db $structureSql
    $referenceStructure = SqlLines $target.Db 'reference' $structureSql
    $cycleStructure = SqlLines $target.Db 'reference_cycle' $structureSql
    $diff = { param($a, $b) @{ OnlyB = @(Compare-Object $a $b | Where-Object SideIndicator -eq '=>' | ForEach-Object InputObject | Sort-Object)
                               OnlyA = @(Compare-Object $a $b | Where-Object SideIndicator -eq '<=' | ForEach-Object InputObject | Sort-Object) } }
    $kinds = @($referenceStructure | ForEach-Object { ($_ -split '\|')[0] } | Group-Object | ForEach-Object { "$($_.Name)=$($_.Count)" }) -join ', '
    $vsCycle = & $diff $cycleStructure $restoredStructure
    $structureOk = ($vsCycle.OnlyA.Count -eq 0 -and $vsCycle.OnlyB.Count -eq 0)
    Check 'estructura' 'Idéntica a la referencia de la misma revisión tras el mismo ciclo pg_dump/pg_restore' $structureOk $(if ($structureOk) { $kinds } else { "solo restaurada: $(($vsCycle.OnlyB | Select-Object -First 4) -join ' ; ') | solo referencia: $(($vsCycle.OnlyA | Select-Object -First 4) -join ' ; ')" })
    # Diferencias con la referencia directa (sin ciclo): deben ser exactamente las que el ciclo introduce en la referencia.
    $vsDirect = & $diff $referenceStructure $restoredStructure
    $cycleEffect = & $diff $referenceStructure $cycleStructure
    $onlyCycleEffect = ((@($vsDirect.OnlyB) -join "`n") -eq (@($cycleEffect.OnlyB) -join "`n")) -and ((@($vsDirect.OnlyA) -join "`n") -eq (@($cycleEffect.OnlyA) -join "`n"))
    $rewritten = @($vsDirect.OnlyA | ForEach-Object { ($_ -split '\|')[0..2] -join '|' })
    Check 'estructura' 'Frente a la referencia directa solo difiere la forma de expresiones que reescribe pg_dump' $onlyCycleEffect "$($vsDirect.OnlyA.Count) elementos equivalentes con otra forma: $($rewritten -join ', ')"
    $report.estructura = [ordered]@{ ok = ($structureOk -and $onlyCycleEffect); elementos = $kinds
                                     frente_a_referencia_con_ciclo = @{ solo_restaurada = $vsCycle.OnlyB; solo_referencia = $vsCycle.OnlyA }
                                     frente_a_referencia_directa = @{ solo_restaurada = $vsDirect.OnlyB; solo_referencia = $vsDirect.OnlyA } }
    $dbAcl = SqlLines $target.Db 'postgres' "SELECT datname || '|' || coalesce(datacl::text, '(predeterminado)') FROM pg_database WHERE datname IN ('reference', '$($identity.Db)') ORDER BY 1;"
    SqlLines $target.Db 'postgres' 'DROP DATABASE reference_cycle;' | Out-Null
    Info 'estructura' 'Permisos a nivel de base de datos' "no viajan en pg_dump sin --create (los aplica migrate al restaurar de verdad): $($dbAcl -join ' ; ')"

    # ---------------------------------------------------------------- 5. datos frente al manifiesto
    $restoredCounts = Get-DbCounts $target.Db $identity.User $identity.Db
    if ($isV2) {
        $comparison = @(Compare-BackupCounts $manifest.database $restoredCounts)
        $mismatch = @($comparison | Where-Object { -not $_.Coincide })
        Check 'datos' 'Todos los conteos del manifiesto coinciden' ($mismatch.Count -eq 0) "$($comparison.Count) valores comparados$(if ($mismatch.Count) { '; distintos: ' + (($mismatch | Select-Object -First 5 | ForEach-Object { "$($_.Clave) $($_.Manifiesto)->$($_.Restaurado)" }) -join '; ') })"
        $flat = ConvertTo-FlatCounts $restoredCounts
        $required = [ordered]@{
            'postulaciones (applications)' = 'tabla:applications'; 'correos (email_messages)' = 'tabla:email_messages'
            'cola de Gmail (email_sync_items)' = 'tabla:email_sync_items'; 'pasadas de Gmail (email_sync_runs)' = 'tabla:email_sync_runs'
            'auditoría (audit_events)' = 'tabla:audit_events'; 'historial de postulaciones (application_events)' = 'tabla:application_events'
            'integraciones (email_integrations)' = 'tabla:email_integrations'; 'checkpoint de Gmail' = 'gmail_checkpoint'; 'último evento de auditoría' = 'audit_max_id'
        }
        foreach ($label in $required.Keys) {
            $row = $comparison | Where-Object Clave -eq $required[$label] | Select-Object -First 1
            if (-not $row) { Info 'datos' $label 'no aplica en esta revisión (la tabla no existe en el manifiesto ni en la base)'; continue }
            Check 'datos' $label $row.Coincide "manifiesto $($row.Manifiesto), restaurado $($row.Restaurado)"
        }
        foreach ($group in @('email_sync_items_by_state', 'email_sync_runs_by_status', 'email_messages_by_state', 'integrations')) {
            $rows = @($comparison | Where-Object { $_.Clave -like "${group}*" })
            if ($null -eq $manifest.database.$group -and $null -eq $restoredCounts.$group) { Info 'datos' $group 'no aplica en esta revisión'; continue }
            Check 'datos' "$group (por estado)" (@($rows | Where-Object { -not $_.Coincide }).Count -eq 0) (($rows | ForEach-Object { "$($_.Clave -replace "^${group}:", '')=$($_.Restaurado)" }) -join ', ')
        }
        $report.datos = [ordered]@{ ok = ($mismatch.Count -eq 0); comparados = $comparison.Count; distintos = $mismatch }
        if ($selfTest) {
            $concurrent = [long]$sourceAfter.tables.audit_events - [long]$manifest.database.tables.audit_events
            Check 'datos' 'Hubo escrituras concurrentes en PostgreSQL durante el respaldo y no entraron a medias' ($concurrent -gt 0) "$concurrent eventos escritos durante o después del volcado; manifiesto = restaurado"
        }
    }
    else { Info 'datos' 'Conteos' 'formato 1: no hay conteos en el manifiesto para comparar' }

    # ---------------------------------------------------------------- 6. triggers de solo inserción
    $fingerprintBefore = (SqlLines $target.Db $identity.Db $fingerprintSql) -join ''
    $protected = SqlLines $target.Db $identity.Db "SELECT c.relname FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'public' AND NOT t.tgisinternal AND t.tgname LIKE '%_no_change' ORDER BY 1;"
    foreach ($table in $protected) {
        $rowId = ((SqlLines $target.Db $identity.Db "SELECT coalesce(min(id)::text, '') FROM $table;") -join '').Trim()
        if (-not $rowId) { Info 'triggers' $table 'sin filas: el trigger existe (comparado en estructura) pero no se puede ejercitar sin escribir'; continue }
        $hash = "SELECT md5(t::text) FROM $table t WHERE id = $rowId;"
        $before = (SqlLines $target.Db $identity.Db $hash) -join ''
        $update = SqlTry $target.Db $identity.Db "BEGIN;`nUPDATE $table SET id = id WHERE id = $rowId;`nROLLBACK;"
        $delete = SqlTry $target.Db $identity.Db "BEGIN;`nDELETE FROM $table WHERE id = $rowId;`nROLLBACK;"
        $asApp = SqlTry $target.Db $identity.Db "BEGIN;`nSET LOCAL ROLE jobhunter_app;`nUPDATE $table SET id = id WHERE id = $rowId;`nROLLBACK;"
        $after = (SqlLines $target.Db $identity.Db $hash) -join ''
        $rejected = { param($r) $r.Output -match 'append-only|solo inserción' }
        Check 'triggers' "$table rechaza UPDATE y DELETE (como dueño)" ((& $rejected $update) -and (& $rejected $delete)) ''
        Check 'triggers' "$table tampoco es modificable por el rol de la API" ($asApp.Output -match 'permission denied|permiso denegado|append-only|solo inserción') ''
        Check 'triggers' "${table}: la fila original queda intacta" ($before -eq $after -and $before) ''
    }
    $fingerprintAfter = (SqlLines $target.Db $identity.Db $fingerprintSql) -join ''
    Check 'triggers' 'La prueba de triggers no dejó cambios persistentes' ($fingerprintBefore -eq $fingerprintAfter) ''

    # ---------------------------------------------------------------- 7. compatibilidad y API aislada
    $env:AJH_BACKEND_IMAGE = $script:imageTag
    try { $compat = Invoke-Native docker compose --project-directory $composeDir -p $Project -f (Join-Path $composeDir 'docker-compose.yml') -f $override run --rm --no-deps -T --entrypoint python migrate -m app.db_compat }
    finally { Remove-Item Env:AJH_BACKEND_IMAGE -ErrorAction SilentlyContinue }
    $compatCode = $LASTEXITCODE
    $compatJson = $compat | Where-Object { $_.TrimStart().StartsWith('{') } | Select-Object -Last 1
    $compatResult = if ($compatJson) { $compatJson | ConvertFrom-Json } else { $null }
    Check 'compatibilidad' "python -m app.db_compat con $script:imageTag" ($compatCode -eq 0 -and $compatResult.compatible -and @($compatResult.pending).Count -eq 0) $(if ($compatResult) { "compatible=$($compatResult.compatible), pendientes=$(@($compatResult.pending).Count)" } else { ($compat | Select-Object -Last 2) -join ' ' })
    $report.compatibilidad = $compatResult
    $fingerprintBefore = (SqlLines $target.Db $identity.Db $fingerprintSql) -join ''
    if ((Compose $Project @('up', '-d', '--no-build', '--no-deps', 'api')) -ne 0) { throw 'No se pudo arrancar la API aislada.' }
    Wait-ContainerHealthy $target.Api $HealthSeconds
    $networks = ((Invoke-Native docker inspect -f '{{range $k, $v := .NetworkSettings.Networks}}{{$k}} {{end}}' $target.Api) -join '').Trim()
    $ports = ((Invoke-Native docker inspect -f '{{json .HostConfig.PortBindings}}' $target.Api) -join '').Trim()
    Check 'api' 'API aislada: sin puertos publicados y solo redes internas (sin salida)' (($ports -in @('{}', 'null')) -and $networks -notmatch 'egress') "redes: $networks"
    $previous = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try { $apiOut = (($apiCheck | & docker exec -i $target.Api python - 2>&1 | ForEach-Object { "$_" }) -join '') } finally { $ErrorActionPreference = $previous }
    $api = $apiOut | ConvertFrom-Json
    $groupCount = { param($group, $key) $v = $restoredCounts.$group.$key; if ($null -eq $v) { 0 } else { [long]$v } }
    Check 'api' '/api/health' ($api.health.code -eq 200 -and $api.health.missing.Count -eq 0 -and $api.health.status -eq 'ok' -and $api.health.database -eq 'ok' -and $api.health.revision -eq $imageRevision) "revision $($api.health.revision)"
    $queueOk = $true
    foreach ($state in @('pending', 'done', 'failed', 'dismissed')) { if ([long]$api.status.queue.$state -ne (& $groupCount 'email_sync_items_by_state' $state)) { $queueOk = $false } }
    $countsOk = $true
    foreach ($p in @($restoredCounts.email_messages_by_state.PSObject.Properties)) { if ([long]$api.status.counts.($p.Name) -ne [long]$p.Value) { $countsOk = $false } }
    Check 'api' '/api/gmail/status: campos, cola por estado y correos por estado coinciden con la base' ($api.status.code -eq 200 -and $api.status.missing.Count -eq 0 -and $queueOk -and $countsOk) ($api.status.queue | ConvertTo-Json -Compress)
    foreach ($state in @('pending', 'failed', 'dismissed')) {
        $q = $api."queue_$state"
        Check 'api' "/api/gmail/queue?state=$state" ($q.code -eq 200 -and $q.missing.Count -eq 0 -and $q.item_missing.Count -eq 0 -and $q.wrong_state -eq 0 -and [long]$q.total -eq (& $groupCount 'email_sync_items_by_state' $state)) "total $($q.total)"
    }
    $runsTotal = 0; foreach ($p in @($restoredCounts.email_sync_runs_by_status.PSObject.Properties)) { $runsTotal += [long]$p.Value }
    Check 'api' '/api/gmail/runs' ($api.runs.code -eq 200 -and $api.runs.missing.Count -eq 0 -and $api.runs.item_missing.Count -eq 0 -and [long]$api.runs.total -eq $runsTotal) "total $($api.runs.total)"
    $auditCount = [long]$restoredCounts.tables.audit_events
    Check 'api' '/api/audit' ($api.audit.code -eq 200 -and $api.audit.item_missing.Count -eq 0 -and $api.audit.descending -and [long]$api.audit.count -eq [math]::Min(500, $auditCount) -and ($auditCount -eq 0 -or [long]$api.audit.first_id -eq [long]$restoredCounts.audit_max_id)) "$($api.audit.count) eventos, primero $($api.audit.first_id)"
    $fingerprintAfter = (SqlLines $target.Db $identity.Db $fingerprintSql) -join ''
    Check 'api' 'Las consultas no modificaron la base' ($fingerprintBefore -eq $fingerprintAfter) ''
    $syncRuns = [long]((SqlLines $target.Db $identity.Db 'SELECT count(*) FROM email_sync_runs;') -join '')
    Check 'api' 'No se ejecutó ninguna sincronización de Gmail' ($syncRuns -eq $runsTotal) ''
    $report.api = $api

    # ---------------------------------------------------------------- 8. ATS piloto
    if ($isV2 -and $manifest.pilot.included) {
        $volume = "$($Project)_pilot_data"
        Invoke-Docker volume create $volume
        $pilot = Restore-PilotData $volume $script:imageTag $staging $manifest.pilot
        Check 'piloto' 'Restauración en volumen aislado: integridad, conteos, huellas y adjuntos' ([bool]$pilot.ok) $(if ($pilot.ok) { "integridad $($pilot.restored.integrity); $($pilot.restored.tables | ConvertTo-Json -Compress); adjuntos $($pilot.restored.files_count)" } else { $pilot.problems -join '; ' })
        if ($selfTest -and $pilotAfter) {
            Check 'piloto' 'Hubo escrituras concurrentes en SQLite durante el respaldo y la copia es consistente' ([long]$pilotAfter.tables.applications -gt [long]$manifest.pilot.tables.applications) "origen después: $($pilotAfter.tables.applications), copia: $($manifest.pilot.tables.applications)"
        }
        if ((Compose $Project @('up', '-d', '--no-build', '--no-deps', 'pilot-ats')) -eq 0) {
            try { Wait-ContainerHealthy $target.Pilot 120; $pilotHealthy = $true } catch { $pilotHealthy = $false }
            Check 'piloto' 'El servicio del ATS piloto arranca con los datos restaurados' $pilotHealthy ''
        }
        else { Check 'piloto' 'El servicio del ATS piloto arranca con los datos restaurados' $false 'compose up falló' }
        $report.piloto = $pilot
    }
    elseif ($isV2) { Info 'piloto' 'ATS piloto' "no incluido en el respaldo: $($manifest.pilot.reason)" }
    else { Info 'piloto' 'ATS piloto' 'formato 1: los respaldos anteriores a G-F.1 no incluyen el ATS piloto' }
}
catch {
    Check 'ejecucion' 'Ejecución de la prueba' $false $_.Exception.Message
}
finally {
    Write-Host 'Limpiando el entorno aislado...'
    $cleanup = @()
    try {
        Invoke-DockerQuiet rm -f "$SourceProject-pilot-writer"
        foreach ($p in @($Project, $SourceProject)) {
            Compose $p @('down', '-v', '--remove-orphans') | Out-Null
            foreach ($v in @('postgres_data', 'app_data', 'pilot_data')) { Invoke-DockerQuiet volume rm -f "$($p)_$v" }
        }
        foreach ($tag in $createdTags) { Invoke-DockerQuiet rmi $tag }
        $left = @(Invoke-Native docker ps -aq --filter "name=$Project" --filter "name=$SourceProject") + @(Invoke-Native docker volume ls -q --filter "name=$Project") + @(Invoke-Native docker volume ls -q --filter "name=$SourceProject")
        $left = @($left | Where-Object { $_ })
        $cleanup += "contenedores y volúmenes restantes: $($left.Count)"
        Check 'limpieza' 'Contenedores, redes, volúmenes y etiquetas de prueba eliminados' ($left.Count -eq 0) ($cleanup -join '; ')
    }
    catch { Check 'limpieza' 'Limpieza del entorno' $false $_.Exception.Message }
    $workCleanup = Remove-AjhPrivateDirectory -Path $work
    Check 'limpieza' "Carpeta de trabajo privada eliminada$(if (-not $selfTest) { ' (contenía datos descifrados del respaldo)' })" $workCleanup.Removed $(if ($workCleanup.Removed) { 'sin residuos' } else { "QUEDÓ $work$(if ($workCleanup.Plaintext) { ' (PUEDE CONTENER DATOS SIN CIFRAR)' }): $($workCleanup.Error)" })
    Remove-AjhDockerConfig
    $failed = @($results | Where-Object Resultado -eq 'FALLA').Count
    $report.resultado = [ordered]@{ ok = ($failed -eq 0); pruebas = @($results | Where-Object Resultado -ne 'INFO').Count; fallas = $failed }
    $report.pruebas = $results
    New-Item -ItemType Directory -Path (Split-Path $ReportPath) -Force | Out-Null
    [IO.File]::WriteAllText($ReportPath, ($report | ConvertTo-Json -Depth 8), (New-Object Text.UTF8Encoding $false))
    Write-Host ''
    $results | Format-Table -AutoSize -Wrap | Out-String -Width 220 | Write-Host
    Write-Host ("Resultado: {0} de {1} pruebas OK ({2} informativas). Informe: {3}" -f (@($results | Where-Object Resultado -eq 'OK').Count), (@($results | Where-Object Resultado -ne 'INFO').Count), (@($results | Where-Object Resultado -eq 'INFO').Count), $ReportPath)
}
exit $(if ($failed) { 1 } else { 0 })
