$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
$envPath = Join-Path $repoRoot '.env'
$secretDirectory = Join-Path $repoRoot 'secrets'

if (-not (Test-Path -LiteralPath $envPath)) {
    Copy-Item -LiteralPath (Join-Path $repoRoot '.env.example') -Destination $envPath
}
New-Item -ItemType Directory -Path $secretDirectory -Force | Out-Null

function New-SecretHex([int]$byteCount) {
    $randomBytes = [byte[]]::new($byteCount)
    $generator = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $generator.GetBytes($randomBytes) } finally { $generator.Dispose() }
    return -join ($randomBytes | ForEach-Object { $_.ToString('x2') })
}

$envLines = [System.Collections.Generic.List[string]]::new()
if (Test-Path -LiteralPath $envPath) { (Get-Content -LiteralPath $envPath) | ForEach-Object { $envLines.Add($_) } }
function Get-EnvSecret([string]$name) {
    $line = $envLines | Where-Object { $_ -match "^$name=" } | Select-Object -First 1
    if ($line) { return $line.Substring($name.Length + 1) }
    return ''
}

$postgresPassword = Get-EnvSecret 'POSTGRES_PASSWORD'
if ($postgresPassword.Length -lt 24 -or $postgresPassword -match '(?i)replace|example|changeme') { $postgresPassword = New-SecretHex 32 }
$apiToken = Get-EnvSecret 'API_TOKEN'
if ($apiToken.Length -lt 32 -or $apiToken -match '(?i)replace|example|changeme') { $apiToken = New-SecretHex 32 }
$secrets = @{
    'postgres_password.txt' = $postgresPassword
    'api_token.txt' = $apiToken
    'postgres_app_password.txt' = New-SecretHex 32
    'smtp_password.txt' = Get-EnvSecret 'SMTP_PASSWORD'
    # Gmail: OAuth client JSON (pegado por la persona) y clave AES-256 del refresh token.
    'gmail_client.json' = ''
    'gmail_token_key.txt' = New-SecretHex 32
}
foreach ($name in $secrets.Keys) {
    $path = Join-Path $secretDirectory $name
    if (-not (Test-Path -LiteralPath $path)) {
        [System.IO.File]::WriteAllText($path, $secrets[$name], [System.Text.UTF8Encoding]::new($false))
    }
}

# Move credentials from older .env-based installs into the local secret files.
$safeEnvLines = $envLines | Where-Object { $_ -notmatch '^(POSTGRES_PASSWORD|API_TOKEN|SMTP_PASSWORD)=' }
[System.IO.File]::WriteAllLines($envPath, [string[]]$safeEnvLines, [System.Text.UTF8Encoding]::new($false))

# Limit these local secret files to the current Windows account and SYSTEM.
$identity = (Get-Acl -LiteralPath $repoRoot).Owner
# Grant on the folder only; (OI)(CI) on files leaves them with an empty ACL that Docker cannot mount.
& icacls $secretDirectory /inheritance:r /grant:r "${identity}:(OI)(CI)F" 'SYSTEM:(OI)(CI)F' | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'No se pudieron restringir los permisos de la carpeta secrets.' }
& icacls (Join-Path $secretDirectory '*') /reset | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'No se pudieron aplicar los permisos heredados a los secretos.' }

Write-Host 'Configuración local lista. Edita .env para SMTP_USER y completa secrets/smtp_password.txt si habilitarás el correo.'
Write-Host 'Las claves API y PostgreSQL se generaron localmente y no se muestran en pantalla.'
