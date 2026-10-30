<#
.SYNOPSIS
  This machine's single CI slot: on this PC only one CI runs at a time (owner, 2026-10-27).

.DESCRIPTION
  This PC hosts the self-hosted GitHub Actions runners of several of the owner's
  repos. Each runner takes jobs for its own repo, so without a shared rule several
  CI runs could use the machine at once and flake the timing-sensitive tests.

  The rule: a job takes this machine's single CI slot in its first step and
  releases it in its last one, so any other job queues behind it instead of
  running in parallel. The slot is an exclusive lock file in %LOCALAPPDATA%
  (ci-one-at-a-time.lock), shared by every repo of this machine, holding the
  repo, the run and the job that own it.

  Safety: a lock left behind by a killed job is taken over after 90 minutes, and
  a job that cannot get the slot in 60 minutes fails instead of piling up.

.EXAMPLE
  pwsh scripts/ci-slot.ps1 -Action wait
  pwsh scripts/ci-slot.ps1 -Action release

.NOTES
  Exit codes: 0 on success; 1 if the slot never frees up. Rule: docs/guides/runner.md.
#>
[CmdletBinding()]
param(
  [Parameter(Mandatory = $true)]
  [ValidateSet('wait', 'release')]
  [string]$Action,

  [string]$Path = (Join-Path $env:LOCALAPPDATA 'ci-one-at-a-time.lock'),

  [int]$WaitMinutes = 60,

  [int]$StealAfterMinutes = 90
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

if ($Action -eq 'wait') {
  $deadline = (Get-Date).AddMinutes($WaitMinutes)
  while ($true) {
    try {
      $stream = [System.IO.File]::Open($Path, 'CreateNew', 'ReadWrite', 'None')
      try {
        $text = "$env:GITHUB_REPOSITORY $env:GITHUB_RUN_ID $env:GITHUB_JOB $(Get-Date -Format o)"
        $bytes = [System.Text.Encoding]::UTF8.GetBytes($text)
        $stream.Write($bytes, 0, $bytes.Length)
      }
      finally {
        $stream.Close()
      }
      Write-Host "CI slot taken by $env:GITHUB_REPOSITORY run $env:GITHUB_RUN_ID job $env:GITHUB_JOB"
      exit 0
    }
    catch [System.IO.IOException] {
      if ((Test-Path -LiteralPath $Path) -and
          ((Get-Item -LiteralPath $Path).LastWriteTime -lt (Get-Date).AddMinutes(-$StealAfterMinutes))) {
        Write-Host "the CI slot is stale (over $StealAfterMinutes minutes old): taking it over"
        Remove-Item -LiteralPath $Path -Force
        continue
      }
      if ((Get-Date) -gt $deadline) {
        Write-Error "this machine's single CI slot did not free up in $WaitMinutes minutes"
        exit 1
      }
      Write-Host 'waiting for this machine''s single CI slot'
      Start-Sleep -Seconds 20
    }
  }
}

# release: only the owner of the slot (this repo and this run) removes it.
if (Test-Path -LiteralPath $Path) {
  $content = [System.IO.File]::ReadAllText($Path)
  if ($content -like "*$env:GITHUB_REPOSITORY*$env:GITHUB_RUN_ID*") {
    Remove-Item -LiteralPath $Path -Force
    Write-Host 'CI slot released'
  }
  else {
    Write-Host 'the slot belongs to another run: not released'
  }
}
else {
  Write-Host 'there is no CI slot to release'
}
exit 0
