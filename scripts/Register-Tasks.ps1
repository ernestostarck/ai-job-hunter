# Tareas programadas de Windows para la operación diaria (se ejecutan con tu usuario, sin privilegios de administrador).
#   ./scripts/Register-Tasks.ps1                 # crea o actualiza las tareas
#   ./scripts/Register-Tasks.ps1 -Status         # muestra estado, última y próxima ejecución
#   ./scripts/Register-Tasks.ps1 -Remove         # elimina las tareas
# Tareas (carpeta \AI Job Hunter\ del Programador de tareas):
#   Respaldo diario   21:30: respaldo cifrado + restauración de prueba (si el equipo estaba apagado, se ejecuta al encender)
#   Simulacro semanal domingo 12:00: recuperación completa del último respaldo en un entorno aislado
# Ambas necesitan Docker Desktop y el sistema abiertos a esa hora.
# El inicio automático con Windows se descartó por alcance (fase 10.5): este script no crea ninguna tarea de inicio
# al iniciar sesión (si existe una «Inicio» de una versión anterior, no la toca). El sistema se inicia a mano:
# abrir Docker Desktop y ejecutar Start-Local.ps1.
param([switch]$Status, [switch]$Remove, [string]$BackupTime = '21:30', [string]$DrillTime = '12:00')
$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
$folder = '\AI Job Hunter\'
$user = [Security.Principal.WindowsIdentity]::GetCurrent().Name

if ($Status) {
    Get-ScheduledTask -TaskPath $folder -ErrorAction SilentlyContinue | ForEach-Object {
        $info = $_ | Get-ScheduledTaskInfo
        [pscustomobject]@{ Tarea = $_.TaskName; Estado = $_.State; Ultima = $info.LastRunTime; Resultado = $info.LastTaskResult; Proxima = $info.NextRunTime }
    } | Format-Table -AutoSize
    return
}
if ($Remove) {
    Get-ScheduledTask -TaskPath $folder -ErrorAction SilentlyContinue | Unregister-ScheduledTask -Confirm:$false
    Write-Host 'Tareas eliminadas.'
    return
}

function New-ScriptAction([string]$Script, [string]$Arguments) {
    $path = Join-Path $PSScriptRoot $Script
    return New-ScheduledTaskAction -Execute 'powershell.exe' -WorkingDirectory $repoRoot `
        -Argument "-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$path`" $Arguments"
}

$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Hours 1) -MultipleInstances IgnoreNew -RestartCount 2 -RestartInterval (New-TimeSpan -Minutes 10)

$tasks = @(
    @{ Name = 'Respaldo diario'; Action = (New-ScriptAction 'Backup-Local.ps1' '-Verify -Log'); Trigger = (New-ScheduledTaskTrigger -Daily -At $BackupTime);
       Description = 'Respaldo cifrado y restauración de prueba. Resultado visible en Resumen y en el reporte diario.' },
    @{ Name = 'Simulacro semanal'; Action = (New-ScriptAction 'Restore-Local.ps1' '-Latest -Drill -Log'); Trigger = (New-ScheduledTaskTrigger -Weekly -DaysOfWeek Sunday -At $DrillTime);
       Description = 'Recuperación completa del último respaldo en un entorno aislado; no toca los datos en uso.' }
)
foreach ($task in $tasks) {
    Register-ScheduledTask -TaskPath $folder -TaskName $task.Name -Action $task.Action -Trigger $task.Trigger -Principal $principal `
        -Settings $settings -Description $task.Description -Force | Out-Null
    Write-Host "Tarea registrada: $($task.Name)"
}
Write-Host 'Recuerda: las tareas solo funcionan si Docker Desktop y el sistema están abiertos a la hora programada.'
& $PSCommandPath -Status
