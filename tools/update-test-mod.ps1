<#
.SYNOPSIS
    Update one installed test mod in place, instead of installing a new one.

.DESCRIPTION
    The previous manifest records exactly which files this tool installed, so
    an update can be exact and safe:

      * new or changed files are copied over the installed ones;
      * files this tool installed previously that the build no longer contains
        are removed (they are ours);
      * anything not in the manifest is never touched - other mods, the game,
        or files the mod's author put there by hand are off limits.

    `-Version` is written into info.json, which is the point: one mod folder,
    its version string updated.
#>

[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Source,
    [Parameter(Mandatory = $true)][string]$Destination,
    [string]$PreviousManifest,
    [string]$ManifestPath,
    [string]$Version
)

$ErrorActionPreference = 'Stop'

function Write-TextNoBom([string]$Path, [string]$Text) {
    $encoding = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($Path, $Text, $encoding)
}

function Get-Hash([string]$Path) {
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash
}

$Source = (Resolve-Path -LiteralPath $Source).Path.TrimEnd('\', '/')
$Destination = (Resolve-Path -LiteralPath $Destination).Path.TrimEnd('\', '/')
if (-not (Test-Path -LiteralPath (Join-Path $Destination 'info.json'))) {
    throw "destination does not look like a mod folder: $Destination"
}

$owned = @{}
if ($PreviousManifest -and (Test-Path -LiteralPath $PreviousManifest)) {
    $previous = Get-Content -LiteralPath $PreviousManifest -Raw | ConvertFrom-Json
    foreach ($entry in $previous.files) { $owned[$entry.relative_path] = $true }
    Write-Output "previous manifest: $($owned.Count) files owned by this tool"
} else {
    Write-Output 'no previous manifest: nothing will be removed'
}

$added = 0; $updated = 0; $unchanged = 0
$written = @()
foreach ($file in Get-ChildItem -LiteralPath $Source -Recurse -File) {
    $relative = $file.FullName.Substring($Source.Length + 1)
    $target = Join-Path $Destination $relative
    $sourceHash = Get-Hash $file.FullName

    if (Test-Path -LiteralPath $target) {
        $targetHash = Get-Hash $target
        if ($targetHash -eq $sourceHash) {
            $unchanged++
        } else {
            Copy-Item -LiteralPath $file.FullName -Destination $target -Force
            if ((Get-Hash $target) -ne $sourceHash) { throw "verify failed: $relative" }
            $updated++
        }
    } else {
        $dir = Split-Path -Parent $target
        if (-not (Test-Path -LiteralPath $dir)) {
            New-Item -ItemType Directory -Path $dir -Force | Out-Null
        }
        Copy-Item -LiteralPath $file.FullName -Destination $target
        if ((Get-Hash $target) -ne $sourceHash) { throw "verify failed: $relative" }
        $added++
    }
    $written += [pscustomobject]@{
        relative_path = $relative
        bytes         = (Get-Item -LiteralPath $target).Length
        sha256        = Get-Hash $target
        sha256_source = $sourceHash
    }
}

# Remove files this tool installed that the build no longer has.
$sourcePaths = @{}
foreach ($file in Get-ChildItem -LiteralPath $Source -Recurse -File) {
    $sourcePaths[$file.FullName.Substring($Source.Length + 1)] = $true
}
$removed = @()
foreach ($relative in $owned.Keys) {
    if ($sourcePaths.ContainsKey($relative)) { continue }
    $target = Join-Path $Destination $relative
    if (Test-Path -LiteralPath $target) {
        Remove-Item -LiteralPath $target -Force
        $removed += $relative
    }
}

# A removal can leave its folder behind - the four widgetui files the uplift
# stopped shipping left an empty widgetui/ in the installed mod. Prune what
# this tool's own removals emptied, deepest first, and never the mod root.
$candidates = @()
foreach ($relative in $removed) {
    $dir = Split-Path -Parent (Join-Path $Destination $relative)
    while ($dir -and $dir.Length -gt $Destination.Length) {
        $candidates += $dir
        $dir = Split-Path -Parent $dir
    }
}
$pruned = @()
foreach ($dir in ($candidates | Sort-Object -Property Length -Descending -Unique)) {
    if (-not (Test-Path -LiteralPath $dir -PathType Container)) { continue }
    if ((Get-ChildItem -LiteralPath $dir -Force | Measure-Object).Count -ne 0) { continue }
    Remove-Item -LiteralPath $dir
    $pruned += $dir.Substring($Destination.Length).TrimStart('\', '/')
}

# Stamp the version into the installed info.json. The build's own info.json is
# copied above like any other file, so the Description is whatever the build
# says - verbatim, never appended to. Only the Title carries the build version.
$infoPath = Join-Path $Destination 'info.json'
$info = Get-Content -LiteralPath $infoPath -Raw | ConvertFrom-Json
if ($Version) {
    $base = ($info.Title -replace '\s+\d{4}-\d{2}-\d{2}\.\d+$', '').Trim()
    $info.Title = "$base $Version"
}
Write-TextNoBom $infoPath (($info | ConvertTo-Json -Depth 4) + "`n")
$infoEntry = $written | Where-Object { $_.relative_path -eq 'info.json' }
if ($infoEntry) {
    $infoEntry.bytes = (Get-Item -LiteralPath $infoPath).Length
    $infoEntry.sha256 = Get-Hash $infoPath
}

if ($ManifestPath) {
    $dir = Split-Path -Parent $ManifestPath
    if ($dir -and -not (Test-Path -LiteralPath $dir)) {
        New-Item -ItemType Directory -Path $dir -Force | Out-Null
    }
    $manifest = [pscustomobject]@{
        updated_at  = (Get-Date).ToString('o')
        version     = $Version
        title       = $info.Title
        source      = $Source
        destination = $Destination
        added       = $added
        updated     = $updated
        unchanged   = $unchanged
        removed     = $removed
        file_count  = $written.Count
        total_bytes = ($written | Measure-Object -Property bytes -Sum).Sum
        files       = $written
    }
    Write-TextNoBom $ManifestPath (($manifest | ConvertTo-Json -Depth 5) + "`n")
    Write-Output "manifest   : $ManifestPath"
}

Write-Output "destination: $Destination"
Write-Output "added=$added updated=$updated unchanged=$unchanged removed=$($removed.Count)"
Write-Output "title      : $($info.Title)"
if ($removed.Count) {
    Write-Output 'removed (files this tool had installed):'
    $removed | ForEach-Object { Write-Output "  $_" }
}
if ($pruned.Count) {
    Write-Output 'pruned (folders those removals emptied):'
    $pruned | ForEach-Object { Write-Output "  $_" }
}
exit 0
