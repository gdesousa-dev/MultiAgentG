# Runs the Python checks of the CI on this machine and applies the repairs that the
# tools can make. ci.sh does the same from a POSIX shell; -Help explains the use.
#
# For PowerShell 7 and Windows PowerShell 5.1. ASCII only: 5.1 reads this file in the
# code page of the machine.

# There is no param block: PowerShell answers a bad call of its own with a stack and a source
# position, so the words are read here, from $args.

# The caller's preferences reach this script, and a code other than 0 is no exception here.
$ErrorActionPreference = 'Continue'
$PSNativeCommandUseErrorActionPreference = $false

$forbidden = '# type: ignore|# ty: ignore|from __future__ import annotations'

$checks = [ordered]@{
    'suppressions' = @('git', 'grep', '--untracked', '-nE', $forbidden, '--', '*.py', ':(exclude)vendor')
    'ruff-format'  = @('uv', 'run', 'ruff', 'format')
    'ruff-check'   = @('uv', 'run', 'ruff', 'check', '--fix')
    'ty'           = @('uv', 'run', 'ty', 'check')
    'pytest'       = @('uv', 'run', 'pytest', '-v', '--tb=short')
}

$usage = @'
Usage: ci.ps1 [-Only ID[,ID...]] [-Skip ID[,ID...]] [-DryRun] [-Help]

Checks, in the order in which they run:
  suppressions  no comment or import that hides a typing problem (ADR-0008)
  ruff-format   formats the code; it rewrites files
  ruff-check    lints the code; it repairs what it can
  ty            types
  pytest        tests

Options:
  -Only ID[,ID...]  run only these checks; separate several with commas
  -Skip ID[,ID...]  leave these checks out, even if -Only names them
  -DryRun           print the commands without running them
  -Help             print this text

The run stops at the first check that fails and exits with its code.
The canvas and dependencias gates of the CI are not here: see CLAUDE.md.
'@

function Write-Complaint([string] $Message) {
    [Console]::Error.WriteLine("ci.ps1: $Message")
}

# A comma list is an array when it is typed at a prompt and one string with -File.
function Split-IdList([string[]] $Value) {
    foreach ($part in $Value) {
        foreach ($id in $part.Split(',')) { $id.Trim() }
    }
}

function Format-Command([string[]] $Words) {
    $quoted = foreach ($word in $Words) {
        if ($word -cmatch '^[A-Za-z0-9_./:=+-]+$') { $word }
        else { "'" + $word.Replace("'", "''") + "'" }
    }
    '+ ' + ($quoted -join ' ')
}

function Find-Program([string] $Name) {
    Get-Command $Name -CommandType Application -ErrorAction SilentlyContinue |
        Select-Object -First 1
}

$Only = $null
$Skip = $null
$DryRun = $false
$Help = $false
for ($i = 0; $i -lt $args.Count; $i++) {
    # Option names do not mind case, and may carry the colon of -Name:value.
    $option = "$($args[$i])".TrimEnd(':')
    if ($option -eq '-DryRun') { $DryRun = $true }
    elseif ($option -eq '-Help') { $Help = $true }
    elseif ($option -eq '-Only' -or $option -eq '-Skip') {
        $name = $option.Substring(1)
        if ($null -ne (Get-Variable -Name $name -ValueOnly)) {
            Write-Complaint "$option is given twice; separate several ids with commas"
            exit 2
        }
        if ($i + 1 -ge $args.Count -or "$($args[$i + 1])".StartsWith('-')) {
            Write-Complaint "$option needs the id of a check"
            exit 2
        }
        $i++
        Set-Variable -Name $name -Value @($args[$i])
    }
    else {
        Write-Complaint "unknown option '$($args[$i])'"
        [Console]::Error.WriteLine($usage)
        exit 2
    }
}
if ($Help) {
    $usage
    exit 0
}

$wanted = @($checks.Keys)
$unwanted = @()
if ($null -ne $Only) { $wanted = @(Split-IdList $Only) }
if ($null -ne $Skip) { $unwanted = @(Split-IdList $Skip) }
foreach ($id in $wanted + $unwanted) {
    if (@($checks.Keys) -cnotcontains $id) {
        Write-Complaint "unknown check '$id'; use one of: $(@($checks.Keys) -join ', ')"
        exit 2
    }
}
$plan = @($checks.Keys | Where-Object { $wanted -ccontains $_ -and $unwanted -cnotcontains $_ })
if ($plan.Count -eq 0) {
    Write-Complaint 'the options leave no check to run'
    exit 2
}

$programs = @{}
if (-not $DryRun) {
    $programs['git'] = Find-Program 'git'
    $programs['uv'] = Find-Program 'uv'
    if (-not $programs['uv'] -and @($plan -cne 'suppressions').Count -gt 0) {
        Write-Complaint 'uv is not on PATH; install it from https://docs.astral.sh/uv/getting-started/installation/'
        exit 1
    }
    if (-not $programs['git'] -and $plan -ccontains 'suppressions') {
        Write-Complaint 'git is not on PATH, and the suppressions check needs it'
        exit 1
    }
}

Push-Location -LiteralPath (Split-Path -LiteralPath $PSScriptRoot)
try {
    foreach ($id in $plan) {
        "== $id"
        Format-Command $checks[$id]
        if ($DryRun) { continue }

        $name, $arguments = $checks[$id]
        $program = $programs[$name].Source
        # The output is left alone, so the tool writes straight to the caller's streams.
        try { & $program @arguments }
        catch {
            # It did not start, so $LASTEXITCODE belongs to an earlier command.
            Write-Complaint "$name could not start: $($_.Exception.Message)"
            exit 1
        }
        $code = $LASTEXITCODE

        if ($id -ceq 'suppressions') {
            if ($code -eq 1) { continue } # git grep says 1 when nothing matches.
            if ($code -eq 0) {
                Write-Complaint 'fix the type or the import on those lines instead of silencing it'
                exit 1
            }
        }
        if ($code -ne 0) {
            Write-Complaint "$id failed (code $code)"
            exit $code
        }
    }
}
finally {
    Pop-Location
}

if ($DryRun) { 'Dry run: nothing was launched.' }
else { "These checks passed: $($plan -join ', ')" }
exit 0
