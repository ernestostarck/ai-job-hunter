# G-F.3: pruebas del mecanismo de carpetas temporales privadas (scripts/PrivateTemp.ps1).
#   ./scripts/Test-PrivateTemp.ps1
# No usa Docker ni toca producción. Trabaja dentro de una base de prueba privada (ajh-test-*) que elimina al terminar;
# el único elemento creado fuera de ella es la carpeta de control (creada a la manera antigua) para demostrar que la
# prueba detecta la exposición, y se borra en el acto.
# Acceso efectivo: API AuthZ de Windows. Las identidades ajenas se obtienen en tiempo de ejecución, nunca de SID fijos:
#  - las demás cuentas locales del equipo, evaluadas con sus grupos;
#  - cada SID con permisos en la carpeta temporal del usuario (salvo el usuario, SYSTEM y los SID de propietario) y los
#    SID genéricos de Windows, modelados como el token del usuario restringido por ese SID (no es una ejecución real
#    con esa identidad).
# Una comprobación que no se puede hacer en este equipo (por ejemplo, no hay otras cuentas locales) queda OMITIDA, nunca OK.
param([switch]$SkipScripts)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'PrivateTemp.ps1')
$results = New-Object System.Collections.Generic.List[object]
function Add-Result([string]$Group, [string]$Name, [string]$State, [string]$Detail) {
    $results.Add([pscustomobject]@{ Grupo = $Group; Prueba = $Name; Resultado = $State; Detalle = $Detail })
    Write-Host ("  [{0}] {1}: {2}{3}" -f $State, $Group, $Name, $(if ($Detail) { " — $Detail" } else { '' }))
}
function Check([string]$Group, [string]$Name, [bool]$Ok, [string]$Detail = '') { Add-Result $Group $Name $(if ($Ok) { 'OK' } else { 'FALLA' }) $Detail }
function Skip([string]$Group, [string]$Name, [string]$Reason) { Add-Result $Group $Name 'OMITIDA' $Reason }
function Throws([scriptblock]$Block) { try { & $Block; return $null } catch { return $_.Exception.Message } }

# ---------------------------------------------------------------- AuthZ (acceso efectivo)
if (-not ('AjhTempAuthz' -as [type])) {
Add-Type -TypeDefinition @'
using System; using System.Runtime.InteropServices; using System.ComponentModel;
public static class AjhTempAuthz {
  [StructLayout(LayoutKind.Sequential)] struct LUID { public uint Low; public int High; }
  [StructLayout(LayoutKind.Sequential)] struct REQ { public uint DesiredAccess; public IntPtr Self; public IntPtr Types; public uint TypesLen; public IntPtr Opt; }
  [StructLayout(LayoutKind.Sequential)] struct REPLY { public uint Len; public IntPtr Granted; public IntPtr Sacl; public IntPtr Error; }
  [StructLayout(LayoutKind.Sequential)] struct SID_AND_ATTRIBUTES { public IntPtr Sid; public uint Attributes; }
  [DllImport("authz.dll", SetLastError=true)] static extern bool AuthzInitializeResourceManager(uint f, IntPtr a, IntPtr b, IntPtr c, string n, out IntPtr rm);
  [DllImport("authz.dll", SetLastError=true)] static extern bool AuthzInitializeContextFromSid(uint f, byte[] sid, IntPtr rm, IntPtr exp, LUID id, IntPtr dyn, out IntPtr ctx);
  [DllImport("authz.dll", SetLastError=true)] static extern bool AuthzAddSidsToContext(IntPtr ctx, IntPtr sids, uint n, SID_AND_ATTRIBUTES[] rsids, uint rn, out IntPtr newCtx);
  [DllImport("authz.dll", SetLastError=true)] static extern bool AuthzAccessCheck(uint f, IntPtr ctx, ref REQ req, IntPtr audit, byte[] sd, IntPtr[] o, uint on, ref REPLY rep, IntPtr res);
  [DllImport("authz.dll")] static extern bool AuthzFreeContext(IntPtr c);
  [DllImport("authz.dll")] static extern bool AuthzFreeResourceManager(IntPtr r);
  public static uint Check(byte[] userSid, byte[] restrictedSid, byte[] sd) {
    IntPtr rm, ctx, rctx = IntPtr.Zero, rsidPtr = IntPtr.Zero;
    if (!AuthzInitializeResourceManager(1, IntPtr.Zero, IntPtr.Zero, IntPtr.Zero, null, out rm)) throw new Win32Exception();
    try {
      if (!AuthzInitializeContextFromSid(0, userSid, rm, IntPtr.Zero, new LUID(), IntPtr.Zero, out ctx)) throw new Win32Exception();
      try {
        IntPtr use = ctx;
        if (restrictedSid != null) {
          rsidPtr = Marshal.AllocHGlobal(restrictedSid.Length); Marshal.Copy(restrictedSid, 0, rsidPtr, restrictedSid.Length);
          var arr = new SID_AND_ATTRIBUTES[] { new SID_AND_ATTRIBUTES { Sid = rsidPtr, Attributes = 7 } };
          if (!AuthzAddSidsToContext(ctx, IntPtr.Zero, 0, arr, 1, out rctx)) throw new Win32Exception();
          use = rctx;
        }
        var req = new REQ { DesiredAccess = 0x02000000 };
        IntPtr g = Marshal.AllocHGlobal(4), e = Marshal.AllocHGlobal(4);
        try {
          var rep = new REPLY { Len = 1, Granted = g, Error = e };
          if (!AuthzAccessCheck(0, use, ref req, IntPtr.Zero, sd, null, 0, ref rep, IntPtr.Zero)) throw new Win32Exception();
          return (uint)Marshal.ReadInt32(g);
        } finally { Marshal.FreeHGlobal(g); Marshal.FreeHGlobal(e); }
      } finally { if (rctx != IntPtr.Zero) AuthzFreeContext(rctx); AuthzFreeContext(ctx); if (rsidPtr != IntPtr.Zero) Marshal.FreeHGlobal(rsidPtr); }
    } finally { AuthzFreeResourceManager(rm); }
  }
}
'@
}
function SidBytes([string]$s) { $o = New-Object Security.Principal.SecurityIdentifier $s; $b = New-Object byte[] $o.BinaryLength; $o.GetBinaryForm($b, 0); return ,$b }
$user = (Get-AjhCurrentUserSid).Value
# SID genéricos de Windows (iguales en cualquier equipo): Everyone, Authenticated Users, Users y Administradores.
$wellKnownSids = @('S-1-1-0', 'S-1-5-11', 'S-1-5-32-545', 'S-1-5-32-544')
# Demás cuentas locales ($null si este equipo no permite enumerarlas).
$localAccounts = $null
try { $localAccounts = @(Get-LocalUser -ErrorAction Stop | ForEach-Object { $_.SID.Value }) }
catch { try { $localAccounts = @(Get-CimInstance Win32_UserAccount -Filter 'LocalAccount=True' -ErrorAction Stop | ForEach-Object { $_.SID }) } catch { $localAccounts = $null } }
if ($null -ne $localAccounts) { $localAccounts = @($localAccounts | Where-Object { $_ -and $_ -ne $user } | Sort-Object -Unique) }
# SID con permisos en la carpeta temporal del usuario: es el acceso que heredaría una carpeta creada sin protección.
$tempSids = @([IO.Directory]::GetAccessControl([IO.Path]::GetTempPath()).GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]) |
    ForEach-Object { $_.IdentityReference.Value } | Where-Object { @($user, 'S-1-5-18', 'S-1-3-0', 'S-1-3-4') -notcontains $_ })
$restrictedSids = @($wellKnownSids + $tempSids | Sort-Object -Unique)
$foreignSids = @($restrictedSids + @($localAccounts | Where-Object { $_ }) | Sort-Object -Unique)
function Get-Access([string]$Path, [string]$Sid, [string]$Restricted) {
    $sections = [Security.AccessControl.AccessControlSections]'Owner, Group, Access'
    $acl = if (Test-Path -LiteralPath $Path -PathType Leaf) { [IO.File]::GetAccessControl($Path, $sections) } else { [IO.Directory]::GetAccessControl($Path, $sections) }
    $rs = if ($Restricted) { SidBytes $Restricted } else { $null }
    return [AjhTempAuthz]::Check((SidBytes $Sid), $rs, $acl.GetSecurityDescriptorBinaryForm())
}
function Short([string]$Sid) {   # en la salida, las cuentas del equipo o del dominio se muestran sin el identificador del equipo
    if ((New-Object Security.Principal.SecurityIdentifier $Sid).AccountDomainSid) { '…' + $Sid.Split('-')[-1] } else { $Sid }
}
# Devuelve los accesos ajenos encontrados y las identidades que AuthZ no pudo evaluar (estas nunca cuentan como OK).
function Test-NoForeignAccess([string]$Path, [switch]$Accounts, [switch]$Restricted) {
    $out = [pscustomobject]@{ Denied = @(); Unverifiable = @() }
    if ($Accounts) { foreach ($sid in @($localAccounts | Where-Object { $_ })) {
        try { $m = Get-Access $Path $sid $null; if ($m) { $out.Denied += ('{0}=0x{1:x}' -f (Short $sid), $m) } } catch { $out.Unverifiable += (Short $sid) } } }
    if ($Restricted) { foreach ($sid in $restrictedSids) {
        try { $m = Get-Access $Path $user $sid; if ($m) { $out.Denied += ('restringido {0}=0x{1:x}' -f (Short $sid), $m) } } catch { $out.Unverifiable += ('restringido ' + (Short $sid)) } } }
    return $out
}

$testBase = $null
try {
    # ---------------------------------------------------------------- control negativo (forma antigua)
    Write-Host 'Control: carpeta creada como antes (New-Item en %TEMP%)...'
    $control = Join-Path ([IO.Path]::GetTempPath()) ('ajh-control-' + (New-AjhRandomHex))
    New-Item -ItemType Directory -Path $control | Out-Null
    try {
        $inheritedForeign = @([IO.Directory]::GetAccessControl($control).GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]) |
            ForEach-Object { $_.IdentityReference.Value } | Where-Object { $foreignSids -contains $_ } | Sort-Object -Unique)
        $exposure = Test-NoForeignAccess $control -Accounts -Restricted
        $name = 'Una carpeta creada a la manera antigua hereda acceso ajeno (la prueba detecta la exposición)'
        $detail = "ACE ajenas heredadas: $($inheritedForeign.Count); acceso efectivo ajeno: $(if ($exposure.Denied) { $exposure.Denied -join ', ' } else { 'ninguno' })"
        if ($exposure.Denied.Count -gt 0) { Check 'control' $name $true $detail }
        else { Skip 'control' $name "en este equipo ninguna identidad ajena tiene acceso a %TEMP%, así que no hay exposición que demostrar ($detail)" }
    }
    finally { Remove-Item -LiteralPath $control -Recurse -Force }

    # ---------------------------------------------------------------- base de prueba aislada
    $testBase = New-AjhPrivateDirectory -Purpose 'test'
    $env:AJH_PRIVATE_TEMP_BASE = $testBase
    Write-Host "Base de prueba: $testBase"

    # ---------------------------------------------------------------- F.1 creación segura
    Write-Host 'F.1 Creación segura:'
    $dir = New-AjhPrivateDirectory -Purpose 'backup'
    Check 'F.1' 'Se crea dentro de la base autorizada con nombre aleatorio' (([IO.Path]::GetDirectoryName($dir) -eq $testBase) -and ((Split-Path $dir -Leaf) -match $script:AjhNamePattern)) (Split-Path $dir -Leaf)
    $acl = [IO.Directory]::GetAccessControl($dir)
    $rules = @($acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]))
    Check 'F.1' 'DACL protegida (sin herencia de %TEMP%)' $acl.AreAccessRulesProtected ''
    Check 'F.1' 'Propietario = usuario efectivo' ($acl.GetOwner([Security.Principal.SecurityIdentifier]).Value -eq $user) $user
    Check 'F.1' 'Exactamente 2 ACE explícitas: usuario y SYSTEM con Control total, heredables' ((@(Get-AjhAclProblems $dir).Count -eq 0) -and $rules.Count -eq 2) (($rules | ForEach-Object { "$($_.IdentityReference.Value):$($_.FileSystemRights):$($_.InheritanceFlags)" }) -join ' ; ')
    Check 'F.1' "Sin ACE para identidades ajenas ($($foreignSids.Count): otras cuentas locales, SID con acceso a %TEMP%, Users, Authenticated Users, Everyone, Administradores)" (@($rules | Where-Object { $foreignSids -contains $_.IdentityReference.Value }).Count -eq 0) ''
    New-Item -ItemType Directory -Path (Join-Path $dir 'sub\sub2') | Out-Null
    [IO.File]::WriteAllText((Join-Path $dir 'sub\sub2\volcado.dump'), 'datos sintéticos')
    [IO.File]::WriteAllText((Join-Path $dir 'archivo.bin'), 'datos sintéticos')
    $childProblems = @(foreach ($c in @('sub', 'sub\sub2', 'sub\sub2\volcado.dump', 'archivo.bin')) { Get-AjhAclProblems (Join-Path $dir $c) -Inherited | ForEach-Object { "${c}: $_" } })
    Check 'F.1' 'Archivos y subcarpetas heredan solo usuario + SYSTEM' ($childProblems.Count -eq 0) ($childProblems -join '; ')
    $userAccess = Get-Access $dir $user $null; $systemAccess = Get-Access $dir 'S-1-5-18' $null
    Check 'F.5' 'AuthZ: usuario y SYSTEM con Control total' ($userAccess -eq 0x1f01ff -and $systemAccess -eq 0x1f01ff) ('usuario=0x{0:x} SYSTEM=0x{1:x}' -f $userAccess, $systemAccess)
    $paths = @($dir, (Join-Path $dir 'sub\sub2\volcado.dump'))
    $name = 'AuthZ: sin acceso para las demás cuentas locales (con sus grupos)'
    if ($null -eq $localAccounts) { Skip 'F.5' $name 'este equipo no permite enumerar las cuentas locales' }
    elseif ($localAccounts.Count -eq 0) { Skip 'F.5' $name 'no hay otras cuentas locales' }
    else {
        $res = @($paths | ForEach-Object { Test-NoForeignAccess $_ -Accounts })
        $denied = @($res | ForEach-Object { $_.Denied }); $unver = @($res | ForEach-Object { $_.Unverifiable })
        Check 'F.5' "$name — $($localAccounts.Count) cuentas" ($denied.Count -eq 0 -and $unver.Count -eq 0) (@($denied + @($unver | ForEach-Object { "no verificable: $_" })) -join ', ')
    }
    $res = @($paths | ForEach-Object { Test-NoForeignAccess $_ -Restricted })
    $denied = @($res | ForEach-Object { $_.Denied }); $unver = @($res | ForEach-Object { $_.Unverifiable })
    Check 'F.5' "AuthZ: sin acceso con el token restringido por cada SID ajeno ($($restrictedSids.Count): genéricos y con acceso a %TEMP%)" ($denied.Count -eq 0 -and $unver.Count -eq 0) (@($denied + @($unver | ForEach-Object { "no verificable: $_" })) -join ', ')
    $marker = Get-Content -Raw -Encoding UTF8 (Join-Path $dir $script:AjhMarker) | ConvertFrom-Json
    Check 'F.1' 'Marcador de operación (propósito, PID, inicio del proceso), sin datos sensibles' ($marker.proposito -eq 'backup' -and [int]$marker.pid -eq $PID) "propósito=$($marker.proposito) pid=$($marker.pid)"
    $r = Remove-AjhPrivateDirectory -Path $dir
    Check 'F.3' 'Eliminación completa de una carpeta con subcarpetas y archivos' ($r.Removed -and -not (Test-Path $dir)) ''

    # ---------------------------------------------------------------- F.2 fallo cerrado
    Write-Host 'F.2 Fallo cerrado:'
    $countBefore = @(Get-ChildItem -LiteralPath $testBase -Force).Count
    $sensitive = $false
    function New-AjhDirectorySecurity { throw 'fallo simulado al construir el descriptor' }
    $err = Throws { $null = New-AjhPrivateDirectory -Purpose 'backup'; $script:sensitive = $true }
    . (Join-Path $PSScriptRoot 'PrivateTemp.ps1')   # deshace la sustitución de la prueba anterior
    Check 'F.2' 'Error al construir el descriptor: aborta y no crea nada' ($err -and -not $sensitive -and @(Get-ChildItem -LiteralPath $testBase -Force).Count -eq $countBefore) $err

    $env:AJH_PRIVATE_TEMP_BASE = Join-Path $testBase 'no-existe'
    $err = Throws { $null = New-AjhPrivateDirectory -Purpose 'backup'; $script:sensitive = $true }
    $env:AJH_PRIVATE_TEMP_BASE = 'C:\Windows'
    $err2 = Throws { $null = New-AjhPrivateDirectory -Purpose 'backup'; $script:sensitive = $true }
    $env:AJH_PRIVATE_TEMP_BASE = $testBase
    Check 'F.2' 'Error al crear (base inexistente o fuera de %TEMP%): aborta' ($err -and $err2 -and -not $sensitive) "$err | $err2"

    # Propietario no asignable (SYSTEM sin privilegios): Windows rechaza la creación entera (ERROR_INVALID_OWNER).
    $realSecurity = ${function:New-AjhDirectorySecurity}
    function New-AjhDirectorySecurity([Security.Principal.SecurityIdentifier]$Owner) { & $realSecurity (New-Object Security.Principal.SecurityIdentifier 'S-1-5-18') }
    $err = Throws { $null = New-AjhPrivateDirectory -Purpose 'backup'; $script:sensitive = $true }
    . (Join-Path $PSScriptRoot 'PrivateTemp.ps1')   # deshace la sustitución de la prueba anterior
    Check 'F.2' 'Error al establecer el propietario (SID no asignable): la creación falla entera y no queda carpeta' ($err -match 'No se pudo crear' -and -not $sensitive -and @(Get-ChildItem -LiteralPath $testBase -Force).Count -eq $countBefore) $err

    # Validación posterior del propietario: si el usuario efectivo no coincide con el propietario, se aborta.
    function Get-AjhCurrentUserSid { return (New-Object Security.Principal.SecurityIdentifier 'S-1-5-18') }
    $err = Throws { $null = New-AjhPrivateDirectory -Purpose 'backup'; $script:sensitive = $true }
    . (Join-Path $PSScriptRoot 'PrivateTemp.ps1')
    Check 'F.2' 'Propietario distinto del usuario efectivo: la validación aborta' ($err -match 'propietario' -and -not $sensitive -and @(Get-ChildItem -LiteralPath $testBase -Force).Count -eq $countBefore) $err

    function New-AjhDirectorySecurity([Security.Principal.SecurityIdentifier]$Owner) {
        $s = New-Object Security.AccessControl.DirectorySecurity; $s.SetOwner($Owner); $s.SetAccessRuleProtection($true, $false)
        foreach ($sid in @($Owner, $script:AjhSystemSid, (New-Object Security.Principal.SecurityIdentifier 'S-1-5-32-545'))) {
            $s.AddAccessRule((New-Object Security.AccessControl.FileSystemAccessRule($sid, 'FullControl', $script:AjhInherit, 'None', 'Allow'))) }
        return $s
    }
    $err = Throws { $null = New-AjhPrivateDirectory -Purpose 'backup'; $script:sensitive = $true }
    . (Join-Path $PSScriptRoot 'PrivateTemp.ps1')   # deshace la sustitución de la prueba anterior
    Check 'F.2' 'DACL con una ACE de más (Users): la validación aborta y borra la carpeta' ($err -and -not $sensitive -and @(Get-ChildItem -LiteralPath $testBase -Force).Count -eq $countBefore) $err

    $dir = New-AjhPrivateDirectory -Purpose 'restore'
    $sec = [IO.Directory]::GetAccessControl($dir)
    $extra = New-Object Security.AccessControl.FileSystemAccessRule((New-Object Security.Principal.SecurityIdentifier 'S-1-5-11'), 'Read', $script:AjhInherit, 'None', 'Allow')
    $sec.AddAccessRule($extra); [IO.Directory]::SetAccessControl($dir, $sec)
    $err = Throws { Assert-AjhPrivateDirectory -Path $dir -Base $testBase }
    $scan = @(Find-AjhTempResidues -Remove | Where-Object Path -eq $dir)
    $r = Remove-AjhPrivateDirectory -Path $dir -Quiet
    Check 'F.2' 'DACL alterada después de crearla (ACE ajena para Authenticated Users): se detecta y no se toca' ($err -and $scan[0].State -eq 'no-verificable' -and -not $r.Removed -and (Test-Path $dir)) "$err"
    $sec = [IO.Directory]::GetAccessControl($dir); $null = $sec.RemoveAccessRule($extra); [IO.Directory]::SetAccessControl($dir, $sec)
    $null = Remove-AjhPrivateDirectory -Path $dir

    $err = Throws { Assert-AjhPrivateDirectory -Path $env:TEMP -Base $testBase }
    $outside = New-Item -ItemType Directory -Path (Join-Path ([IO.Path]::GetTempPath()) ('ajh-backup-' + (New-AjhRandomHex))) -Force
    $r1 = Remove-AjhPrivateDirectory -Path $outside.FullName -Base $testBase -Quiet
    Remove-Item -LiteralPath $outside.FullName -Force
    $odd = New-Item -ItemType Directory -Path (Join-Path $testBase 'otra-carpeta')
    $r2 = Remove-AjhPrivateDirectory -Path $odd.FullName -Quiet
    Check 'F.2' 'Ruta inválida: fuera de la base o con nombre ajeno se rechaza y no se borra' ($err -and -not $r1.Removed -and -not $r2.Removed -and (Test-Path $odd.FullName)) "$($r1.Error) | $($r2.Error)"

    $target = New-AjhPrivateDirectory -Purpose 'deploytest'
    [IO.File]::WriteAllText((Join-Path $target 'centinela.txt'), 'no borrar')
    $link = Join-Path $testBase ('ajh-backup-' + (New-AjhRandomHex))
    New-Item -ItemType Junction -Path $link -Target $target | Out-Null
    $err = Throws { Assert-AjhPrivateDirectory -Path $link -Base $testBase }
    $scan = @(Find-AjhTempResidues -Remove | Where-Object Path -eq $link)
    $r = Remove-AjhPrivateDirectory -Path $link -Quiet
    $holder = New-AjhPrivateDirectory -Purpose 'backup'
    New-Item -ItemType Junction -Path (Join-Path $holder 'enlace') -Target $target | Out-Null
    $r3 = Remove-AjhPrivateDirectory -Path $holder
    Check 'F.2' 'Reparse point: una junction se rechaza, no se sigue al borrar y su destino queda intacto' ($err -and $scan[0].State -eq 'enlace' -and -not $r.Removed -and $r3.Removed -and (Test-Path (Join-Path $target 'centinela.txt'))) $err
    [IO.Directory]::Delete($link, $false)
    $null = Remove-AjhPrivateDirectory -Path $target

    $err = Throws { Use-AjhPrivateDirectory -Purpose 'backup' -Action { param($d) $script:lastDir = $d; [IO.File]::WriteAllText((Join-Path $d 'no\existe\volcado.dump'), 'x') } }
    Check 'F.2' 'Error de escritura: se propaga y la carpeta se elimina' ($err -and -not (Test-Path $script:lastDir)) $err
    $err = Throws { Use-AjhPrivateDirectory -Purpose 'restore' -Action { param($d) $script:lastDir = $d; [IO.File]::WriteAllText((Join-Path $d 'parcial.dump'), 'x'); & cmd.exe /c exit 3; if ($LASTEXITCODE -ne 0) { throw "el proceso hijo terminó con código $LASTEXITCODE" } } }
    Check 'F.2' 'Fallo de un proceso hijo: se propaga y la carpeta (con datos parciales) se elimina' ($err -and -not (Test-Path $script:lastDir)) $err

    # ---------------------------------------------------------------- F.3 limpieza y residuos
    Write-Host 'F.3 Limpieza y residuos:'
    Use-AjhPrivateDirectory -Purpose 'backup' -Action { param($d) $script:lastDir = $d; [IO.File]::WriteAllText((Join-Path $d 'volcado.dump'), 'x') }
    Check 'F.3' 'Limpieza tras éxito' (-not (Test-Path $script:lastDir)) ''
    $dir = New-AjhPrivateDirectory -Purpose 'backup'
    $locked = Join-Path $dir 'volcado.dump'; [IO.File]::WriteAllText($locked, 'x')
    $stream = [IO.File]::Open($locked, 'Open', 'Read', 'None')
    try { $r = Remove-AjhPrivateDirectory -Path $dir -Quiet } finally { $stream.Dispose() }
    Check 'F.3' 'Si el borrado falla se informa la ruta, que puede contener datos sin cifrar, y no se da por eliminada' ((-not $r.Removed) -and $r.Plaintext -and $r.Error -and (Test-Path $dir)) $r.Error
    $r = Remove-AjhPrivateDirectory -Path $dir
    Check 'F.3' 'Al liberarse el archivo, la limpieza se completa' $r.Removed ''

    $stale = New-AjhPrivateDirectory -Purpose 'backup'
    $m = Get-Content -Raw (Join-Path $stale $script:AjhMarker) | ConvertFrom-Json; $m.pid = 999999
    [IO.File]::WriteAllText((Join-Path $stale $script:AjhMarker), ($m | ConvertTo-Json))
    $active = New-AjhPrivateDirectory -Purpose 'restore'
    $kept = New-AjhPrivateDirectory -Purpose 'deploytest'
    $m = Get-Content -Raw (Join-Path $kept $script:AjhMarker) | ConvertFrom-Json; $m.pid = 999999
    [IO.File]::WriteAllText((Join-Path $kept $script:AjhMarker), ($m | ConvertTo-Json))
    $legacy = New-Item -ItemType Directory -Path (Join-Path $testBase 'ajh-backup-20261130-005541-1a2b3c4d')
    $foreign = New-Item -ItemType Directory -Path (Join-Path $testBase ('ajh-backup-' + (New-AjhRandomHex)))   # nombre válido, ACL heredada
    $scan = @(Find-AjhTempResidues -Remove)
    $state = @{}; foreach ($e in $scan) { $state[(Split-Path $e.Path -Leaf)] = $e.State }
    Check 'F.3' 'Residuo propio de una operación terminada: se elimina' ($state[(Split-Path $stale -Leaf)] -eq 'eliminada' -and -not (Test-Path $stale)) ''
    Check 'F.3' 'Operación activa (mismo proceso): no se toca' ($state[(Split-Path $active -Leaf)] -eq 'activa' -and (Test-Path $active)) ''
    Check 'F.3' 'Prueba de despliegue conservada a propósito: no se borra' ($state[(Split-Path $kept -Leaf)] -eq 'conservada' -and (Test-Path $kept)) ''
    Check 'F.3' 'Carpeta antigua o ajena (nombre no reconocido): se informa y no se borra' ($state[$legacy.Name] -eq 'desconocida' -and (Test-Path $legacy.FullName)) ''
    Check 'F.3' 'Carpeta con nombre válido pero sin la protección propia: se informa y no se borra' ($state[$foreign.Name] -eq 'no-verificable' -and (Test-Path $foreign.FullName)) ''
    Check 'F.3' 'Carpetas fuera del patrón (otra-carpeta) no se listan ni se tocan' ((Test-Path $odd.FullName) -and -not ($scan | Where-Object { $_.Path -eq $odd.FullName })) ''
    foreach ($d in @($active, $kept)) { $null = Remove-AjhPrivateDirectory -Path $d }

    # ---------------------------------------------------------------- DOCKER_CONFIG privado
    Write-Host 'DOCKER_CONFIG:'
    $savedConfig = $env:DOCKER_CONFIG; $env:DOCKER_CONFIG = $odd.FullName   # carpeta no privada: no debe reutilizarse
    Initialize-AjhDockerConfig
    $first = $env:DOCKER_CONFIG
    Initialize-AjhDockerConfig
    Check 'docker' 'DOCKER_CONFIG no reutiliza una carpeta no privada; crea una privada y la reutiliza dentro del proceso' (($first -ne $odd.FullName) -and ($env:DOCKER_CONFIG -eq $first) -and (@(Get-AjhAclProblems $first).Count -eq 0)) (Split-Path $first -Leaf)
    Remove-AjhDockerConfig
    Check 'docker' 'Quien lo creó lo elimina al terminar' (-not (Test-Path $first)) ''
    $env:DOCKER_CONFIG = $savedConfig

    # ---------------------------------------------------------------- integración: los scripts abortan antes de generar datos
    if (-not $SkipScripts) {
        Write-Host 'Integración (fallo cerrado en los scripts reales, sin Docker ni producción):'
        $env:AJH_PRIVATE_TEMP_BASE = Join-Path $testBase 'no-existe'
        $dest = Join-Path $testBase 'destino'; New-Item -ItemType Directory -Path $dest | Out-Null
        $dummy = Join-Path $dest 'ai-job-hunter-20990101-000000.ajhbak'; [IO.File]::WriteAllBytes($dummy, [byte[]](1..200))
        $pass = Join-Path $dest 'frase.txt'; [IO.File]::WriteAllText($pass, (New-AjhRandomHex))
        foreach ($case in @(
            @{ Name = 'Backup-Local.ps1'; Args = @('-Project', 'ajh-privtest', '-Destination', $dest, '-PassphraseFile', $pass); Forbidden = 'Volcando|Copiando|Cifrando' },
            @{ Name = 'Restore-Local.ps1'; Args = @('-File', $dummy, '-VerifyOnly', '-Project', 'ajh-privtest', '-PassphraseFile', $pass); Forbidden = 'descifrando|Respaldo íntegro' })) {
            $previous = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
            try { $out = (& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot $case.Name) @($case.Args) 2>&1 | ForEach-Object { "$_" }) -join "`n" }
            finally { $ErrorActionPreference = $previous }
            $code = $LASTEXITCODE
            Check 'F.2' "$($case.Name) con la carpeta privada imposible: termina con error antes de generar datos" ($code -ne 0 -and $out -notmatch $case.Forbidden -and $out -match 'AJH_PRIVATE_TEMP_BASE|temporal' -and @(Get-ChildItem -LiteralPath $dest -Filter '*.ajhbak').Count -eq 1) "código $code; $(($out -split "`n" | Where-Object { $_ -match 'temporal|AJH_PRIVATE' } | Select-Object -First 1))"
        }
        $env:AJH_PRIVATE_TEMP_BASE = $testBase
    }
}
catch { Check 'ejecucion' 'Ejecución del arnés' $false "$($_.Exception.Message) (línea $($_.InvocationInfo.ScriptLineNumber))" }
finally {
    Remove-Item Env:AJH_PRIVATE_TEMP_BASE -ErrorAction SilentlyContinue
    if ($testBase) {
        $r = Remove-AjhPrivateDirectory -Path $testBase
        Check 'limpieza' 'Base de prueba eliminada (incluidas las carpetas ajenas creadas dentro)' $r.Removed $(if ($r.Removed) { '' } else { $r.Error })
    }
    $failed = @($results | Where-Object Resultado -eq 'FALLA').Count
    $skipped = @($results | Where-Object Resultado -eq 'OMITIDA').Count
    Write-Host ''
    Write-Host ("Resultado: {0} de {1} pruebas OK, {2} con FALLA, {3} OMITIDAS." -f @($results | Where-Object Resultado -eq 'OK').Count, $results.Count, $failed, $skipped)
}
exit $(if ($failed) { 1 } else { 0 })
