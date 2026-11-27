<#
.SYNOPSIS
  Lists the Runner.Listener.exe processes of this machine and tells which ones
  belong to one installation: it detects the runner's ghost state (P-107).

.DESCRIPTION
  The ghost state is not one dead Listener: it is several Listener processes
  competing for the same runner session ("A session for this runner already
  exists ..."), which keeps the runner busy on GitHub with no Runner.Worker
  doing any work. Each schtasks /Run /TN mag-runner stacks one more Listener,
  because schtasks /End only terminates the task's own process tree.

  This probe never terminates anything. For every Listener it prints its pid,
  when it started, its executable path and whether that path lives inside the
  installation directory given with -Directorio. Selection is by path, never by
  process name: this PC hosts the runners of several projects, and only the
  ones under -Directorio are this installation's problem.

  Exit codes:
    0  healthy: 0 or 1 Listener of this installation
    1  duplicated: 2 or more Listeners of this installation (ghost state)
    2  undetermined: a Listener whose path cannot be read, so a duplicate of
       this installation cannot be ruled out (or the list cannot be read)

  Its functions are shared with scripts/instalar-runner.ps1, which dot-sources
  this file before registering and leaves exactly one Listener.

.EXAMPLE
  .\scripts\runner-listeners.ps1
.EXAMPLE
  .\scripts\runner-listeners.ps1 -Directorio D:\ci\runners\mag
#>
[CmdletBinding()]
param(
  # Installation directory of this runner: where its Runner.Listener.exe lives.
  [string]$Directorio = 'D:\ci\runners\mag',

  # Injected Listener list instead of querying this machine: for the tests and
  # for inspecting a list taken somewhere else. Nothing real is ever ended.
  [object[]]$Procesos
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

# Every Runner.Listener.exe visible from here. $Procesos injects the list (the
# tests and manual inspection); without it the machine is queried, read-only.
function Get-RunnerListeners {
  param(
    [object[]]$Procesos
  )
  if ($null -ne $Procesos) {
    return @($Procesos)
  }
  try {
    return @(Get-CimInstance Win32_Process -Filter "Name='Runner.Listener.exe'" -ErrorAction SilentlyContinue)
  }
  catch {
    Write-Warning "The Listener processes cannot be listed: $($_.Exception.Message)"
    return @()
  }
}

function ConvertTo-NormalizedPath {
  param(
    [string]$Path
  )
  if ([string]::IsNullOrWhiteSpace($Path)) {
    return ''
  }
  return $Path.Trim().Trim('"').Replace('/', '\').TrimEnd('\')
}

# A path is under a root when it starts with the root plus a separator, so
# D:\ci\runners\mag-other is NOT under D:\ci\runners\mag.
function Test-PathUnder {
  param(
    [string]$Path,
    [string]$Root
  )
  $ruta = ConvertTo-NormalizedPath -Path $Path
  $raiz = ConvertTo-NormalizedPath -Path $Root
  if ($ruta -eq '' -or $raiz -eq '') {
    return $false
  }
  return $ruta.StartsWith($raiz + '\', [System.StringComparison]::OrdinalIgnoreCase)
}

# Which installation a Listener belongs to, decided by its executable path or,
# when that is not readable (a process of another principal), by its command
# line: 'own' when it lives under $Directorio, 'other' for another project's
# runner on this machine, 'unknown' when neither can be read. Never by process
# name (P-107).
function Get-ListenerOrigin {
  param(
    [Parameter(Mandatory = $true)][object]$Proceso,
    [Parameter(Mandatory = $true)][string]$Directorio
  )
  $ruta = $Proceso.ExecutablePath
  if ([string]::IsNullOrWhiteSpace($ruta)) {
    $ruta = $Proceso.CommandLine
  }
  if ([string]::IsNullOrWhiteSpace($ruta)) {
    return 'unknown'
  }
  if (Test-PathUnder -Path $ruta -Root $Directorio) {
    return 'own'
  }
  return 'other'
}

# Leaves exactly one Listener of THIS installation: the oldest (the one holding
# the session) stays and the duplicates are ended, selected by installation
# directory. A Listener of another project's runner is never touched, and one
# whose path cannot be read is reported, not ended. The ones that resist
# (another principal: Access is denied) are reported too, and nothing throws:
# the caller continues and says what is left (P-107).
# -QueHacer reports what it would end and ends nothing.
function Stop-DuplicateListeners {
  [CmdletBinding()]
  param(
    [Parameter(Mandatory = $true)][string]$Directorio,
    [object[]]$Procesos,
    [switch]$QueHacer
  )
  $listeners = @(Get-RunnerListeners -Procesos $Procesos)
  $own = @($listeners | Where-Object { (Get-ListenerOrigin -Proceso $_ -Directorio $Directorio) -eq 'own' })
  $unknown = @($listeners | Where-Object { (Get-ListenerOrigin -Proceso $_ -Directorio $Directorio) -eq 'unknown' })
  $other = @($listeners | Where-Object { (Get-ListenerOrigin -Proceso $_ -Directorio $Directorio) -eq 'other' })
  $resultado = [pscustomobject]@{
    Killed = @()
    Failed = @()
    Kept = $null
    Undetermined = @($unknown | ForEach-Object { $_.ProcessId })
    AnotherInstallation = @($other | ForEach-Object { $_.ProcessId })
  }
  if ($own.Count -le 1) {
    if ($own.Count -eq 1) {
      $resultado.Kept = $own[0].ProcessId
    }
    return $resultado
  }
  # Oldest first (the one that got the session), then by pid as a tie-breaker;
  # the first one stays and the rest are ended one by one.
  $orden = @($own | Sort-Object -Property `
    @{ Expression = { if ($null -eq $_.CreationDate) { [datetime]::MinValue } else { $_.CreationDate } } }, `
    @{ Expression = { $_.ProcessId } })
  $keep = $orden[0]
  $resultado.Kept = $keep.ProcessId
  foreach ($listener in $orden) {
    if ($listener.ProcessId -eq $keep.ProcessId) {
      continue
    }
    if ($QueHacer) {
      $resultado.Killed += $listener.ProcessId
      continue
    }
    try {
      Stop-Process -Id $listener.ProcessId -Force -ErrorAction Stop
      $resultado.Killed += $listener.ProcessId
    }
    catch {
      $resultado.Failed += $listener.ProcessId
    }
  }
  return $resultado
}

# Dot-sourced (by scripts/instalar-runner.ps1, and by the tests) only the
# functions above are needed: the report runs when this script is invoked
# directly. A dot-sourced script sees InvocationName '.'; one run on its own
# sees its path (direct invocation) or the call operator '&'.
if ($MyInvocation.InvocationName -ne '.') {
  $listeners = @(Get-RunnerListeners -Procesos $Procesos)
  $etiquetas = @{
    own    = 'this installation'
    other  = 'another installation'
    unknown = 'unknown (path not readable)'
  }
  Write-Host "Runner.Listener.exe processes on this machine (installation directory: $Directorio):"
  $filas = @($listeners | ForEach-Object {
    $origen = Get-ListenerOrigin -Proceso $_ -Directorio $Directorio
    $ruta = $_.ExecutablePath
    if ([string]::IsNullOrWhiteSpace($ruta)) {
      $ruta = $_.CommandLine
    }
    if ([string]::IsNullOrWhiteSpace($ruta)) {
      $ruta = '<not readable from here>'
    }
    [pscustomobject]@{
      PID = $_.ProcessId
      Started = $_.CreationDate
      Path = $ruta
      Origin = $origen
      Installation = $etiquetas[$origen]
    }
  })
  foreach ($fila in $filas) {
    Write-Host ("  pid {0,-8} started {1,-20} {2,-26} {3}" -f `
      $fila.PID, $fila.Started, $fila.Installation, $fila.Path)
  }
  if ($filas.Count -eq 0) {
    Write-Host "  none: no Runner.Listener.exe is running"
    exit 0
  }
  $own = @($filas | Where-Object Origin -eq 'own')
  $unknown = @($filas | Where-Object Origin -eq 'unknown')
  $otros = $filas.Count - $own.Count - $unknown.Count
  Write-Host "  $($own.Count) of this installation, $otros of another installation, $($unknown.Count) with an unreadable path"
  if ($own.Count -ge 2) {
    Write-Host "GHOST STATE (P-107): $($own.Count) Listeners of this installation compete for one runner session. Leave exactly one."
    exit 1
  }
  if ($unknown.Count -ge 1) {
    Write-Warning "A Listener's path is not readable from here, so a duplicate of this installation cannot be ruled out (P-107)."
    exit 2
  }
  Write-Host "No duplicated Listener of this installation."
  exit 0
}
