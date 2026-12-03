# G-F: funciones comunes de despliegue (Deploy-Local.ps1, Start-Local.ps1, Test-Deploy.ps1).
# Nada aquí construye ni migra por sí solo: solo lee estado (Git, imágenes, base) y ejecuta lo que el script llamador pide.
. (Join-Path $PSScriptRoot 'BackupCrypto.ps1')

$script:DeployProductionProject = 'ai-job-hunter'

function Get-DeployNames([string]$Project) {
    # Nombres derivados del proyecto Compose: así un entorno de prueba nunca toca las imágenes ni contenedores reales.
    return @{
        Project = $Project; BackendRepo = "$Project-backend"; WebRepo = "$Project-web"
        Db = "$Project-db-1"; Api = "$Project-api-1"; Web = "$Project-web-1"; Pilot = "$Project-pilot-ats-1"
        # Punteros que usan las tareas programadas, el simulacro y Start-Local sin -Revision.
        BackendPointer = "$Project-backend:local"; WebPointer = "$Project-web:latest"
    }
}

function Invoke-Native {
    # Ejecuta un comando nativo sin que PowerShell 5.1 trate su stderr (progreso de docker/git) como error.
    # Devuelve la salida (texto) y deja el código en $LASTEXITCODE.
    $previous = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try { $output = & $args[0] @($args | Select-Object -Skip 1) 2>&1 | ForEach-Object { "$_" } }
    finally { $ErrorActionPreference = $previous }
    return $output
}

function Invoke-ComposeFor {
    # docker compose del proyecto indicado, con las imágenes indicadas (variables AJH_*), mostrando su salida.
    param([string]$RepoRoot, [string]$Project, [string[]]$ComposeFile, [hashtable]$Images, [string[]]$Arguments)
    $files = @('-f', (Join-Path $RepoRoot 'docker-compose.yml'))
    foreach ($file in $ComposeFile) { if ($file) { $files += @('-f', $file) } }
    $saved = @{ B = $env:AJH_BACKEND_IMAGE; W = $env:AJH_WEB_IMAGE }
    try {
        if ($Images -and $Images.Backend) { $env:AJH_BACKEND_IMAGE = $Images.Backend } else { Remove-Item Env:AJH_BACKEND_IMAGE -ErrorAction SilentlyContinue }
        if ($Images -and $Images.Web) { $env:AJH_WEB_IMAGE = $Images.Web } else { Remove-Item Env:AJH_WEB_IMAGE -ErrorAction SilentlyContinue }
        $previous = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
        try { & docker compose --project-directory $RepoRoot -p $Project @files @Arguments 2>&1 | ForEach-Object { Write-Host "    $_" } }
        finally { $ErrorActionPreference = $previous }
        return $LASTEXITCODE
    }
    finally {
        if ($null -eq $saved.B) { Remove-Item Env:AJH_BACKEND_IMAGE -ErrorAction SilentlyContinue } else { $env:AJH_BACKEND_IMAGE = $saved.B }
        if ($null -eq $saved.W) { Remove-Item Env:AJH_WEB_IMAGE -ErrorAction SilentlyContinue } else { $env:AJH_WEB_IMAGE = $saved.W }
    }
}

function Get-MigrationGraph([string[]]$Lines) {
    # Líneas "archivo:revision = "x"" / "archivo:down_revision = "y"" -> @{ revision = down_revision } (None -> '').
    $byFile = @{}
    foreach ($line in $Lines) {
        if ($line -match '^(?<file>[^:]+\.py):(?<key>revision|down_revision)\s*=\s*(?<value>.+)$') {
            if (-not $byFile.ContainsKey($Matches.file)) { $byFile[$Matches.file] = @{} }
            $byFile[$Matches.file][$Matches.key] = ($Matches.value.Trim() -replace '^["'']|["'']$', '')
        }
    }
    $graph = @{}
    foreach ($entry in $byFile.Values) {
        if ($entry.revision) { $graph[$entry.revision] = $(if ($entry.down_revision -and $entry.down_revision -ne 'None') { $entry.down_revision } else { '' }) }
    }
    return $graph
}

function Get-CommitMigrations([string]$RepoRoot, [string]$Sha) {
    $lines = @()
    foreach ($path in (Invoke-Native git -C $RepoRoot ls-tree -r --name-only $Sha -- backend/migrations/versions | Where-Object { $_ -like '*.py' })) {
        $lines += (Invoke-Native git -C $RepoRoot show "${Sha}:$path" | Where-Object { $_ -match '^(revision|down_revision)\s*=' } | ForEach-Object { "${path}:$_" })
    }
    return Get-MigrationGraph $lines
}

function Get-ImageMigrations([string]$Image) {
    # Lee las migraciones que trae la imagen (funciona también con imágenes anteriores a G-F).
    $lines = Invoke-Native docker run --rm --network none --entrypoint sh $Image -c "grep -H -E '^(revision|down_revision) *=' migrations/versions/*.py"
    if ($LASTEXITCODE -ne 0) { throw "No se pudieron leer las migraciones de la imagen $Image" }
    return Get-MigrationGraph $lines
}

function Test-MigrationCompatibility([hashtable]$Graph, [string]$Current) {
    # Misma regla que app/db_compat.py: la revisión de la base debe existir en la imagen y ser antecesora de su única cabeza.
    $referenced = @{}; foreach ($down in $Graph.Values) { if ($down) { $referenced[$down] = $true } }
    $heads = @($Graph.Keys | Where-Object { -not $referenced.ContainsKey($_) })
    $result = [ordered]@{ Compatible = $false; Current = $Current; Head = $null; Pending = @(); Reason = $null }
    if ($heads.Count -ne 1) { $result.Reason = "La imagen tiene $($heads.Count) cabezas de migración; debe tener exactamente una"; return $result }
    $result.Head = $heads[0]
    $chain = @(); $cursor = $heads[0]
    while ($cursor) { $chain += $cursor; $cursor = $Graph[$cursor] }   # cabeza -> base
    if ($Current -and -not $Graph.ContainsKey($Current)) {
        $result.Reason = "La base está en $Current, una revisión que esta imagen no conoce (base por delante o en otra rama). No se migra ni se hace downgrade."
        return $result
    }
    if ($Current -and ($chain -notcontains $Current)) { $result.Reason = "La base está en $Current, que no es antecesora de la cabeza $($heads[0])"; return $result }
    $index = if ($Current) { [array]::IndexOf($chain, $Current) } else { $chain.Count }
    $pending = @(); for ($i = $index - 1; $i -ge 0; $i--) { $pending += $chain[$i] }
    $result.Pending = $pending; $result.Compatible = $true
    return $result
}

function Get-DbRevision([string]$RepoRoot, [string]$DbContainer) {
    # Solo lectura. '' = base sin migraciones (instalación nueva). Lanza si la base no responde.
    $id = Get-DbIdentity $RepoRoot
    $exists = (Invoke-Native docker exec $DbContainer psql -U $id.User -d $id.Db -tAc "SELECT to_regclass('alembic_version') IS NOT NULL") -join ''
    if ($LASTEXITCODE -ne 0) { throw "No se pudo consultar la base ($DbContainer)" }
    if ($exists.Trim() -ne 't') { return '' }
    $revision = (Invoke-Native docker exec $DbContainer psql -U $id.User -d $id.Db -tAc 'SELECT version_num FROM alembic_version') -join ''
    if ($LASTEXITCODE -ne 0) { throw "No se pudo leer alembic_version ($DbContainer)" }
    return $revision.Trim()
}

function Get-DbSnapshot([string]$RepoRoot, [string]$DbContainer) {
    # Solo lectura: lo que un despliegue nunca debe cambiar por sí mismo (política, parada, checkpoint de Gmail).
    $id = Get-DbIdentity $RepoRoot
    $sql = "SELECT json_build_object('policy_id', (SELECT max(id) FROM autonomy_policies), " +
           "'policy_mode', (SELECT config->>'mode' FROM autonomy_policies ORDER BY id DESC LIMIT 1), " +
           "'paused', (SELECT paused FROM autonomy_state LIMIT 1), " +
           "'gmail_watermark', (SELECT watermark FROM email_integrations WHERE provider = 'gmail'), " +
           "'applications', (SELECT count(*) FROM applications))"
    $text = (Invoke-Native docker exec $DbContainer psql -U $id.User -d $id.Db -tAc $sql) -join ''
    if ($LASTEXITCODE -ne 0 -or -not $text.Trim()) { return $null }
    return ($text.Trim() | ConvertFrom-Json)
}

function Get-ImageLabel([string]$Image, [string]$Label) {
    # Se leen todas las etiquetas como JSON: PowerShell 5.1 quita las comillas internas de los argumentos nativos,
    # así que una plantilla {{index .Config.Labels "x"}} llegaría rota a docker.
    $json = (Invoke-Native docker image inspect -f '{{json .Config.Labels}}' $Image) -join ''
    if ($LASTEXITCODE -ne 0 -or -not $json.Trim() -or $json.Trim() -eq 'null') { return $null }
    $labels = $json | ConvertFrom-Json
    $property = $labels.PSObject.Properties | Where-Object Name -eq $Label
    if ($property) { return [string]$property.Value }
    return $null
}

function Get-ImageId([string]$Image) {
    $value = (Invoke-Native docker image inspect -f '{{.Id}}' $Image) -join ''
    if ($LASTEXITCODE -ne 0) { return $null }
    return $value.Trim()
}

function Get-ContainerImageId([string]$Container) {
    $value = (Invoke-Native docker inspect -f '{{.Image}}' $Container) -join ''
    if ($LASTEXITCODE -ne 0) { return $null }
    return $value.Trim()
}

function Get-DeployState([string]$RepoRoot) {
    $path = Join-Path $RepoRoot '.deploy\current.json'
    if (-not (Test-Path -LiteralPath $path)) { return $null }
    return (Get-Content -Raw -Encoding UTF8 -LiteralPath $path | ConvertFrom-Json)
}

function Save-DeployState([string]$RepoRoot, $State) {
    $dir = Join-Path $RepoRoot '.deploy'
    New-Item -ItemType Directory -Path $dir -Force | Out-Null
    [IO.File]::WriteAllText((Join-Path $dir 'current.json'), ($State | ConvertTo-Json -Depth 5), (New-Object Text.UTF8Encoding $false))
}

function Add-DeployRecord([string]$RepoRoot, $Record) {
    # Historial de despliegues (logs/despliegues.jsonl): una línea JSON por intento, éxito o fallo.
    $dir = Join-Path $RepoRoot 'logs'
    New-Item -ItemType Directory -Path $dir -Force | Out-Null
    $line = ($Record | ConvertTo-Json -Depth 5 -Compress)
    [IO.File]::AppendAllText((Join-Path $dir 'despliegues.jsonl'), $line + "`n", (New-Object Text.UTF8Encoding $false))
}

function Wait-HttpInContainer([string]$Container, [string]$Url, [int]$Seconds = 120) {
    # Comprueba una URL desde dentro del contenedor (sirve también sin puertos publicados). Devuelve el cuerpo.
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        $body = (Invoke-Native docker exec $Container wget -qO- $Url) -join "`n"
        if ($LASTEXITCODE -eq 0) { return $body }
        Start-Sleep -Seconds 3
    }
    throw "$Url no respondió en $Container en $Seconds segundos"
}

function Get-ApiHealth([string]$ApiContainer) {
    # /api/health con el token del propio contenedor (el token nunca sale de él). Devuelve el JSON.
    $code = "import json,urllib.request;t=open('/run/secrets/api_token').read().strip();" +
            "r=urllib.request.Request('http://127.0.0.1:8000/api/health',headers={'Authorization':'Bearer '+t});" +
            "print(urllib.request.urlopen(r,timeout=5).read().decode())"
    $text = (Invoke-Native docker exec $ApiContainer python -c $code) -join ''
    if ($LASTEXITCODE -ne 0) { throw "La API ($ApiContainer) no respondió a /api/health" }
    return ($text | ConvertFrom-Json)
}

function Get-ApiSchedule([string]$ApiContainer) {
    # Configuración de la sincronización programada que un despliegue debe conservar (sin secretos).
    $code = "import json;from app.core.config import settings as s;print(json.dumps({'scheduler_enabled':s.scheduler_enabled," +
            "'gmail_poll_minutes':s.gmail_poll_minutes,'gmail_lookback_days':s.gmail_lookback_days," +
            "'gmail_max_messages_per_sync':s.gmail_max_messages_per_sync}))"
    $text = (Invoke-Native docker exec $ApiContainer python -c $code) -join ''
    if ($LASTEXITCODE -ne 0) { return $null }
    return ($text | ConvertFrom-Json)
}
