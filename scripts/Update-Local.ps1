# Actualización: desde G-F delega en Deploy-Local.ps1, que construye desde un commit explícito, hace un respaldo verificado,
# comprueba la compatibilidad de migraciones, migra, arranca y verifica la versión real.
#   ./scripts/Update-Local.ps1 -Ref <rama|tag> -Commit <sha>
# Ya no reconstruye desde el árbol de trabajo ni restaura la base automáticamente si algo falla: restaurar un respaldo
# borraría lo ocurrido después de él. La recuperación está en docs/operaciones/despliegue.md.
param([Parameter(Mandatory = $true)][string]$Ref, [Parameter(Mandatory = $true)][string]$Commit)
& (Join-Path $PSScriptRoot 'Deploy-Local.ps1') -Ref $Ref -Commit $Commit -Log
exit $LASTEXITCODE
