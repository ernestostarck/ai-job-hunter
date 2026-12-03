# Shared helpers for encrypted backups (dot-sourced by Backup-Local.ps1 and Restore-Local.ps1).
# Format: "AJHB1" | salt(16) | iv(16) | AES-256-CBC ciphertext | HMAC-SHA256(32) over everything before it.
# Keys: PBKDF2-SHA256, 600000 iterations, 64 bytes -> 32 encryption + 32 authentication.
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'PrivateTemp.ps1')   # G-F.3: carpetas temporales privadas
$script:BackupMagic = [Text.Encoding]::ASCII.GetBytes('AJHB1')
$script:BackupIterations = 600000

function Get-BackupKeys([string]$Passphrase, [byte[]]$Salt) {
    $kdf = New-Object Security.Cryptography.Rfc2898DeriveBytes($Passphrase, $Salt, $script:BackupIterations,
        [Security.Cryptography.HashAlgorithmName]::SHA256)
    try { $material = $kdf.GetBytes(64) } finally { $kdf.Dispose() }
    return @{ Enc = $material[0..31]; Mac = $material[32..63] }
}

function Protect-BackupFile([string]$InputPath, [string]$OutputPath, [string]$Passphrase) {
    $random = [Security.Cryptography.RandomNumberGenerator]::Create()
    $salt = New-Object byte[] 16; $iv = New-Object byte[] 16
    $random.GetBytes($salt); $random.GetBytes($iv); $random.Dispose()
    $keys = Get-BackupKeys $Passphrase $salt
    $aes = [Security.Cryptography.Aes]::Create()
    $aes.Mode = 'CBC'; $aes.Padding = 'PKCS7'; $aes.Key = [byte[]]$keys.Enc; $aes.IV = $iv
    $plain = [IO.File]::ReadAllBytes($InputPath)
    try { $cipher = $aes.CreateEncryptor().TransformFinalBlock($plain, 0, $plain.Length) } finally { $aes.Dispose() }
    $body = New-Object IO.MemoryStream
    foreach ($part in @($script:BackupMagic, $salt, $iv, $cipher)) { $body.Write($part, 0, $part.Length) }
    $hmac = New-Object Security.Cryptography.HMACSHA256(,[byte[]]$keys.Mac)
    $tag = $hmac.ComputeHash($body.ToArray()); $hmac.Dispose()
    $body.Write($tag, 0, $tag.Length)
    [IO.File]::WriteAllBytes($OutputPath, $body.ToArray())
}

function Unprotect-BackupFile([string]$InputPath, [string]$OutputPath, [string]$Passphrase) {
    $data = [IO.File]::ReadAllBytes($InputPath)
    if ($data.Length -lt 5 + 16 + 16 + 16 + 32) { throw 'El archivo de respaldo está incompleto.' }
    $magic = [Text.Encoding]::ASCII.GetString($data, 0, 5)
    if ($magic -ne 'AJHB1') { throw 'No es un respaldo de AI Job Hunter (formato desconocido).' }
    $salt = $data[5..20]; $iv = $data[21..36]
    $keys = Get-BackupKeys $Passphrase ([byte[]]$salt)
    $hmac = New-Object Security.Cryptography.HMACSHA256(,[byte[]]$keys.Mac)
    $expected = $hmac.ComputeHash($data, 0, $data.Length - 32); $hmac.Dispose()
    $supplied = $data[($data.Length - 32)..($data.Length - 1)]
    $diff = 0; for ($i = 0; $i -lt 32; $i++) { $diff = $diff -bor ($expected[$i] -bxor $supplied[$i]) }
    if ($diff -ne 0) { throw 'Frase de paso incorrecta o respaldo alterado (falló la verificación HMAC).' }
    $aes = [Security.Cryptography.Aes]::Create()
    $aes.Mode = 'CBC'; $aes.Padding = 'PKCS7'; $aes.Key = [byte[]]$keys.Enc; $aes.IV = [byte[]]$iv
    try { $plain = $aes.CreateDecryptor().TransformFinalBlock($data, 37, $data.Length - 37 - 32) } finally { $aes.Dispose() }
    [IO.File]::WriteAllBytes($OutputPath, $plain)
}

function Get-BackupPassphrase([string]$RepoRoot, [switch]$CreateIfMissing) {
    $path = Join-Path $RepoRoot 'secrets\backup_passphrase.txt'
    if (-not (Test-Path -LiteralPath $path)) {
        if (-not $CreateIfMissing) { throw "Falta $path. Ejecuta primero ./scripts/Backup-Local.ps1 o crea el archivo con tu frase de paso." }
        $bytes = New-Object byte[] 32
        $random = [Security.Cryptography.RandomNumberGenerator]::Create(); $random.GetBytes($bytes); $random.Dispose()
        [IO.File]::WriteAllText($path, [Convert]::ToBase64String($bytes), (New-Object Text.UTF8Encoding($false)))
        & icacls $path /reset | Out-Null  # inherit the restricted ACL of secrets/
        Write-Warning "Se creó una frase de paso nueva en $path. Guárdala también en tu gestor de contraseñas: sin ella los respaldos no se pueden restaurar."
    }
    $value = ([IO.File]::ReadAllText($path)).Trim()
    if ($value.Length -lt 16) { throw 'La frase de paso de respaldo debe tener al menos 16 caracteres.' }
    return $value
}

function Get-FileSha256([string]$Path) { return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant() }

function Invoke-Docker {
    # Native docker calls without PowerShell turning stderr progress into errors.
    $previous = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try { & docker @args 2>&1 | ForEach-Object { "$_" } | Write-Verbose; if ($LASTEXITCODE -ne 0) { throw "docker $($args -join ' ') falló ($LASTEXITCODE)" } }
    finally { $ErrorActionPreference = $previous }
}


# ---------------------------------------------------------------- Fase 9: registro y utilidades comunes

function Initialize-DockerCli {
    # La salida de docker/psql viene en UTF-8; sin esto PowerShell 5.1 la decodifica con la página de la consola (acentos rotos).
    [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
    $OutputEncoding = [Text.UTF8Encoding]::new($false)
    # G-F.3: DOCKER_CONFIG privado por ejecución (antes: %TEMP%\ai-job-hunter-docker-cli, escribible por otras cuentas).
    Initialize-AjhDockerConfig
    $env:DOCKER_HOST = 'npipe:////./pipe/docker_engine'
}

function Get-DbIdentity([string]$RepoRoot) {
    $lines = Get-Content (Join-Path $RepoRoot '.env')
    $db = (($lines | Where-Object { $_ -match '^POSTGRES_DB=' }) -replace '^POSTGRES_DB=', ''); if (-not $db) { $db = 'ai_job_hunter' }
    $user = (($lines | Where-Object { $_ -match '^POSTGRES_USER=' }) -replace '^POSTGRES_USER=', ''); if (-not $user) { $user = 'jobhunter' }
    return @{ Db = $db.Trim(); User = $user.Trim() }
}

function Get-EnvValue([string]$RepoRoot, [string]$Name) {
    $line = Get-Content (Join-Path $RepoRoot '.env') | Where-Object { $_ -match "^$Name=" } | Select-Object -First 1
    if ($line) { return $line.Substring($Name.Length + 1).Trim() }
    return ''
}

function Write-BackupRun {
    # Registra el resultado en backup_runs (como dueño, dentro del contenedor de la base). Nunca interrumpe al llamador.
    param([string]$RepoRoot, [string]$Kind, [string]$Status, [string]$FileName = '', [long]$Size = 0,
          [string]$Version = '', [string]$Detail = '', [string]$CopiedTo = '', [string]$Container = 'ai-job-hunter-db-1')
    $id = Get-DbIdentity $RepoRoot
    $clean = { param($v) (($v -replace '[\r\n]+', ' ') -replace '"', "'").Trim() }
    $sql = "INSERT INTO backup_runs (kind, status, file_name, size_bytes, alembic_version, detail, copied_to) VALUES (:'kind', :'status', NULLIF(:'file', ''), NULLIF(:'size', '0')::bigint, NULLIF(:'ver', ''), NULLIF(:'detail', ''), NULLIF(:'copied', ''));"
    $previous = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try {
        $sql | & docker exec -i $Container psql -U $id.User -d $id.Db -q -v ON_ERROR_STOP=1 -v "kind=$Kind" -v "status=$Status" `
            -v "file=$(& $clean $FileName)" -v "size=$Size" -v "ver=$(& $clean $Version)" -v "detail=$(& $clean $Detail)" `
            -v "copied=$(& $clean $CopiedTo)" -f - 2>&1 | Out-Null
        if ($LASTEXITCODE -ne 0) { Write-Warning 'No se pudo registrar el resultado en la base de datos.' }
    }
    finally { $ErrorActionPreference = $previous }
}

function Start-ScriptLog([string]$RepoRoot, [string]$Name) {
    # Registro de las tareas programadas en logs/ (retención: 30 archivos por tarea).
    $dir = Join-Path $RepoRoot 'logs'
    New-Item -ItemType Directory -Path $dir -Force | Out-Null
    Get-ChildItem -LiteralPath $dir -Filter "$Name-*.log" | Sort-Object Name -Descending | Select-Object -Skip 30 | Remove-Item -Force
    Start-Transcript -LiteralPath (Join-Path $dir ("$Name-" + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.log')) | Out-Null
}

function Wait-DockerEngine([int]$Seconds = 600) {
    # Recién abierto, Docker Desktop tarda en levantar el motor: esperar en lugar de fallar.
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        $previous = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
        & docker version --format '{{.Server.Version}}' *> $null
        $ok = ($LASTEXITCODE -eq 0); $ErrorActionPreference = $previous
        if ($ok) { return }
        Start-Sleep -Seconds 5
    }
    throw "El motor de Docker no respondió en $Seconds segundos. Abre Docker Desktop, espera a que indique que el motor está en marcha y vuelve a intentarlo."
}

function Wait-ContainerHealthy([string]$Container, [int]$Seconds = 180) {
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        $state = (& docker inspect $Container --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' 2>$null)
        if ($state -eq 'healthy') { return }
        Start-Sleep -Seconds 3
    }
    throw "$Container no quedó saludable en $Seconds segundos."
}

function Invoke-DockerQuiet {
    # Para limpieza: los mensajes de progreso de Docker van a stderr y PowerShell 5.1 los trataría como error.
    $previous = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try { & docker @args *> $null } finally { $ErrorActionPreference = $previous }
}
