# PowerShell 5.1/7, Windows. This script is ASCII so that both versions read it identically.
# Bootstrap only CPython. previs.py owns per-engine setup and validation.
$ErrorActionPreference = 'Stop'
# PowerShell -File may split "--key=C:\path" into "--key=C" and "\path".
$cli = @(
    for ($i = 0; $i -lt $args.Count; $i++) {
        if ($args[$i] -match '^--[a-z0-9-]+=[a-z]$' -and $args[$i+1] -match '^[\\/]') {
            $value = $args[$i] + ':' + $args[++$i]
        } else { $value = $args[$i] }
        # Legacy native argument passing drops the quotes in options with spaces.
        if ($value -match '^(--[a-z0-9-]+)=(.+\s.+)$') {
            $Matches[1]
            $Matches[2]
        } else { $value }
    }
)
$entry = Join-Path $PSScriptRoot 'previs.py'
if (-not (Test-Path -LiteralPath $entry -PathType Leaf)) { throw "Missing $entry" }

$cache = $env:TIMEAIGC_PREVIS_CACHE
if (-not $cache) { $cache = Join-Path $HOME '.cache\timeaigc-previs\v23' }
$setup = $false
$backend = ''
for ($i = 0; $i -lt $cli.Count; $i++) {
    $arg = $cli[$i]
    if ($arg -ceq '--') { break }
    if ($arg -ceq '--setup') { $setup = $true }
    if ($arg -ceq '--backend') { $backend = $cli[++$i] }
    elseif ($arg -cmatch '^--backend=(.*)$') { $backend = $Matches[1] }
    if ($arg -ceq '--cache-dir') { $cache = $cli[++$i] }
    elseif ($arg -cmatch '^--cache-dir=(.*)$') { $cache = $Matches[1] }
}
if (-not $cache) { throw 'Missing --cache-dir value' }
if ($cache -match '^~([\\/]|$)') { $cache = $HOME + $cache.Substring(1) }
$cache = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($cache)
$root = Join-Path $cache 'bootstrap'
$arch = if ($env:PROCESSOR_ARCHITEW6432) { $env:PROCESSOR_ARCHITEW6432 } else { $env:PROCESSOR_ARCHITECTURE }
$machine = switch ($arch) { 'AMD64' { 'x86_64' } 'ARM64' { 'aarch64' } default { 'unsupported' } }
$tag = "cpython-3.12.16+20261215-$machine-pc-windows-msvc"
# https://github.com/astral-sh/python-build-standalone/releases/download/20261215/SHA256SUMS
$digests = @{
    'x86_64' = '51ce1061f62891598a63d3adefd55d4e6381ac82f2d2dbc7fe352511789831da'
    'aarch64' = '64477f2573a4acc1c61310ea50e5d02320da04c0529a61e1f93bc52325b53fcc'
}

function Test-PrevisPython([string]$Path, [string[]]$Prefix = @()) {
    if (-not $Path -or $Path -match '[\\/]WindowsApps[\\/]' -or
        -not (Test-Path -LiteralPath $Path -PathType Leaf)) { return $false }
    try {
        $probe = 'import sys,ssl;assert sys.version_info>=(3,11) and sys.maxsize>=2**32' + [char]10 + 'if sys.version_info>=(3,15): import numpy,PIL'
        & $Path @Prefix -I -B -X utf8 -c $probe 2>$null | Out-Null
        return ($LASTEXITCODE -eq 0)
    } catch { return $false }
}

function Install-PrevisPython {
    if (-not $digests.ContainsKey($machine)) { throw "No portable Python for $arch. Set TIMEAIGC_PYTHON." }
    $tools = Join-Path $env:SystemRoot 'System32'
    $curl = Join-Path $tools 'curl.exe'
    $tar = Join-Path $tools 'tar.exe'
    if (-not (Test-Path -LiteralPath $curl) -or -not (Test-Path -LiteralPath $tar)) {
        throw 'Need Windows curl.exe and tar.exe. Alternatively set TIMEAIGC_PYTHON to Python 3.11+.'
    }
    $base = [IO.Directory]::CreateDirectory($root).FullName
    $token = [Guid]::NewGuid().ToString('N')
    $work = Join-Path $base ".install-$token"
    $dest = Join-Path $base "$tag-$token"
    $url = "https://github.com/astral-sh/python-build-standalone/releases/download/20261215/$tag-install_only_stripped.tar.gz"
    [IO.Directory]::CreateDirectory($work) | Out-Null
    Push-Location -LiteralPath $work
    try {
        [Console]::Error.WriteLine("Downloading $tag to the private previs cache.")
        & $curl -q -fsSL --proto '=https' --proto-redir '=https' --connect-timeout 20 --max-time 300 --retry 2 -o python.tar.gz $url
        if ($LASTEXITCODE -ne 0) { throw 'Python download failed. Check network or set TIMEAIGC_PYTHON.' }
        if ((Get-FileHash -LiteralPath python.tar.gz -Algorithm SHA256).Hash -ne $digests[$machine]) {
            throw 'Python archive hash mismatch. Download was not installed.'
        }
        & $tar -xzf python.tar.gz
        if ($LASTEXITCODE -ne 0 -or -not (Test-PrevisPython (Join-Path $work 'python\python.exe'))) {
            throw 'Portable Python extraction or interpreter check failed.'
        }
        [IO.Directory]::Move((Join-Path $work 'python'), $dest)
        return (Join-Path $dest 'python.exe')
    } finally {
        Pop-Location
        if ([IO.Path]::GetDirectoryName($work) -eq $base -and
            [IO.Path]::GetFileName($work) -eq ".install-$token") {
            Remove-Item -LiteralPath $work -Recurse -Force
        }
    }
}

# Some Windows launchers install a system Python automatically on mere probes.
$allowStore = $env:PYLAUNCHER_ALLOW_INSTALL
$autoInstall = $env:PYTHON_MANAGER_AUTOMATIC_INSTALL
$wasBootstrapped = $env:TIMEAIGC_BOOTSTRAPPED_PYTHON
try {
    $env:PYLAUNCHER_ALLOW_INSTALL = $null
    $env:PYTHON_MANAGER_AUTOMATIC_INSTALL = 'false'
    $env:TIMEAIGC_BOOTSTRAPPED_PYTHON = $null
    $python = $env:TIMEAIGC_PYTHON
    $prefix = @()
    if ($python) {
        if (-not (Test-PrevisPython $python)) { throw 'TIMEAIGC_PYTHON must point to a working Python 3.11+ interpreter.' }
    } else {
        $candidates = @()
        if (Test-Path -LiteralPath $root -PathType Container) {
            $candidates += Get-ChildItem -LiteralPath $root -Directory -Filter "$tag-*" |
                Sort-Object LastWriteTime -Descending | ForEach-Object { Join-Path $_.FullName 'python.exe' }
        }
        $candidates += Join-Path $HOME '.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe'
        $candidates += Get-Command py.exe,python3.exe,python.exe -CommandType Application -All -ErrorAction SilentlyContinue |
            ForEach-Object { $_.Source }
        foreach ($candidate in $candidates) {
            $flags = @()
            if ([IO.Path]::GetFileName($candidate) -ieq 'py.exe') { $flags = @('-3') }
            if (Test-PrevisPython $candidate $flags) { $python = $candidate; $prefix = $flags; break }
        }
    }
    if (-not $python) {
        if (-not $setup -or ($cli[0] -cnotin @('desk','clips') -and ($backend -cnotin @('three','cpp','blender') -or $cli[0] -cnotin @('doctor','render')))) {
            throw 'Python 3.11+ missing. Set TIMEAIGC_PYTHON or run doctor --backend <three|cpp|blender> --setup to install.'
        }
        $python = Install-PrevisPython
        $env:TIMEAIGC_BOOTSTRAPPED_PYTHON = '1'
    }
    & $python @prefix -B -X utf8 $entry @cli
    $result = $LASTEXITCODE
} finally {
    $env:PYLAUNCHER_ALLOW_INSTALL = $allowStore
    $env:PYTHON_MANAGER_AUTOMATIC_INSTALL = $autoInstall
    $env:TIMEAIGC_BOOTSTRAPPED_PYTHON = $wasBootstrapped
}
exit $result
