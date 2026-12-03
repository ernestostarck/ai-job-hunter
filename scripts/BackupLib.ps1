# G-F.1: funciones comunes de respaldo verificable (Backup-Local.ps1, Restore-Local.ps1, Test-Restore.ps1).
# - Invoke-ConsistentDump: pg_dump y conteos del manifiesto desde la MISMA instantánea (pg_export_snapshot).
# - Get-DbCounts / Compare-BackupCounts: los mismos conteos sobre una base restaurada y su comparación.
# - Backup-PilotData / Restore-PilotData: copia en línea del SQLite del ATS piloto (scripts/pilot_data.py).
# Nada de esto imprime secretos ni contenido: solo conteos, estados, revisiones y huellas.
. (Join-Path $PSScriptRoot 'BackupCrypto.ps1')

$script:BackupFormat = 'ai-job-hunter-backup/2'
# G-F.3: únicos miembros que puede contener un respaldo (formatos 1 y 2). Nada más se extrae.
$script:BackupArchiveMembers = @('manifest.json', 'database.dump', 'app_data.tgz', 'pilot.db', 'pilot_files.tgz')

function Expand-AjhBackupArchive([string]$Archive, [string]$Destination) {
    # Extrae el tar descifrado solo si contiene exclusivamente miembros esperados (sin rutas, sin '..', sin duplicados)
    # y comprueba que lo extraído son archivos normales dentro de $Destination (sin enlaces ni junctions).
    $tar = Join-Path $env:SystemRoot 'System32\tar.exe'
    $previous = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try { $listed = @(& $tar -tf $Archive 2>$null | ForEach-Object { "$_".Trim() } | Where-Object { $_ }) } finally { $ErrorActionPreference = $previous }
    if ($LASTEXITCODE -ne 0 -or $listed.Count -eq 0) { throw 'El contenido del respaldo está dañado (no se pudo listar).' }
    if (@($listed | Sort-Object -Unique).Count -ne $listed.Count) { throw 'El respaldo contiene miembros duplicados.' }
    foreach ($name in $listed) {
        if ($script:BackupArchiveMembers -notcontains $name) { throw "El respaldo contiene un miembro inesperado: $name" }
    }
    if ($listed -notcontains 'manifest.json') { throw 'El respaldo no contiene manifest.json.' }
    $previous = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try { & $tar -xf $Archive -C $Destination @listed 2>$null } finally { $ErrorActionPreference = $previous }
    if ($LASTEXITCODE -ne 0) { throw 'El contenido del respaldo está dañado.' }
    foreach ($name in $listed) {
        $item = Get-Item -LiteralPath (Join-Path $Destination $name) -Force
        if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw "Miembro extraído no válido: $name" }
    }
}

# Conteos del manifiesto. Solo lectura. Una tabla que no existe en la revisión del respaldo queda como null (no aplica).
# Sin comillas dobles fuera de los formatos de fecha: se entrega por archivo o stdin, nunca como argumento.
$script:BackupCountsSql = @'
SELECT json_build_object(
  'alembic_version', CASE WHEN to_regclass('public.alembic_version') IS NULL THEN NULL
    ELSE (xpath('/row/v/text()', query_to_xml($q$SELECT version_num AS v FROM alembic_version$q$, false, true, '')))[1]::text END,
  'tables', (SELECT json_object_agg(t.table_name,
      (xpath('/row/c/text()', query_to_xml(format('SELECT count(*) AS c FROM public.%I', t.table_name), false, true, '')))[1]::text::bigint
      ORDER BY t.table_name)
    FROM information_schema.tables t WHERE t.table_schema = 'public' AND t.table_type = 'BASE TABLE'),
  'email_sync_items_by_state', CASE WHEN to_regclass('public.email_sync_items') IS NULL THEN NULL
    ELSE (xpath('/row/j/text()', query_to_xml($q$SELECT coalesce(json_object_agg(state, n ORDER BY state), '{}')::text AS j FROM (SELECT state, count(*) AS n FROM email_sync_items GROUP BY state) s$q$, false, true, '')))[1]::text::json END,
  'email_sync_runs_by_status', CASE WHEN to_regclass('public.email_sync_runs') IS NULL THEN NULL
    ELSE (xpath('/row/j/text()', query_to_xml($q$SELECT coalesce(json_object_agg(status, n ORDER BY status), '{}')::text AS j FROM (SELECT status, count(*) AS n FROM email_sync_runs GROUP BY status) s$q$, false, true, '')))[1]::text::json END,
  'email_messages_by_state', CASE WHEN to_regclass('public.email_messages') IS NULL THEN NULL
    ELSE (xpath('/row/j/text()', query_to_xml($q$SELECT coalesce(json_object_agg(state, n ORDER BY state), '{}')::text AS j FROM (SELECT state, count(*) AS n FROM email_messages GROUP BY state) s$q$, false, true, '')))[1]::text::json END,
  'integrations', CASE WHEN to_regclass('public.email_integrations') IS NULL THEN NULL
    ELSE (xpath('/row/j/text()', query_to_xml($q$SELECT coalesce(json_object_agg(provider, status ORDER BY provider), '{}')::text AS j FROM email_integrations$q$, false, true, '')))[1]::text::json END,
  'gmail_checkpoint', CASE WHEN to_regclass('public.email_integrations') IS NULL THEN NULL
    ELSE (xpath('/row/j/text()', query_to_xml($q$SELECT to_char(max(watermark) AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"') AS j FROM email_integrations WHERE provider = 'gmail'$q$, false, true, '')))[1]::text END,
  'audit_max_id', CASE WHEN to_regclass('public.audit_events') IS NULL THEN NULL
    ELSE (xpath('/row/j/text()', query_to_xml($q$SELECT coalesce(max(id), 0) AS j FROM audit_events$q$, false, true, '')))[1]::text::bigint END
)::text;
'@

# Volcado y conteos en una sola instantánea: una sesión psql abre una transacción REPEATABLE READ, exporta su
# instantánea y calcula los conteos; pg_dump usa esa misma instantánea (--snapshot) mientras la sesión sigue abierta.
# Las escrituras concurrentes posteriores no entran ni en el volcado ni en los conteos.
$script:ConsistentDumpShell = @'
#!/bin/sh
U="$1"; D="$2"; W=/tmp/ajh-backup
rm -f "$W/go" "$W/ready" "$W/snapshot" "$W/counts.json" "$W/database.dump"
mkfifo "$W/go"
{
  printf '%s\n' 'BEGIN ISOLATION LEVEL REPEATABLE READ, READ ONLY;' "\\o $W/snapshot" 'SELECT pg_export_snapshot();' \
    "\\o $W/counts.json" "\\i $W/counts.sql" '\o' "\\! touch $W/ready"
  cat "$W/go" > /dev/null
  printf '%s\n' 'COMMIT;'
} | psql -X -q -At -v ON_ERROR_STOP=1 -U "$U" -d "$D" &
PSQL=$!
n=0
while [ ! -f "$W/ready" ]; do
  if ! kill -0 "$PSQL" 2>/dev/null; then echo 'La sesión de la instantánea terminó antes de exportarla.' >&2; exit 4; fi
  n=$((n + 1)); if [ "$n" -gt 1200 ]; then kill "$PSQL"; echo 'Tiempo agotado esperando la instantánea.' >&2; exit 3; fi
  sleep 0.1
done
pg_dump -U "$U" -d "$D" -Fc -Z 6 --snapshot="$(cat "$W/snapshot")" -f "$W/database.dump"
rc=$?
echo fin > "$W/go"
wait "$PSQL"
prc=$?
if [ "$rc" -eq 0 ]; then rc=$prc; fi
exit $rc
'@

function Write-LfFile([string]$Path, [string]$Text) {
    [IO.File]::WriteAllText($Path, ($Text -replace "`r`n", "`n"), (New-Object Text.UTF8Encoding $false))
}

function Invoke-ConsistentDump([string]$Container, [hashtable]$Identity, [string]$Staging) {
    # Deja database.dump en $Staging y devuelve los conteos (objeto) de la misma instantánea.
    $local = Join-Path $Staging 'dump-tool'
    New-Item -ItemType Directory -Path $local -Force | Out-Null
    Write-LfFile (Join-Path $local 'dump.sh') $script:ConsistentDumpShell
    Write-LfFile (Join-Path $local 'counts.sql') $script:BackupCountsSql
    Invoke-Docker exec $Container rm -rf /tmp/ajh-backup
    Invoke-Docker cp "$local/." "${Container}:/tmp/ajh-backup"
    try {
        Invoke-Docker exec $Container sh /tmp/ajh-backup/dump.sh $Identity.User $Identity.Db
        Invoke-Docker cp "${Container}:/tmp/ajh-backup/database.dump" (Join-Path $Staging 'database.dump')
        Invoke-Docker cp "${Container}:/tmp/ajh-backup/counts.json" (Join-Path $Staging 'counts.json')
    }
    finally { Invoke-DockerQuiet exec $Container rm -rf /tmp/ajh-backup }
    Remove-Item -LiteralPath $local -Recurse -Force
    $text = (Get-Content -Raw -Encoding UTF8 -LiteralPath (Join-Path $Staging 'counts.json')).Trim()
    Remove-Item -LiteralPath (Join-Path $Staging 'counts.json') -Force
    if (-not $text) { throw 'Los conteos de la instantánea quedaron vacíos.' }
    return ($text | ConvertFrom-Json)
}

function Get-DbCounts([string]$Container, [string]$User, [string]$Db) {
    # Los mismos conteos del manifiesto sobre cualquier base (por stdin: sin problemas de comillas).
    $previous = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try { $text = ($script:BackupCountsSql | & docker exec -i $Container psql -X -q -At -v ON_ERROR_STOP=1 -U $User -d $Db -f - 2>&1 | ForEach-Object { "$_" }) -join '' }
    finally { $ErrorActionPreference = $previous }
    if ($LASTEXITCODE -ne 0) { throw "No se pudieron calcular los conteos en ${Container}: $text" }
    return ($text.Trim() | ConvertFrom-Json)
}

function ConvertTo-FlatCounts($Counts) {
    # Objeto de conteos -> diccionario plano 'clave' = valor (para comparar y para el informe).
    $flat = [ordered]@{}
    $flat['alembic_version'] = $Counts.alembic_version
    foreach ($p in @($Counts.tables.PSObject.Properties)) { $flat["tabla:$($p.Name)"] = [string]$p.Value }
    foreach ($group in @('email_sync_items_by_state', 'email_sync_runs_by_status', 'email_messages_by_state', 'integrations')) {
        $value = $Counts.$group
        if ($null -eq $value) { $flat[$group] = $null; continue }
        foreach ($p in @($value.PSObject.Properties)) { $flat["${group}:$($p.Name)"] = [string]$p.Value }
        if (@($value.PSObject.Properties).Count -eq 0) { $flat[$group] = '(vacío)' }
    }
    $flat['gmail_checkpoint'] = $Counts.gmail_checkpoint
    $flat['audit_max_id'] = [string]$Counts.audit_max_id
    return $flat
}

function Compare-BackupCounts($Expected, $Actual) {
    # Devuelve una fila por clave: esperado (manifiesto), restaurado y si coinciden. Ninguna clave se ignora.
    $e = ConvertTo-FlatCounts $Expected; $a = ConvertTo-FlatCounts $Actual
    $keys = @($e.Keys) + @($a.Keys | Where-Object { -not $e.Contains($_) })
    foreach ($key in $keys) {
        $ev = if ($e.Contains($key)) { $e[$key] } else { '(ausente)' }
        $av = if ($a.Contains($key)) { $a[$key] } else { '(ausente)' }
        [pscustomobject]@{ Clave = $key; Manifiesto = $ev; Restaurado = $av; Coincide = ("$ev" -eq "$av") }
    }
}

function Get-PilotToolImage([string]$Project) {
    # Imagen con Python para el ATS piloto: el puntero del proyecto o, si no existe, la del contenedor del piloto.
    $pointer = "$Project-backend:local"
    $previous = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try {
        & docker image inspect $pointer *> $null
        if ($LASTEXITCODE -eq 0) { return $pointer }
        $image = (& docker inspect -f '{{.Image}}' "$Project-pilot-ats-1" 2>$null) -join ''
        if ($LASTEXITCODE -eq 0 -and $image.Trim()) { return $image.Trim() }
    }
    finally { $ErrorActionPreference = $previous }
    return $null
}

function Test-DockerVolume([string]$Name) {
    $previous = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try { & docker volume inspect $Name *> $null; return ($LASTEXITCODE -eq 0) } finally { $ErrorActionPreference = $previous }
}

function Invoke-PilotTool([string]$ToolImage, [string[]]$Mounts, [string[]]$Arguments, [switch]$AsRoot) {
    # Contenedor auxiliar efímero: sin red, sistema de archivos de solo lectura, sin capacidades. Solo la restauración
    # corre como root (con CHOWN y DAC_OVERRIDE y nada más) para escribir en un volumen nuevo y dejarlo del usuario del
    # servicio.
    $run = @('run', '--rm', '--network', 'none', '--read-only', '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges',
             '--tmpfs', '/tmp', '-v', "$($PSScriptRoot):/ajh-scripts:ro")
    if ($AsRoot) { $run += @('--user', '0:0', '--cap-add', 'CHOWN', '--cap-add', 'DAC_OVERRIDE') }
    foreach ($mount in $Mounts) { $run += @('-v', $mount) }
    $run += @('--entrypoint', 'python', $ToolImage, '/ajh-scripts/pilot_data.py') + $Arguments
    $previous = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try { $out = @(& docker @run 2>&1 | ForEach-Object { "$_" }) } finally { $ErrorActionPreference = $previous }
    return @{ Code = $LASTEXITCODE; Output = $out; Json = ($out | Where-Object { $_.TrimStart().StartsWith('{') } | Select-Object -Last 1) }
}

function Backup-PilotData([string]$Volume, [string]$ToolImage, [string]$OutDir) {
    # Copia en línea del volumen del ATS piloto. Devuelve el bloque «pilot» del manifiesto (incluido o el motivo).
    if (-not (Test-DockerVolume $Volume)) { return [ordered]@{ included = $false; reason = "no existe el volumen $Volume" } }
    if (-not $ToolImage) { return [ordered]@{ included = $false; reason = 'no hay imagen con Python para copiar el ATS piloto' } }
    New-Item -ItemType Directory -Path $OutDir -Force | Out-Null
    # El volumen se monta en lectura y escritura solo porque SQLite en WAL necesita el archivo -shm para leer;
    # la base se abre con mode=ro y el script no escribe en el volumen.
    $r = Invoke-PilotTool $ToolImage @("${Volume}:/data", "${OutDir}:/out") @('backup', '/data', '/out')
    if (-not $r.Json) { throw "La copia del ATS piloto falló ($($r.Code)): $(($r.Output | Select-Object -Last 3) -join ' ')" }
    $result = $r.Json | ConvertFrom-Json
    if ($r.Code -ne 0) { throw "La copia del ATS piloto no pasó la verificación (integridad: $($result.integrity))." }
    return $result
}

function Restore-PilotData([string]$Volume, [string]$ToolImage, [string]$InDir, $PilotManifest) {
    # Restaura la copia en un volumen VACÍO (el script se niega a sobrescribir) y verifica integridad y conteos.
    $expected = Join-Path $InDir 'pilot-manifest.json'
    [IO.File]::WriteAllText($expected, ($PilotManifest | ConvertTo-Json -Depth 6), (New-Object Text.UTF8Encoding $false))
    # Dueño final: el usuario con el que corre el servicio del ATS piloto (el de la imagen).
    $previous = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try { $owner = ((& docker run --rm --network none --entrypoint id $ToolImage -u) -join '').Trim() + ':' + ((& docker run --rm --network none --entrypoint id $ToolImage -g) -join '').Trim() }
    finally { $ErrorActionPreference = $previous }
    $r = Invoke-PilotTool $ToolImage @("${Volume}:/data", "${InDir}:/in:ro") @('restore', '/in', '/data', '/in/pilot-manifest.json', $owner) -AsRoot
    Remove-Item -LiteralPath $expected -Force -ErrorAction SilentlyContinue
    if (-not $r.Json) { return [pscustomobject]@{ ok = $false; problems = @("la restauración no respondió ($($r.Code)): $(($r.Output | Select-Object -Last 3) -join ' ')") } }
    return ($r.Json | ConvertFrom-Json)
}
