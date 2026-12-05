<#
.SYNOPSIS
    Add files that an existing test-mod install is missing, without overwriting.

.DESCRIPTION
    Used to fold a corrected build into an install that already exists. For each
    file in the source build:

    * missing from the destination -> copied, then verified by SHA256;
    * already present            -> left completely alone, and compared so the
      diff is reported (the install's info.json is expected to differ: its
      Title was made unique).

    Nothing is ever overwritten or deleted. The destination must already exist.
#>

[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Source,
    [Parameter(Mandatory = $true)][string]$Destination,
    [string[]]$ExpectedDifferences = @('info.json'),
    [string]$ManifestPath
)

$ErrorActionPreference = 'Stop'

function Write-TextNoBom([string]$Path, [string]$Text) {
    $encoding = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($Path, $Text, $encoding)
}

$Source = (Resolve-Path -LiteralPath $Source).Path.TrimEnd('\', '/')
$Destination = (Resolve-Path -LiteralPath $Destination).Path.TrimEnd('\', '/')

if (-not (Test-Path -LiteralPath (Join-Path $Destination 'info.json'))) {
    throw "destination does not look like a mod folder: $Destination"
}

$added = @()
$alreadyPresent = 0
$differences = @()

foreach ($file in Get-ChildItem -LiteralPath $Source -Recurse -File) {
    $relative = $file.FullName.Substring($Source.Length + 1)
    $target = Join-Path $Destination $relative
    $sourceHash = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash

    if (-not (Test-Path -LiteralPath $target)) {
        $targetDir = Split-Path -Parent $target
        if (-not (Test-Path -LiteralPath $targetDir)) {
            New-Item -ItemType Directory -Path $targetDir -Force | Out-Null
        }
        Copy-Item -LiteralPath $file.FullName -Destination $target
        $installedHash = (Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash
        if ($installedHash -ne $sourceHash) {
            throw "copied file does not verify: $relative"
        }
        $added += [pscustomobject]@{
            relative_path = $relative
            bytes         = $file.Length
            sha256        = $installedHash
        }
        continue
    }

    $alreadyPresent++
    $installedHash = (Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash
    if ($installedHash -ne $sourceHash) {
        $expected = $ExpectedDifferences -contains $relative
        $differences += [pscustomobject]@{
            relative_path = $relative
            expected      = $expected
            source_sha256 = $sourceHash
            installed_sha256 = $installedHash
        }
    }
}

$unexpected = $differences | Where-Object { -not $_.expected }

Write-Output "source     : $Source"
Write-Output "destination: $Destination"
Write-Output "added      : $($added.Count) files"
Write-Output "already there, untouched: $alreadyPresent files"
Write-Output "differences: $($differences.Count) (unexpected: $($unexpected.Count))"
foreach ($difference in $differences) {
    $mark = if ($difference.expected) { 'expected' } else { 'UNEXPECTED' }
    Write-Output "  $mark $($difference.relative_path)"
}

if ($ManifestPath) {
    $manifestDir = Split-Path -Parent $ManifestPath
    if ($manifestDir -and -not (Test-Path -LiteralPath $manifestDir)) {
        New-Item -ItemType Directory -Path $manifestDir -Force | Out-Null
    }
    $manifest = [pscustomobject]@{
        synced_at           = (Get-Date).ToString('o')
        source              = $Source
        destination         = $Destination
        added_count         = $added.Count
        added_bytes         = ($added | Measure-Object -Property bytes -Sum).Sum
        already_present     = $alreadyPresent
        differences         = $differences
        unexpected          = $unexpected
        added               = $added
    }
    Write-TextNoBom $ManifestPath (($manifest | ConvertTo-Json -Depth 5) + "`n")
    Write-Output "manifest   : $ManifestPath"
}

if ($unexpected) {
    Write-Output 'FAILED: files differ from the source build unexpectedly'
    exit 1
}
Write-Output 'sync complete: every pre-existing file was left untouched'
exit 0
