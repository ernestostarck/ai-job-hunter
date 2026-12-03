# Rotación de secretos (fase 9). Genera valores nuevos sin mostrarlos y reinicia lo necesario.
#   ./scripts/Rotate-Secrets.ps1 -AppDbPassword   # contraseña del rol de la API (el servicio migrate la aplica)
#   ./scripts/Rotate-Secrets.ps1 -ApiToken        # token del panel: cierra todas las sesiones; inicia sesión con el nuevo
#   ./scripts/Rotate-Secrets.ps1 -OwnerDbPassword # contraseña del dueño de la base (cambia el rol y el archivo)
# Rotar tras sospechar una filtración, al compartir el equipo o periódicamente. Cada rotación queda en logs/.
param([switch]$AppDbPassword, [switch]$ApiToken, [switch]$OwnerDbPassword)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'BackupCrypto.ps1')
$repoRoot = Split-Path -Parent $PSScriptRoot
if (-not ($AppDbPassword -or $ApiToken -or $OwnerDbPassword)) { throw 'Indica qué rotar: -AppDbPassword, -ApiToken u -OwnerDbPassword.' }
Start-ScriptLog $repoRoot 'rotacion'
Initialize-DockerCli
$secrets = Join-Path $repoRoot 'secrets'

function New-HexSecret {
    $bytes = New-Object byte[] 32
    $random = [Security.Cryptography.RandomNumberGenerator]::Create(); $random.GetBytes($bytes); $random.Dispose()
    return -join ($bytes | ForEach-Object { $_.ToString('x2') })
}
function Set-SecretFile([string]$Name, [string]$Value) {
    # Se reescribe el contenido del archivo existente: conserva los permisos restringidos de secrets/.
    [IO.File]::WriteAllText((Join-Path $secrets $Name), $Value, (New-Object Text.UTF8Encoding($false)))
}

try {
    if ($OwnerDbPassword) {
        $id = Get-DbIdentity $repoRoot
        $value = New-HexSecret
        # La imagen de PostgreSQL solo lee el archivo al crear la base: hay que cambiar el rol y luego el archivo.
        "ALTER ROLE `"$($id.User)`" PASSWORD :'pw';" | & docker exec -i ai-job-hunter-db-1 psql -U $id.User -d $id.Db -q -v ON_ERROR_STOP=1 -v "pw=$value" -f -
        if ($LASTEXITCODE -ne 0) { throw 'No se pudo cambiar la contraseña del dueño.' }
        Set-SecretFile 'postgres_password.txt' $value
        Write-Host 'Contraseña del dueño rotada (solo la usa el servicio migrate).'
    }
    if ($AppDbPassword) {
        Set-SecretFile 'postgres_app_password.txt' (New-HexSecret)
        Write-Host 'Contraseña del rol de la API rotada.'
    }
    if ($ApiToken) {
        Set-SecretFile 'api_token.txt' (New-HexSecret)
        Write-Host 'Token del panel rotado: todas las sesiones quedan cerradas. El nuevo token está en secrets/api_token.txt.'
    }
    # migrate vuelve a aplicar la contraseña del rol; la API relee sus secretos al reiniciar.
    & (Join-Path $PSScriptRoot 'Compose-Local.ps1') up -d --force-recreate migrate api
    if ($LASTEXITCODE -ne 0) { throw 'No se pudieron reiniciar los servicios.' }
    Wait-ContainerHealthy 'ai-job-hunter-api-1' 240
    Write-Host 'Servicios reiniciados con los secretos nuevos.'
}
finally {
    Stop-Transcript | Out-Null
}
