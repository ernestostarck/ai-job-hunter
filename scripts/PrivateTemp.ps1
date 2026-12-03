# G-F.3: directorios temporales privados (los dot-sourcea BackupCrypto.ps1; también Compose-Local.ps1).
#
# Problema: la ACL de %TEMP% no garantiza acceso exclusivo del usuario (puede conceder permisos a otras cuentas o grupos
# locales, por ejemplo los que crean herramientas de aislamiento o de desarrollo), y las carpetas creadas allí con
# New-Item heredan esos permisos. Los respaldos, restauraciones y despliegues guardaban ahí volcados sin cifrar o el código a compilar.
#
# Solución (fail closed):
# - New-AjhPrivateDirectory crea cada carpeta con Directory.CreateDirectory(ruta, DirectorySecurity): el descriptor de
#   seguridad (propietario = usuario efectivo, DACL protegida con Control total solo para ese usuario y SYSTEM, heredable
#   a archivos y subcarpetas) se aplica en la misma llamada que crea la carpeta. No hay una ventana con ACL heredadas.
# - Antes de devolver la ruta la valida (ubicación, nombre, sin reparse point, propietario, DACL exacta, herencia a hijos)
#   y escribe un marcador de operación. Si algo falla, borra lo creado y lanza: el llamador no llega a escribir datos.
# - Remove-AjhPrivateDirectory borra sin seguir junctions ni enlaces, solo carpetas propias, y nunca oculta un fallo.
# - Find-AjhTempResidues localiza carpetas de operaciones interrumpidas (proceso terminado) y solo elimina las que
#   puede demostrar como propias; las desconocidas o antiguas se informan y no se tocan.
# - Initialize-DockerCli usa un DOCKER_CONFIG privado por ejecución (la CLI carga plugins desde esa carpeta).
# Administradores no recibe ACE: no es necesario para la operación (las tareas corren como el propio usuario).

$script:AjhSystemSid = New-Object Security.Principal.SecurityIdentifier 'S-1-5-18'
$script:AjhPurposes = @('backup', 'restore', 'restoretest', 'deploy', 'deploytest', 'docker', 'test')
$script:AjhNamePattern = '^ajh-(backup|restore|restoretest|deploy|deploytest|docker|test)-[0-9a-f]{32}$'
$script:AjhPlaintextPurposes = @('backup', 'restore', 'restoretest')          # pueden contener datos sin cifrar
$script:AjhAutoCleanPurposes = @('backup', 'restore', 'restoretest', 'deploy', 'docker')  # deploytest se conserva a propósito
$script:AjhMarker = '.ajh-operacion.json'
$script:AjhFullControl = [int][Security.AccessControl.FileSystemRights]::FullControl
$script:AjhInherit = [Security.AccessControl.InheritanceFlags]'ContainerInherit, ObjectInherit'
$script:AjhDockerConfigCreated = $null
$script:AjhPrivateTempLib = $PSCommandPath

function Get-AjhCurrentUserSid { return [Security.Principal.WindowsIdentity]::GetCurrent().User }

function Test-AjhReparsePoint([string]$Path) {
    $item = New-Object IO.DirectoryInfo $Path
    return ($item.Exists -and (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0))
}

function Get-AjhTempBase {
    # Ubicación autorizada: el %TEMP% del usuario. AJH_PRIVATE_TEMP_BASE (solo pruebas) debe ser a su vez una carpeta
    # privada válida dentro de %TEMP%; cualquier otra cosa se rechaza.
    $base = [IO.Path]::GetFullPath([IO.Path]::GetTempPath()).TrimEnd('\')
    if (-not (Test-Path -LiteralPath $base -PathType Container)) { throw "La carpeta temporal del usuario no existe: $base" }
    if (Test-AjhReparsePoint $base) { throw "La carpeta temporal del usuario es un enlace o junction: $base" }
    if ($env:AJH_PRIVATE_TEMP_BASE) {
        $override = [IO.Path]::GetFullPath($env:AJH_PRIVATE_TEMP_BASE).TrimEnd('\')
        if (-not $override.StartsWith("$base\", [StringComparison]::OrdinalIgnoreCase)) { throw "AJH_PRIVATE_TEMP_BASE debe estar dentro de $base." }
        Assert-AjhPrivateDirectory -Path $override -Base ([IO.Path]::GetDirectoryName($override)) -AnyName
        return $override
    }
    return $base
}

function New-AjhDirectorySecurity([Security.Principal.SecurityIdentifier]$Owner) {
    $security = New-Object Security.AccessControl.DirectorySecurity
    $security.SetOwner($Owner)
    $security.SetAccessRuleProtection($true, $false)   # sin herencia de %TEMP% y sin copiar sus ACE
    foreach ($sid in @($Owner, $script:AjhSystemSid)) {
        $security.AddAccessRule((New-Object Security.AccessControl.FileSystemAccessRule($sid, 'FullControl', $script:AjhInherit, 'None', 'Allow')))
    }
    return $security
}

function Get-AjhAclProblems([string]$Path, [switch]$Inherited) {
    # Problemas de la DACL respecto de lo esperado ($Inherited: hijos que deben heredar exactamente usuario + SYSTEM).
    $user = Get-AjhCurrentUserSid
    $sections = [Security.AccessControl.AccessControlSections]'Owner, Access'
    $acl = if (Test-Path -LiteralPath $Path -PathType Leaf) { [IO.File]::GetAccessControl($Path, $sections) } else { [IO.Directory]::GetAccessControl($Path, $sections) }
    $problems = @()
    $owner = $acl.GetOwner([Security.Principal.SecurityIdentifier])
    if ($owner.Value -ne $user.Value) { $problems += "propietario $($owner.Value) (se esperaba $($user.Value))" }
    $rules = @($acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]))
    if (-not $Inherited -and -not $acl.AreAccessRulesProtected) { $problems += 'la herencia no está deshabilitada' }
    $ids = @($rules | ForEach-Object { $_.IdentityReference.Value } | Sort-Object -Unique)
    $expected = @($user.Value, $script:AjhSystemSid.Value) | Sort-Object
    if ($rules.Count -ne 2 -or (($ids -join ',') -ne ($expected -join ','))) { $problems += "ACE inesperadas: $(($rules | ForEach-Object { "$($_.IdentityReference.Value)/$($_.AccessControlType)/$([int]$_.FileSystemRights)" }) -join ', ')" }
    foreach ($rule in $rules) {
        if ($rule.AccessControlType -ne 'Allow') { $problems += "ACE de denegación para $($rule.IdentityReference.Value)" }
        if (([int]$rule.FileSystemRights -band $script:AjhFullControl) -ne $script:AjhFullControl) { $problems += "$($rule.IdentityReference.Value) no tiene Control total" }
        if ($Inherited -and -not $rule.IsInherited) { $problems += "ACE explícita en un hijo ($($rule.IdentityReference.Value))" }
        if (-not $Inherited) {
            if ($rule.IsInherited) { $problems += "ACE heredada ($($rule.IdentityReference.Value))" }
            if ($rule.InheritanceFlags -ne $script:AjhInherit -or $rule.PropagationFlags -ne 'None') { $problems += "ACE no heredable a hijos ($($rule.IdentityReference.Value))" }
        }
    }
    return $problems
}

function Assert-AjhPrivateDirectory {
    # Lanza si la carpeta no es exactamente una carpeta privada de esta aplicación en la ubicación indicada.
    param([Parameter(Mandatory = $true)][string]$Path, [Parameter(Mandatory = $true)][string]$Base, [switch]$AnyName)
    $full = [IO.Path]::GetFullPath($Path).TrimEnd('\')
    $parent = [IO.Path]::GetDirectoryName($full)
    if (-not [string]::Equals($parent, [IO.Path]::GetFullPath($Base).TrimEnd('\'), [StringComparison]::OrdinalIgnoreCase)) { throw "Ruta temporal fuera de la ubicación autorizada: $full" }
    if (-not $AnyName -and ([IO.Path]::GetFileName($full) -notmatch $script:AjhNamePattern)) { throw "Nombre de carpeta temporal no reconocido: $full" }
    if (-not (Test-Path -LiteralPath $full -PathType Container)) { throw "La carpeta temporal no existe: $full" }
    if (Test-AjhReparsePoint $full) { throw "La carpeta temporal es un enlace o junction (no se sigue): $full" }
    $problems = @(Get-AjhAclProblems $full)
    if ($problems.Count) { throw "La carpeta temporal no está protegida como se esperaba ($full): $($problems -join '; ')" }
}

function Test-AjhChildProtection([string]$Path) {
    # Comprueba que un archivo y una subcarpeta creados dentro heredan exactamente usuario + SYSTEM; luego los borra.
    $probe = Join-Path $Path ('.ajh-sonda-' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $probe | Out-Null
    $file = Join-Path $probe 'archivo'
    [IO.File]::WriteAllBytes($file, [byte[]]@())
    try {
        foreach ($item in @($probe, $file)) {
            $problems = @(Get-AjhAclProblems $item -Inherited)
            if ($problems.Count) { throw "La protección no se hereda a ${item}: $($problems -join '; ')" }
        }
    }
    finally { Remove-Item -LiteralPath $file -Force -ErrorAction SilentlyContinue; Remove-Item -LiteralPath $probe -Force -ErrorAction SilentlyContinue }
}

function New-AjhRandomHex {
    $bytes = New-Object byte[] 16
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create(); $rng.GetBytes($bytes); $rng.Dispose()
    return (-join ($bytes | ForEach-Object { $_.ToString('x2') }))
}

function New-AjhPrivateDirectory {
    # Crea y valida una carpeta temporal privada para una operación. Devuelve la ruta solo si todo se verificó.
    param([Parameter(Mandatory = $true)][ValidateSet('backup', 'restore', 'restoretest', 'deploy', 'deploytest', 'docker', 'test')][string]$Purpose)
    $base = Get-AjhTempBase
    $path = Join-Path $base ("ajh-$Purpose-" + (New-AjhRandomHex))
    if (Test-Path -LiteralPath $path) { throw "La carpeta temporal ya existe (no se reutiliza): $path" }
    $user = Get-AjhCurrentUserSid
    $security = New-AjhDirectorySecurity $user
    try { [IO.Directory]::CreateDirectory($path, $security) | Out-Null }
    catch { throw "No se pudo crear la carpeta temporal privada ${path}: $($_.Exception.Message)" }
    try {
        Assert-AjhPrivateDirectory -Path $path -Base $base
        Test-AjhChildProtection $path
        $process = Get-Process -Id $PID
        $marker = [ordered]@{ aplicacion = 'ai-job-hunter'; proposito = $Purpose; pid = $PID; inicio_proceso = $process.StartTime.ToUniversalTime().ToString('o')
                              creada = (Get-Date).ToUniversalTime().ToString('o'); usuario = $user.Value }
        [IO.File]::WriteAllText((Join-Path $path $script:AjhMarker), ($marker | ConvertTo-Json), (New-Object Text.UTF8Encoding $false))
    }
    catch {
        $reason = $_.Exception.Message
        $cleanup = Remove-AjhPrivateDirectory -Path $path -Base $base -SkipAclCheck
        throw "No se pudo garantizar la protección de la carpeta temporal; la operación se detiene antes de escribir datos. $reason$(if (-not $cleanup.Removed) { " (además quedó $path sin borrar: $($cleanup.Error))" })"
    }
    return $path
}

function Remove-AjhTreeNoFollow([IO.DirectoryInfo]$Directory) {
    # Borrado recursivo que NO entra en junctions ni enlaces simbólicos: borra el enlace, nunca su destino.
    foreach ($entry in $Directory.GetFileSystemInfos()) {
        $isLink = ($entry.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0
        if ($entry -is [IO.DirectoryInfo]) {
            if ($isLink) { [IO.Directory]::Delete($entry.FullName, $false) }
            else { Remove-AjhTreeNoFollow $entry; $entry.Attributes = 'Directory'; $entry.Delete() }
        }
        else { $entry.Attributes = 'Normal'; $entry.Delete() }
    }
}

function Remove-AjhPrivateDirectory {
    # Elimina una carpeta privada de esta aplicación. Nunca lanza: devuelve el resultado e informa los fallos.
    param([Parameter(Mandatory = $true)][string]$Path, [string]$Base, [switch]$SkipAclCheck, [switch]$Quiet)
    $name = [IO.Path]::GetFileName($Path.TrimEnd('\'))
    $purpose = if ($name -match $script:AjhNamePattern) { $Matches[1] } else { '' }
    $result = [pscustomobject]@{ Path = $Path; Removed = $false; Plaintext = ($script:AjhPlaintextPurposes -contains $purpose); Error = $null }
    try {
        if (-not $Base) { $Base = Get-AjhTempBase }
        if (-not (Test-Path -LiteralPath $Path)) { $result.Removed = $true; return $result }
        $full = [IO.Path]::GetFullPath($Path).TrimEnd('\')
        if (-not [string]::Equals([IO.Path]::GetDirectoryName($full), [IO.Path]::GetFullPath($Base).TrimEnd('\'), [StringComparison]::OrdinalIgnoreCase)) { throw "no está en la ubicación autorizada; no se borra" }
        if ($name -notmatch $script:AjhNamePattern) { throw 'el nombre no corresponde a una carpeta de esta aplicación; no se borra' }
        if (Test-AjhReparsePoint $full) { throw 'es un enlace o junction; no se sigue ni se borra' }
        if (-not $SkipAclCheck) { $problems = @(Get-AjhAclProblems $full); if ($problems.Count) { throw "no tiene la protección esperada ($($problems -join '; ')); no se borra" } }
        else {
            $owner = [IO.Directory]::GetAccessControl($full, 'Owner').GetOwner([Security.Principal.SecurityIdentifier]).Value
            if ($owner -ne (Get-AjhCurrentUserSid).Value) { throw "pertenece a $owner; no se borra" }
        }
        $directory = New-Object IO.DirectoryInfo $full
        Remove-AjhTreeNoFollow $directory
        $directory.Delete()
        $result.Removed = -not (Test-Path -LiteralPath $full)
        if (-not $result.Removed) { throw 'la carpeta sigue existiendo' }
    }
    catch { $result.Error = $_.Exception.Message }
    if (-not $result.Removed -and -not $Quiet) {
        Write-Warning ("No se pudo eliminar la carpeta temporal {0}{1}: {2}" -f $Path, $(if ($result.Plaintext) { ' (PUEDE CONTENER DATOS SIN CIFRAR)' } else { '' }), $result.Error)
    }
    return $result
}

function Find-AjhTempResidues {
    # Carpetas de operaciones anteriores que no se borraron (proceso cerrado, equipo apagado...). Con -Remove elimina
    # solo las que puede demostrar como propias e inactivas; todo lo demás se informa y no se toca.
    param([switch]$Remove)
    $base = Get-AjhTempBase
    $report = New-Object System.Collections.Generic.List[object]
    foreach ($dir in @(Get-ChildItem -LiteralPath $base -Directory -Force -ErrorAction SilentlyContinue | Where-Object { $_.Name -like 'ajh-*' })) {
        $entry = [pscustomobject]@{ Path = $dir.FullName; State = ''; Detail = '' }
        $report.Add($entry)
        if ($dir.Name -notmatch $script:AjhNamePattern) {
            $entry.State = 'desconocida'; $entry.Detail = 'nombre de otra aplicación o de una versión anterior (sin protección): no se toca'; continue
        }
        $purpose = $Matches[1]
        if (Test-AjhReparsePoint $dir.FullName) { $entry.State = 'enlace'; $entry.Detail = 'junction o enlace: no se sigue ni se borra'; continue }
        try { $problems = @(Get-AjhAclProblems $dir.FullName) } catch { $problems = @("no se pudo leer la ACL: $($_.Exception.Message)") }
        if ($problems.Count) { $entry.State = 'no-verificable'; $entry.Detail = "no tiene la protección esperada: $($problems -join '; ')"; continue }
        $markerPath = Join-Path $dir.FullName $script:AjhMarker
        $active = $false
        if (Test-Path -LiteralPath $markerPath -PathType Leaf) {
            try {
                $marker = Get-Content -Raw -Encoding UTF8 -LiteralPath $markerPath | ConvertFrom-Json
                $process = Get-Process -Id ([int]$marker.pid) -ErrorAction SilentlyContinue
                if ($process -and $process.StartTime.ToUniversalTime().ToString('o') -eq $marker.inicio_proceso) { $active = $true }
            }
            catch { $entry.State = 'no-verificable'; $entry.Detail = 'marcador ilegible'; continue }
        }
        elseif ($dir.CreationTimeUtc -gt (Get-Date).ToUniversalTime().AddMinutes(-5)) { $active = $true }   # recién creada: puede estar validándose
        if ($active) { $entry.State = 'activa'; $entry.Detail = 'pertenece a una operación en curso'; continue }
        if ($script:AjhAutoCleanPurposes -notcontains $purpose) { $entry.State = 'conservada'; $entry.Detail = "propósito '$purpose': se conserva a propósito"; continue }
        if (-not $Remove) { $entry.State = 'residuo'; $entry.Detail = "operación terminada sin limpieza$(if ($script:AjhPlaintextPurposes -contains $purpose) { ' (puede contener datos sin cifrar)' })"; continue }
        $result = Remove-AjhPrivateDirectory -Path $dir.FullName -Base $base -Quiet
        if ($result.Removed) { $entry.State = 'eliminada'; $entry.Detail = 'residuo propio de una operación terminada' }
        else { $entry.State = 'residuo'; $entry.Detail = "no se pudo eliminar$(if ($result.Plaintext) { ' (PUEDE CONTENER DATOS SIN CIFRAR)' }): $($result.Error)" }
    }
    return $report
}

function Invoke-AjhResidueSweep {
    # Barrido previo a una operación sensible: elimina residuos propios y advierte de lo que no puede tocar.
    try {
        $found = @(Find-AjhTempResidues -Remove)
        $removed = @($found | Where-Object State -eq 'eliminada').Count
        if ($removed) { Write-Host "Temporales: se eliminaron $removed residuo(s) de operaciones anteriores interrumpidas." }
        foreach ($entry in @($found | Where-Object { $_.State -in @('residuo', 'no-verificable', 'enlace') })) { Write-Warning "Temporal no eliminado: $($entry.Path) — $($entry.Detail)" }
    }
    catch { Write-Warning "No se pudo revisar la carpeta temporal en busca de residuos: $($_.Exception.Message)" }
}

function Use-AjhPrivateDirectory {
    # Ejecuta $Action con una carpeta privada y la elimina siempre al terminar (éxito, excepción o fallo de un proceso).
    param([Parameter(Mandatory = $true)][string]$Purpose, [Parameter(Mandatory = $true)][scriptblock]$Action)
    $path = New-AjhPrivateDirectory -Purpose $Purpose
    $failure = $null
    try { & $Action $path }
    catch { $failure = $_ }
    $cleanup = Remove-AjhPrivateDirectory -Path $path
    if ($failure) { throw $failure }          # el error original prevalece; la limpieza fallida ya se advirtió
    if (-not $cleanup.Removed) { throw "Limpieza incompleta de ${path}: $($cleanup.Error)" }
}

function Initialize-AjhDockerConfig {
    # DOCKER_CONFIG privado: la CLI de Docker carga plugins y configuración desde esa carpeta, así que no puede estar en
    # una ubicación que otras cuentas puedan escribir. Se reutiliza si ya es una carpeta privada válida (procesos hijos).
    if ($env:DOCKER_CONFIG) {
        try { Assert-AjhPrivateDirectory -Path $env:DOCKER_CONFIG -Base (Get-AjhTempBase); return } catch { }
    }
    $env:DOCKER_CONFIG = New-AjhPrivateDirectory -Purpose 'docker'
    $script:AjhDockerConfigCreated = $env:DOCKER_CONFIG
    # Mejor esfuerzo para los scripts que no llaman a Remove-AjhDockerConfig: borrarla al cerrar PowerShell. Si el proceso
    # muere de forma abrupta, la recoge el barrido de residuos de la siguiente operación (propósito «docker»).
    try {
        $null = Register-EngineEvent -SourceIdentifier PowerShell.Exiting -MessageData @{ Dir = $env:DOCKER_CONFIG; Lib = $script:AjhPrivateTempLib } -Action {
            try { . $Event.MessageData.Lib; $null = Remove-AjhPrivateDirectory -Path $Event.MessageData.Dir -Quiet } catch { }
        }
    }
    catch { }
}

function Remove-AjhDockerConfig {
    # Solo quien creó el DOCKER_CONFIG privado lo elimina (los procesos hijos lo reutilizan).
    if ($script:AjhDockerConfigCreated) {
        $null = Remove-AjhPrivateDirectory -Path $script:AjhDockerConfigCreated
        if ($env:DOCKER_CONFIG -eq $script:AjhDockerConfigCreated) { Remove-Item Env:DOCKER_CONFIG -ErrorAction SilentlyContinue }
        $script:AjhDockerConfigCreated = $null
    }
}
