<#
.SYNOPSIS
    Copy a generated test build into the AoE2 DE local mods directory.

.DESCRIPTION
    Copy-only install for a smoke test:

    * the destination directory must not already exist, so nothing existing can
      be overwritten;
    * every file is copied individually and then verified by size and SHA256;
    * the source build directory is never modified;
    * if the build's in-game Title is already used by another local mod, the
      Title field of the *copy* is set to the new unique name (only with
      -AllowTitleRename) so the mod list is unambiguous. Every other byte of
      every file is left alone, and the change is recorded in the manifest.

.EXAMPLE
    ./install-test-mod.ps1 -Source ..\test-mods\raw-datamod-uplift `
        -DestinationRoot "$env:USERPROFILE\Games\Age of Empires 2 DE\<id>\mods\local" `
        -Name aoe2-uplift_raw-datamod_smoketest_20260926_7fa29fbb `
        -ManifestPath ..\data\out\install-manifest.json -AllowTitleRename
#>

[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Source,
    [Parameter(Mandatory = $true)][string]$DestinationRoot,
    [Parameter(Mandatory = $true)][string]$Name,
    [string]$ManifestPath,
    [switch]$AllowTitleRename
)

$ErrorActionPreference = 'Stop'

function Get-RelativePath([string]$Base, [string]$Full) {
    return $Full.Substring($Base.Length + 1)
}

# Write UTF-8 without a byte order mark: the game's JSON parser is fed these
# files directly, and a BOM would change the first byte of the file.
function Write-TextNoBom([string]$Path, [string]$Text) {
    $encoding = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($Path, $Text, $encoding)
}

$Source = (Resolve-Path -LiteralPath $Source).Path.TrimEnd('\', '/')
$DestinationRoot = (Resolve-Path -LiteralPath $DestinationRoot).Path.TrimEnd('\', '/')

if (-not (Test-Path -LiteralPath (Join-Path $Source 'info.json'))) {
    throw "source does not look like a mod folder (no info.json): $Source"
}
if ((Split-Path -Leaf $DestinationRoot) -ne 'local') {
    throw "destination root is not a 'local' mods directory: $DestinationRoot"
}

$Destination = Join-Path $DestinationRoot $Name
if (Test-Path -LiteralPath $Destination) {
    throw "refusing to continue: destination already exists: $Destination"
}

$sourceFiles = Get-ChildItem -LiteralPath $Source -Recurse -File

Write-Output "source      : $Source"
Write-Output "destination : $Destination"
Write-Output "files       : $($sourceFiles.Count)"

# --- what Title does this build carry, and is it already taken? ------------
$sourceInfo = Get-Content -LiteralPath (Join-Path $Source 'info.json') -Raw |
    ConvertFrom-Json
$sourceTitle = $sourceInfo.Title

$existingTitles = @()
foreach ($sibling in Get-ChildItem -LiteralPath $DestinationRoot -Directory) {
    $info = Join-Path $sibling.FullName 'info.json'
    if (Test-Path -LiteralPath $info) {
        try {
            $parsed = Get-Content -LiteralPath $info -Raw | ConvertFrom-Json
            if ($parsed.Title) { $existingTitles += $parsed.Title }
        } catch {
            Write-Output "note: could not read $info"
        }
    }
}

$titleCollision = $existingTitles -contains $sourceTitle
$titleApplied = $sourceTitle
if ($titleCollision) {
    Write-Output "title collision: '$sourceTitle' is already used by another local mod"
    if ($AllowTitleRename) {
        $titleApplied = $Name
        Write-Output "  the copied info.json will use Title '$titleApplied'"
    } else {
        Write-Output "  leaving it as-is (-AllowTitleRename not given)"
    }
}

# --- copy ----------------------------------------------------------------
New-Item -ItemType Directory -Path $Destination | Out-Null
$copied = @()
foreach ($file in $sourceFiles) {
    $relative = Get-RelativePath $Source $file.FullName
    $target = Join-Path $Destination $relative
    $targetDir = Split-Path -Parent $target
    if (-not (Test-Path -LiteralPath $targetDir)) {
        New-Item -ItemType Directory -Path $targetDir -Force | Out-Null
    }
    if (Test-Path -LiteralPath $target) {
        throw "refusing to overwrite an existing file: $target"
    }
    Copy-Item -LiteralPath $file.FullName -Destination $target
    $copied += [pscustomobject]@{
        relative_path = $relative
        bytes         = $file.Length
        sha256_source = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash
        sha256_installed = (Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash
    }
}

# --- optional Title rewrite, on the copy only ----------------------------
$titleRewritten = $false
if ($titleCollision -and $AllowTitleRename) {
    $infoTarget = Join-Path $Destination 'info.json'
    $info = Get-Content -LiteralPath $infoTarget -Raw | ConvertFrom-Json
    $info.Title = $titleApplied
    Write-TextNoBom $infoTarget (($info | ConvertTo-Json -Depth 4) + "`n")
    $titleRewritten = $true
    # Record what actually landed on disk, not what was copied a moment ago.
    foreach ($entry in $copied) {
        if ($entry.relative_path -eq 'info.json') {
            $entry.bytes = (Get-Item -LiteralPath $infoTarget).Length
            $entry.sha256_installed =
                (Get-FileHash -LiteralPath $infoTarget -Algorithm SHA256).Hash
        }
    }
}

# --- verify --------------------------------------------------------------
$mismatches = @()
foreach ($entry in $copied) {
    $target = Join-Path $Destination $entry.relative_path
    if (-not (Test-Path -LiteralPath $target)) {
        $mismatches += "$($entry.relative_path): missing after copy"
        continue
    }
    $actualBytes = (Get-Item -LiteralPath $target).Length
    $actualHash = (Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash
    if ($entry.relative_path -eq 'info.json' -and $titleRewritten) {
        if ($actualHash -eq $entry.sha256_source) {
            $mismatches += 'info.json: expected the Title rewrite to change it'
        }
        if ($actualHash -ne $entry.sha256_installed -or $actualBytes -ne $entry.bytes) {
            $mismatches += 'info.json: installed hash does not match the manifest'
        }
        $entry | Add-Member -NotePropertyName title_rewritten -NotePropertyValue $true
        continue
    }
    if ($actualBytes -ne $entry.bytes) {
        $mismatches += "$($entry.relative_path): size $actualBytes != $($entry.bytes)"
    } elseif ($actualHash -ne $entry.sha256_installed) {
        $mismatches += "$($entry.relative_path): hash differs"
    }
}

$manifest = [pscustomobject]@{
    installed_at   = (Get-Date).ToString('o')
    mod_name       = $Name
    destination    = $Destination
    source         = $Source
    file_count     = $copied.Count
    total_bytes    = ($copied | Measure-Object -Property bytes -Sum).Sum
    title          = $titleApplied
    title_rewritten = $titleRewritten
    title_collision = $titleCollision
    verified       = ($mismatches.Count -eq 0)
    mismatches     = $mismatches
    files          = $copied
}

if ($ManifestPath) {
    $manifestDir = Split-Path -Parent $ManifestPath
    if ($manifestDir -and -not (Test-Path -LiteralPath $manifestDir)) {
        New-Item -ItemType Directory -Path $manifestDir -Force | Out-Null
    }
    Write-TextNoBom $ManifestPath (($manifest | ConvertTo-Json -Depth 5) + "`n")
    Write-Output "manifest    : $ManifestPath"
}

Write-Output "copied      : $($copied.Count) files, $($manifest.total_bytes) bytes"
Write-Output "title       : $titleApplied (rewritten: $titleRewritten)"
if ($mismatches.Count -gt 0) {
    Write-Output "VERIFICATION FAILED:"
    $mismatches | ForEach-Object { Write-Output "  $_" }
    exit 1
}
Write-Output 'verification: every file matches by size and SHA256'
exit 0
