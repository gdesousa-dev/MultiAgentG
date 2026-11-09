# release-manifest.ps1 - writes, or verifies, the traceability bundle of a
# MultiAgentG release.
#
# Owner decision of 2026-11-07 (P-029, docs/specs/006-workflow-adoption/
# OWNER-DECISIONS-2026-11-07.md, Part 2): no commercial Authenticode
# certificate is bought. MultiAgentG is free and the lack of a commercial
# signature does not block a release, so every release must carry its own
# proof instead: the artifact, its SHA-256, the version, the tag, the exact
# commit, the notes and the instructions a user runs to check what was
# downloaded.
#
# Generate mode (the default) writes, next to the artifact:
#   <artifact>.sha256                GNU-style line, `sha256sum -c` reads it
#   release-<version>.json           machine-readable manifest of the release
#   release-notes-<version>.md       notes plus the verification instructions
# and refuses to write anything when one of the four proven values is missing
# or malformed: an artifact cannot be published without its hash, its version,
# its tag or its commit.
#
# Verify mode (-Verify) is the gate that runs before publishing: it recomputes
# the artifact's hash and fails when the manifest is incomplete or does not
# match the file.
#
# Tested by running, not only by reading (ADR-0064): tests/scripts/
# test_release_manifest.py executes this script on Windows PowerShell 5.1.
#
# Usage:
#   .\scripts\release-manifest.ps1 -Artifact <setup.exe> -Commit <40-hex>
#   .\scripts\release-manifest.ps1 -Verify -Manifest release-6.2.75.json

[CmdletBinding()]
param(
    # Built setup (.exe) the release publishes. Required in generate mode.
    [string] $Artifact,
    # Product version. Default: pyproject.toml's, the repo's single source.
    [string] $Version = "",
    # Release tag. Default: v<version>.
    [string] $Tag = "",
    # Exact commit the artifact was built from (40 hex chars). Required.
    [string] $Commit = "",
    # Free-text release notes. Default: one neutral line.
    [string] $Notes = "",
    # Where the three files are written. Default: the artifact's folder.
    [string] $Output = "",
    # Verify an existing release instead of generating one.
    [switch] $Verify,
    # Manifest to verify (with -Verify).
    [string] $Manifest = ""
)

$ErrorActionPreference = "Stop"
$raiz = Split-Path -Parent $PSScriptRoot

# Markdown fences carry backticks; inside double-quoted strings PowerShell
# treats a backtick as an escape, so the fences are assembled from a char.
$bt = [string][char]0x60
$valla = "$bt$bt$bt"

function Fail([string] $Message) {
    Write-Host "release-manifest: $Message"
    exit 1
}

function Get-VersionOfRepo {
    $pyproject = Join-Path $raiz "pyproject.toml"
    if (-not (Test-Path -LiteralPath $pyproject)) { return "" }
    $linea = Select-String -LiteralPath $pyproject -Pattern '^version = "([^"]+)"' |
        Select-Object -First 1
    if (-not $linea) { return "" }
    return $linea.Matches[0].Groups[1].Value
}

function Get-Sha256([string] $Ruta) {
    return (Get-FileHash -LiteralPath $Ruta -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Test-ReleaseManifest([string] $RutaManifest) {
    if (-not (Test-Path -LiteralPath $RutaManifest)) {
        Fail "manifest not found: $RutaManifest"
    }
    $datos = (Get-Content -LiteralPath $RutaManifest -Raw | ConvertFrom-Json)
    $carpeta = Split-Path -Parent $RutaManifest

    $faltan = @()
    foreach ($campo in @("artifact", "sha256", "version", "tag", "commit")) {
        $valor = $datos.$campo
        if ($null -eq $valor -or "$valor".Trim() -eq "") { $faltan += $campo }
    }
    if ($faltan.Count -gt 0) {
        Fail ("the release lacks " + ($faltan -join ", ") + ": publish it with all of them")
    }

    $artefacto = Join-Path $carpeta ("$($datos.artifact)")
    if (-not (Test-Path -LiteralPath $artefacto)) {
        Fail "the artifact is not beside the manifest: $artefacto"
    }
    $hash = Get-Sha256 $artefacto
    if ($hash -ne "$($datos.sha256)".ToLowerInvariant()) {
        Fail "sha256 mismatch: the manifest says $($datos.sha256), $($datos.artifact) hashes to $hash"
    }

    Write-Host "release-manifest: OK $($datos.artifact)"
    Write-Host "  sha256:  $hash"
    Write-Host "  version: $($datos.version)"
    Write-Host "  tag:     $($datos.tag)"
    Write-Host "  commit:  $($datos.commit)"
}

function Write-ReleaseBundle(
    [string] $RutaArtefacto,
    [string] $Version,
    [string] $Tag,
    [string] $Commit,
    [string] $Notes,
    [string] $Salida
) {
    if (-not (Test-Path -LiteralPath $RutaArtefacto)) {
        Fail "the artifact does not exist, so it has no sha256: $RutaArtefacto"
    }

    if ([string]::IsNullOrWhiteSpace($Version)) { $Version = Get-VersionOfRepo }
    if ([string]::IsNullOrWhiteSpace($Version)) {
        Fail "no version: pyproject.toml does not declare one and -Version was not given"
    }
    if ($Version -notmatch '^\d+\.\d+\.\d+$') {
        Fail "the version '$Version' is not three numbers separated by dots"
    }

    if ([string]::IsNullOrWhiteSpace($Tag)) { $Tag = "v$Version" }
    if ($Tag -notmatch '^v\d') {
        Fail "the tag '$Tag' does not start with v and a number"
    }

    if ([string]::IsNullOrWhiteSpace($Commit)) {
        Fail "no commit: the release must say which commit the artifact comes from"
    }
    if ($Commit -notmatch '^[0-9a-f]{40}$') {
        Fail "the commit '$Commit' is not a complete 40-hex commit id"
    }

    if ([string]::IsNullOrWhiteSpace($Notes)) {
        $Notes = "No additional notes for this release."
    }
    if ([string]::IsNullOrWhiteSpace($Salida)) { $Salida = Split-Path -Parent $RutaArtefacto }
    if (-not (Test-Path -LiteralPath $Salida)) {
        New-Item -ItemType Directory -Path $Salida -Force | Out-Null
    }

    $nombre = Split-Path -Leaf $RutaArtefacto
    $hash = Get-Sha256 $RutaArtefacto
    $checksums = "$nombre.sha256"
    $manifestNombre = "release-$Version.json"
    $notasNombre = "release-notes-$Version.md"

    $manifest = [ordered]@{
        artifact = $nombre
        sha256 = $hash
        version = $Version
        tag = $Tag
        commit = $Commit
        notes = $notasNombre
        checksums = $checksums
        verification = [ordered]@{
            windows_powershell = "Get-FileHash -Algorithm SHA256 $nombre"
            gnu_coreutils = "sha256sum -c $checksums"
        }
    }

    $vallaPw = $valla + "powershell"
    $vallaBash = $valla + "bash"
    $notas = @(
        "# MultiAgentG $Version ($Tag)"
        ""
        "- **Artifact:** $bt$nombre$bt"
        "- **SHA-256:** $bt$hash$bt"
        "- **Version:** $Version"
        "- **Tag:** $Tag"
        "- **Commit:** $Commit"
        ""
        "## Verify before running"
        ""
        "Windows PowerShell (5.1 or 7), in the folder where you saved the file:"
        ""
        $vallaPw
        "Get-FileHash -Algorithm SHA256 $nombre"
        $valla
        ""
        "The printed hash must be exactly $bt$hash$bt. If it is not, the download is"
        "corrupt or tampered with: do not run it. The comparison ignores upper or"
        "lower case."
        ""
        "With Git Bash, WSL or any Linux coreutils, in the same folder:"
        ""
        $vallaBash
        "sha256sum -c $checksums"
        $valla
        ""
        "must answer $bt$nombre${bt}: OK."
        ""
        "The product is not signed with a commercial Authenticode certificate, by owner"
        "decision (2026-11-07, P-029): this check is the proof that what you downloaded"
        "is what was published."
        ""
        "## Notes"
        ""
        $Notes
    ) -join "`n"

    $rutaChecksums = Join-Path $Salida $checksums
    $rutaManifest = Join-Path $Salida $manifestNombre
    $rutaNotas = Join-Path $Salida $notasNombre

    # UTF-8 without BOM: `sha256sum`, json.loads and markdown readers choke on
    # the BOM that PowerShell 5.1's `Set-Content -Encoding utf8` adds.
    $utf8SinBom = New-Object System.Text.UTF8Encoding $false
    [System.IO.File]::WriteAllText($rutaChecksums, "$hash  $nombre`n", $utf8SinBom)
    [System.IO.File]::WriteAllText($rutaManifest, ($manifest | ConvertTo-Json -Depth 4), $utf8SinBom)
    [System.IO.File]::WriteAllText($rutaNotas, ($notas + "`n"), $utf8SinBom)

    Write-Host "release-manifest: artifact $nombre"
    Write-Host "  sha256:     $hash"
    Write-Host "  version:    $Version"
    Write-Host "  tag:        $Tag"
    Write-Host "  commit:     $Commit"
    Write-Host "  checksums:  $rutaChecksums"
    Write-Host "  manifest:   $rutaManifest"
    Write-Host "  notes:      $rutaNotas"
}

if ($Verify) {
    if ([string]::IsNullOrWhiteSpace($Manifest)) {
        Fail "-Verify needs -Manifest <release-<version>.json>"
    }
    Test-ReleaseManifest $Manifest
    exit 0
}

if ([string]::IsNullOrWhiteSpace($Artifact)) {
    Fail "no artifact: give -Artifact <setup.exe> (or -Verify -Manifest <json>)"
}
if (-not (Test-Path -LiteralPath $Artifact)) {
    Fail "the artifact does not exist, so it has no sha256: $Artifact"
}
$artefactoCompleto = (Resolve-Path -LiteralPath $Artifact).ProviderPath
Write-ReleaseBundle $artefactoCompleto $Version $Tag $Commit $Notes $Output
