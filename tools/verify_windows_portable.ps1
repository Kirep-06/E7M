param(
    [Parameter(Mandatory)]
    [string] $PackagePath,
    [ValidateSet('CleanPath', 'Conflicting')]
    [string] $Mode = 'CleanPath',
    [switch] $RequireCleanWindows
)

$ErrorActionPreference = 'Stop'
$source = (Resolve-Path -LiteralPath $PackagePath).Path
$scratch = Join-Path ([IO.Path]::GetTempPath()) ('m7a-portable-test-' + [Guid]::NewGuid().ToString('N'))
$null = New-Item -ItemType Directory -Path $scratch
$app = $null
$agent = $null
$envNames = @('PATH', 'DOTNET_ROOT', 'DOTNET_ROOT_X64', 'PYTHONHOME', 'PYTHONPATH', 'M7A_PYTHON')
$oldEnv = @{}
foreach ($name in $envNames) {
    $oldEnv[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
}

try {
    if ($RequireCleanWindows) {
        $systemDotnet = Join-Path $env:ProgramFiles 'dotnet\shared\Microsoft.NETCore.App'
        if ((Test-Path -LiteralPath $systemDotnet) -or
            (Test-Path -LiteralPath 'HKLM:\SOFTWARE\Python\PythonCore') -or
            (Test-Path -LiteralPath 'HKCU:\SOFTWARE\Python\PythonCore')) {
            throw 'Run the clean Windows check in a fresh Windows installation or Windows Sandbox.'
        }
    }
    $appDir = Join-Path $scratch 'M7A Windows x64'
    Copy-Item -LiteralPath $source -Destination $appDir -Recurse
    $interface = Get-Content -LiteralPath (Join-Path $appDir 'interface.json') -Raw | ConvertFrom-Json
    if ($interface.agent.child_exec -ne './python/python.exe' -or
        @($interface.task).Count -ne 1 -or $interface.task[0].entry -ne 'SecretShop') {
        throw 'The package does not use its own Python or has an unexpected list of public tasks.'
    }

    $missing = Join-Path $scratch 'missing-runtime'
    if ($Mode -eq 'CleanPath') {
        $env:PATH = "$env:SystemRoot\System32;$env:SystemRoot"
        $env:DOTNET_ROOT = $missing
        $env:DOTNET_ROOT_X64 = $missing
        foreach ($command in 'python.exe', 'dotnet.exe') {
            if (Get-Command $command -CommandType Application -ErrorAction SilentlyContinue) {
                throw "$command must be absent from the clean test PATH."
            }
        }
    } else {
        foreach ($command in 'python.exe', 'dotnet.exe') {
            if (-not (Get-Command $command -CommandType Application -ErrorAction SilentlyContinue)) {
                throw "Install or expose system $command on PATH for the conflict test."
            }
        }
        $env:DOTNET_ROOT = Join-Path $env:ProgramFiles 'dotnet'
        $env:DOTNET_ROOT_X64 = $env:DOTNET_ROOT
        $env:PYTHONHOME = $missing
        $env:PYTHONPATH = $missing
        $env:M7A_PYTHON = Join-Path $missing 'python.exe'
    }

    $python = Join-Path $appDir 'python\python.exe'
    $probe = @'
import sys
from pathlib import Path
import cv2
import jsonc
import maa
import main

root = Path(sys.executable).resolve().parent.parent
site = root / "python" / "Lib" / "site-packages"
assert sys.flags.isolated
for module in (cv2, jsonc, maa):
    assert Path(module.__file__).resolve().is_relative_to(site), module.__file__
assert Path(main.__file__).resolve() == root / "agent" / "main.py"
print(f"Embedded Python {sys.version.split()[0]} loaded the packaged Agent and dependencies")
'@
    & $python -c $probe
    if ($LASTEXITCODE -ne 0) { throw 'The packaged Python could not import the packaged Agent.' }

    $agentPath = Join-Path $appDir 'agent\main.py'
    $agentId = 'm7a-portable-' + [Guid]::NewGuid().ToString('N')
    $agentStart = @{
        FilePath = $python
        ArgumentList = ('"{0}" {1}' -f $agentPath, $agentId)
        WorkingDirectory = $appDir
        WindowStyle = 'Hidden'
        PassThru = $true
        RedirectStandardError = (Join-Path $scratch 'agent-stderr.log')
    }
    $agent = Start-Process @agentStart

    $appExe = Join-Path $appDir 'MFAAvalonia.exe'
    $app = Start-Process -FilePath $appExe -WorkingDirectory $appDir -WindowStyle Hidden -PassThru
    $logDir = Join-Path $appDir 'logs'
    $expectedCore = Join-Path $appDir 'runtime\dotnet\shared\Microsoft.NETCore.App'
    $started = $false
    $deadline = [DateTime]::UtcNow.AddSeconds(35)
    while ([DateTime]::UtcNow -lt $deadline) {
        $app.Refresh()
        $agent.Refresh()
        if ($app.HasExited -or $agent.HasExited) { break }
        $core = $app.Modules | Where-Object ModuleName -eq 'coreclr.dll' | Select-Object -First 1
        if ($core -and -not $core.FileName.StartsWith("$expectedCore\", [StringComparison]::OrdinalIgnoreCase)) {
            throw "MFAAvalonia loaded system .NET: $($core.FileName)"
        }
        $logs = @(Get-ChildItem -LiteralPath $logDir -Filter '*.log' -File -ErrorAction SilentlyContinue)
        if ($core -and $logs -and (Select-String -LiteralPath $logs.FullName -SimpleMatch '[Interface] 预加载完成' -Quiet)) {
            $started = $true
            Write-Host "$Mode validated package-local .NET: $($core.FileName)"
            break
        }
        Start-Sleep -Milliseconds 500
    }
    if (-not $started) {
        Get-Content -LiteralPath (Join-Path $scratch 'agent-stderr.log') -ErrorAction SilentlyContinue
        Get-ChildItem -LiteralPath $logDir -Filter '*.log' -File -ErrorAction SilentlyContinue |
            ForEach-Object { Get-Content -LiteralPath $_.FullName -Tail 12 }
        throw 'MFAAvalonia or the Agent did not initialize from the standalone package.'
    }
} finally {
    foreach ($child in $app, $agent) {
        if ($child -and -not $child.HasExited) {
            Stop-Process -InputObject $child
            $null = $child.WaitForExit(5000)
        }
    }
    foreach ($name in $envNames) {
        [Environment]::SetEnvironmentVariable($name, $oldEnv[$name], 'Process')
    }
    $tempRoot = [IO.Path]::GetFullPath([IO.Path]::GetTempPath())
    $resolvedScratch = (Resolve-Path -LiteralPath $scratch).Path
    if ([IO.Path]::GetDirectoryName($resolvedScratch) -eq $tempRoot.TrimEnd('\') -and
        [IO.Path]::GetFileName($resolvedScratch) -like 'm7a-portable-test-*') {
        Remove-Item -LiteralPath $resolvedScratch -Recurse -Force
    }
}
