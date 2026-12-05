<#
Capture a full-memory dump of AoE2:DE when it faults.

Why a command file: the first version passed the debugger commands on the
command line (`-c ".dump /ma `"$Out`"; ..."`). An argument containing embedded
quotes around a path with spaces is not escaped when PowerShell re-launches a
native program, so the C runtime split the path at its first space and cdb
received a stray argument it tried to execute ("Cannot execute 'of Empires 2
Modding Tools\...'"). Everything that needs quoting now lives *inside* a
command file; only plain paths are passed on the command line.

No install, no administrator rights, no execution-policy change: cdb ships in
the Windows SDK, and launching the game under it yields a dump of the
*decrypted* image (AoE2DE_s.exe is packed on disk, so a dump that does not come
from the loader's mapping cannot be disassembled).

Usage (from the project root). AoE2 itself must be started by Steam - launched
directly it refuses with "Game was launched outside of Steam" - so for the game
use -Attach after Steam has it running:

  powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\tools\capture_aoe2_crash.ps1" -Attach

Get the game to the point where loading crashes the editor, then run the command
and load the scenario. The debugger ignores first-chance (handled) exceptions,
stops at the first unhandled one, writes the dump, prints the stack and modules,
and quits. Without -Attach the script launches $Exe itself, which is useful for
any debuggee Steam does not guard.

Stopping it safely: press Ctrl+C in the window, or from another window run
  Stop-Process -Id <pid printed by the script>
Killing the debugger also terminates the game, which is attached to it.
#>
[CmdletBinding()]
param(
    # Defaults are resolved in the body: $PSScriptRoot is not yet populated
    # while Windows PowerShell 5.1 binds a parameter default.
    [string]$Out,
    [string]$Log,
    [string]$Exe = $(if ($env:AOE2_GAME_DIR) { Join-Path $env:AOE2_GAME_DIR 'AoE2DE_s.exe' } else { 'C:\Program Files (x86)\Steam\steamapps\common\AoE2DE\AoE2DE_s.exe' }),
    [string]$Cdb = 'C:\Program Files (x86)\Windows Kits\10\Debuggers\x64\cdb.exe',
    [int]$TimeoutMinutes = 45,
    [switch]$Force,
    # Attach to a process that is already running (Steam must launch AoE2).
    [switch]$Attach,
    [string]$ProcessName = 'AoE2DE_s',
    [int]$ProcessId = 0,
    # Attach can be deferred indefinitely (something else holding the process
    # makes cdb sit at "wait with pending attach" and leaves the game frozen).
    # Give up after this long so the game is released again.
    [int]$AttachTimeoutSeconds = 30
)

$ErrorActionPreference = 'Stop'

$scriptDir = $PSScriptRoot
if (-not $scriptDir) { $scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path }
$projectRoot = if ($scriptDir) { Split-Path -Parent $scriptDir } else { (Get-Location).Path }
if (-not $Out) { $Out = Join-Path $projectRoot 'data\out\aoe2-crash-full.dmp' }
if (-not $Log) { $Log = Join-Path $projectRoot 'data\out\aoe2-crash-cdb.log' }

if (-not (Test-Path -LiteralPath $Cdb)) { throw "not found: $Cdb" }
if (-not $Attach -and -not (Test-Path -LiteralPath $Exe)) {
    throw "not found: $Exe"
}

$outDir = Split-Path -Parent $Out
if (-not (Test-Path -LiteralPath $outDir)) {
    New-Item -ItemType Directory -Path $outDir -Force | Out-Null
}
if (Test-Path -LiteralPath $Out) {
    if (-not $Force) {
        throw ("dump already exists: {0}`nMove it aside, or pass -Force; this script never overwrites a dump silently." -f $Out)
    }
    # -Force replaces it explicitly: a stale file left in place would be
    # indistinguishable from a freshly captured one (cdb will not overwrite).
    Remove-Item -LiteralPath $Out -Force
}

$commandFile = "$Out.cdb.txt"
# Local-only symbols: cdb's default is `srv*`, i.e. the Microsoft symbol
# server. On a machine that cannot reach it, the attach sits on symbol fetches
# with the target suspended - which is what made the game look frozen - and the
# command file only runs after that. An empty local directory fails instantly.
$symbolDir = Join-Path $outDir 'symbols'
if (-not (Test-Path -LiteralPath $symbolDir)) {
    New-Item -ItemType Directory -Path $symbolDir -Force | Out-Null
}
$lines = @(
    '.echo ===CDB_STARTUP==='
    '.sympath .'                    # local only: no symbol-server waits
    'sxd av'                        # `sxd *` does NOT cover the named `av`
    'sxd 4000001f'                  # ...nor the WOW64 breakpoint a 32-bit
                                    # debuggee raises at start-up
    'sxd *'                         # access violations would otherwise still
                                    # break on first chance (measured)
    'g'
    ''
    '.echo ===CDB_EVENT==='
    '.lastevent'                    # records the stop reason for the log
    ('.dump /ma "' + $Out + '"')
    '.echo ===CDB_DUMP_COMMAND_DONE==='
    '.ecxr'
    '.exr -1'                       # the exception record, if .ecxr cannot
    'kv 40'
    'lm'
    'q'
)
Set-Content -LiteralPath $commandFile -Value $lines -Encoding ASCII
if (Test-Path -LiteralPath $Log) { Remove-Item -LiteralPath $Log -Force }

Write-Host '=== AoE2 crash capture ==='
if ($Attach) {
    if (-not $ProcessId) {
        $candidates = @(Get-Process -Name $ProcessName -ErrorAction SilentlyContinue)
        if ($candidates.Count -eq 0) {
            throw ("no running process named '{0}': start the game through Steam first, then run this script with -Attach" -f $ProcessName)
        }
        if ($candidates.Count -gt 1) {
            throw ("more than one process named '{0}' ({1}); pass -ProcessId" -f $ProcessName, ($candidates.Id -join ', '))
        }
        $ProcessId = $candidates[0].Id
    }
    Write-Host "attaching: pid $ProcessId ($ProcessName)"
} else {
    Write-Host "debuggee : $Exe"
}
Write-Host "dump     : $Out"
Write-Host "log      : $Log"
Write-Host "symbols  : $symbolDir (local only; the symbol server is never contacted)"
Write-Host "commands : $commandFile"
Write-Host ''
if ($Attach) {
    Write-Host 'The game is frozen for a moment while the debugger attaches; then load the crashing scenario. Ctrl+C here stops the capture.'
} else {
    Write-Host 'Open the Scenario Editor and load the crashing scenario. Ctrl+C here stops the capture.'
}
Write-Host ''

# Plain paths only: cdb parses the quotes; PowerShell never rewrites them.
$target = if ($Attach) { '-p {0}' -f $ProcessId } else { '"{0}"' -f $Exe }
$arguments = '-y "{0}" -cf "{1}" -logo "{2}" {3}' -f `
    $symbolDir, $commandFile, $Log, $target
$startInfo = New-Object System.Diagnostics.ProcessStartInfo
$startInfo.FileName = $Cdb
$startInfo.Arguments = $arguments
$startInfo.UseShellExecute = $false
$startInfo.EnvironmentVariables['_NT_SYMBOL_PATH'] = $symbolDir

$debugger = [System.Diagnostics.Process]::Start($startInfo)
$started = Get-Date
Write-Host ("cdb started, pid {0}. Waiting up to {1} minute(s) for it to stop." -f $debugger.Id, $TimeoutMinutes)

if ($Attach) {
    # The command file runs when the target delivers its attach event. If it
    # never does, cdb sits at "wait with pending attach" and the game stays
    # suspended, so stop it instead of freezing the game for the whole timeout.
    $deadline = $started.AddSeconds($AttachTimeoutSeconds)
    $attached = $false
    while (-not $debugger.HasExited -and (Get-Date) -lt $deadline) {
        Start-Sleep -Milliseconds 500
        if ((Test-Path -LiteralPath $Log) `
                -and (Get-Content -LiteralPath $Log -Raw) -match '===CDB_STARTUP===') {
            $attached = $true
            break
        }
    }
    if (-not $attached -and -not $debugger.HasExited) {
        Write-Host ''
        Write-Host ("ATTACH DID NOT COMPLETE within {0}s: cdb is still waiting for the " -f $AttachTimeoutSeconds)
        Write-Host ('target''s attach event (the log shows "wait with pending attach"). Stopping cdb,')
        Write-Host 'which releases the frozen game. Something else holds the process - on this'
        Write-Host 'machine Steam''s DRM/overlay is the usual candidate - so use the no-debugger'
        Write-Host 'route instead: tools\aoe2_localdumps.ps1 -Enable, launch via Steam, reproduce.'
        try { $debugger.Kill() } catch { }
    }
}

if (-not $debugger.WaitForExit($TimeoutMinutes * 60 * 1000)) {
    Write-Host ''
    Write-Host ("TIMEOUT after {0} minute(s): stopping cdb (pid {1}); the game it is attached to is terminated too." -f $TimeoutMinutes, $debugger.Id)
    try { $debugger.Kill() } catch { }
}

$exitCode = $debugger.ExitCode
$dump = if (Test-Path -LiteralPath $Out) { Get-Item -LiteralPath $Out } else { $null }
$text = if (Test-Path -LiteralPath $Log) { Get-Content -LiteralPath $Log -Raw } else { '' }
# cdb prints the stop reason immediately before the prompt where the command
# file resumes. A wider window would match the initial breakpoint's own break
# instruction and report a clean exit as a crash, so only the last few lines
# ahead of the marker count.
$before = ($text -split '===CDB_EVENT===', 2)[0]
$stopContext = (($before -split "`r?`n" | Select-Object -Last 8) -join "`n")
$firstChance = $stopContext -match '(?i)\(first chance\)'
$secondChance = $stopContext -match '(?i)second chance'
$exceptionish = $stopContext -match '(?i)access violation|exception - code|0xC0000005|unhandled exception'
$cleanExit = $stopContext -match '(?i)ZwTerminateProcess|NtTerminateProcess|Process exited|exited with code'
$exception = ($secondChance -or ($exceptionish -and -not $firstChance)) -and -not $cleanExit
$dumpAcknowledged = $text -match '(?i)Dump successfully written'
$exceptionContext = $text -notmatch '(?i)Unable to get exception context'
$fresh = $dump -and $dump.Length -gt 0 -and $dump.LastWriteTime -ge $started

Write-Host ''
Write-Host ('cdb exit code: {0}' -f $exitCode)
if ($fresh) {
    $hash = (Get-FileHash -LiteralPath $dump.FullName -Algorithm SHA256).Hash.Substring(0, 16)
    Write-Host ('DUMP WRITTEN: {0}  {1} bytes  sha256:{2}' -f $dump.FullName, $dump.Length, $hash)
    if (-not $dumpAcknowledged) { Write-Host 'WARNING: the file exists but cdb did not report writing it.' }
} else {
    Write-Host 'NO DUMP WRITTEN (no fresh dump file after the debugger stopped).'
}
if ($exception) {
    $context = if ($exceptionContext) { 'exception context available' } else { 'no exception context' }
    Write-Host ("EVENT: unhandled exception captured ({0}; stack and modules are in the log)." -f $context)
} elseif ($cleanExit) {
    Write-Host 'EVENT: the process exited without an unhandled exception - not a crash.'
} else {
    Write-Host 'EVENT: neither an exception nor an exit was observed; inspect the log.'
}
Write-Host ''
Write-Host "log:  $Log"
if (-not $dump) {
    Write-Host "If it failed before launching the game, the log ends with the debugger's reason."
}
