param(
    [Parameter(Mandatory)]
    [string] $PackagePath,
    [ValidateSet('CleanPath', 'Conflicting')]
    [string] $Mode = 'CleanPath',
    [switch] $RequireCleanWindows
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$source = (Resolve-Path -LiteralPath $PackagePath).Path
# Upstream MFAAvalonia refuses to start from the Windows temp directory.
$testRoot = Split-Path -Parent $source
$scratch = Join-Path $testRoot ('e7m-portable-test-' + [Guid]::NewGuid().ToString('N'))
$null = New-Item -ItemType Directory -Path $scratch
$app = $null
$envNames = @('PATH', 'DOTNET_ROOT', 'DOTNET_ROOT_X64', 'PYTHONHOME', 'PYTHONPATH', 'E7M_PYTHON', 'M7A_PYTHON',
    'MAAFW_BINARY_PATH', 'TEMP', 'TMP', 'APPDATA', 'LOCALAPPDATA')
$oldEnv = @{}
foreach ($name in $envNames) {
    $oldEnv[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
}

try {
    $env:TEMP = (New-Item -ItemType Directory -Path (Join-Path $scratch 'temp')).FullName
    $env:TMP = $env:TEMP
    $env:APPDATA = (New-Item -ItemType Directory -Path (Join-Path $scratch 'appdata')).FullName
    $env:LOCALAPPDATA = (New-Item -ItemType Directory -Path (Join-Path $scratch 'localappdata')).FullName
    if ($RequireCleanWindows) {
        $systemDotnet = Join-Path $env:ProgramFiles 'dotnet\shared\Microsoft.NETCore.App'
        if ((Test-Path -LiteralPath $systemDotnet) -or
            (Test-Path -LiteralPath 'HKLM:\SOFTWARE\Python\PythonCore') -or
            (Test-Path -LiteralPath 'HKCU:\SOFTWARE\Python\PythonCore')) {
            throw 'Run the clean Windows check in a fresh Windows installation or Windows Sandbox.'
        }
    }
    $appDir = Join-Path $scratch 'E7M Windows x64'
    & robocopy.exe $source $appDir /E /MT:8 /R:1 /W:1 /NFL /NDL /NJH /NJS /NP
    if ($LASTEXITCODE -ge 8) { throw 'Could not copy the package into the Windows test directory.' }
    $interface = Get-Content -LiteralPath (Join-Path $appDir 'interface.json') -Raw | ConvertFrom-Json
    if ($interface.agent.child_exec -ne './python/python.exe' -or
        ($interface.agent.child_args -join '|') -ne './agent/main.py') {
        throw 'The package has an unexpected Windows Agent entry point.'
    }
    # Match MFAAvalonia AgentHelper.IsPathLike / Path.GetFullPath resolution.
    $isPathLike = {
        param([string] $value)
        if ([string]::IsNullOrEmpty($value)) { return $false }
        $hasSep = $value.Contains([IO.Path]::DirectorySeparatorChar) -or $value.Contains([IO.Path]::AltDirectorySeparatorChar)
        $isAbs = [IO.Path]::IsPathRooted($value)
        $isRel = $value.StartsWith('./') -or $value.StartsWith('../') -or ($hasSep -and -not $value.StartsWith('-'))
        $hasExt = [IO.Path]::HasExtension($value) -and -not $value.StartsWith('-')
        return $hasSep -or $isAbs -or $isRel -or $hasExt
    }
    $resolvedExec = if (& $isPathLike $interface.agent.child_exec) {
        [IO.Path]::GetFullPath($interface.agent.child_exec, $appDir)
    } else {
        $interface.agent.child_exec
    }
    if (-not (Test-Path -LiteralPath $resolvedExec -PathType Leaf)) {
        throw "MFAAvalonia-resolved Agent executable does not exist: $resolvedExec"
    }
    foreach ($arg in @($interface.agent.child_args)) {
        if (& $isPathLike $arg) {
            $resolvedArg = [IO.Path]::GetFullPath($arg, $appDir)
            if (-not (Test-Path -LiteralPath $resolvedArg)) {
                throw "MFAAvalonia-resolved Agent argument path does not exist: $arg -> $resolvedArg"
            }
        }
    }
    $projectInterface = Get-Content -LiteralPath (Join-Path $PSScriptRoot '..\assets\interface.json') -Raw | ConvertFrom-Json
    $expectedTasks = @($projectInterface.task | ForEach-Object { $_.entry })
    $packagedTasks = @($interface.task | ForEach-Object { $_.entry })
    if ($expectedTasks.Count -eq 0 -or ($packagedTasks -join '|') -cne ($expectedTasks -join '|')) {
        throw 'The package public task entries differ from assets/interface.json.'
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
        $env:E7M_PYTHON = Join-Path $missing 'python.exe'
        $env:M7A_PYTHON = Join-Path $missing 'python.exe'
    }

    $python = Join-Path $appDir 'python\python.exe'
    $probe = @'
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

root = Path(sys.executable).resolve().parent.parent
native = root / "runtimes" / "win-x64" / "native"
os.environ["MAAFW_BINARY_PATH"] = str(native)

import cv2
import jsonc
import maa
from maa.agent_client import AgentClient
from maa.resource import Resource
from maa.toolkit import Toolkit

site = Path(sys.executable).parent / "Lib" / "site-packages"
assert sys.flags.isolated
assert not list((site / "maa" / "bin").glob("*.dll")), "MaaFramework DLLs were duplicated"
assert not list((site / "cv2").glob("opencv_videoio_ffmpeg*_64.dll")), "Unexpected OpenCV video plug-in"
for module in (cv2, jsonc, maa):
    assert Path(module.__file__).resolve().is_relative_to(site), module.__file__
agent_script = root / "agent" / "main.py"
assert Path(importlib.util.find_spec("main").origin).resolve() == agent_script
Toolkit.init_option(str(root))
resource = Resource()
client = AgentClient()
client.bind(resource)
client.set_timeout(7000)
entry = json.loads((root / "interface.json").read_text(encoding="utf-8-sig"))["agent"]
exec_path = (root / entry["child_exec"]).resolve()
assert exec_path == Path(sys.executable).resolve(), f"Unexpected Agent executable: {exec_path}"
resolved_args = [str((root / arg).resolve()) for arg in entry["child_args"]]
command = [str(exec_path), *resolved_args, client.identifier]
agent_env = dict(os.environ)
agent_env["MAAFW_BINARY_PATH"] = str(root / "missing-runtime")
with subprocess.Popen(command, cwd=root, env=agent_env) as agent:
    try:
        assert client.connect(), "Could not connect to the packaged Agent"
        assert "secret_shop_core" in client.custom_action_list, client.custom_action_list
    finally:
        client.disconnect()
        if agent.poll() is None:
            subprocess.run(["taskkill.exe", "/pid", str(agent.pid), "/t", "/f"], check=False)
print(f"{sys.executable} loaded the packaged Agent and completed its handshake")
'@
    & $python -c $probe
    if ($LASTEXITCODE -ne 0) { throw 'The packaged Python or Agent failed its startup check.' }

    $appExe = Join-Path $appDir 'MFAAvalonia.exe'
    $app = Start-Process -FilePath $appExe -WorkingDirectory $appDir -WindowStyle Hidden -PassThru
    $logDir = Join-Path $appDir 'logs'
    $expectedCore = Join-Path $appDir 'runtime\dotnet\shared\Microsoft.NETCore.App'
    $started = $false
    $deadline = [DateTime]::UtcNow.AddSeconds(35)
    while ([DateTime]::UtcNow -lt $deadline) {
        $app.Refresh()
        if ($app.HasExited) { break }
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
        Write-Host "MFAAvalonia window: $($app.MainWindowTitle)"
        Get-ChildItem -LiteralPath $logDir -Filter '*.log' -File -ErrorAction SilentlyContinue |
            ForEach-Object { Get-Content -LiteralPath $_.FullName -Tail 12 }
        throw 'MFAAvalonia did not initialize from the standalone package.'
    }
} finally {
    if ($app -and -not $app.HasExited) {
        Stop-Process -InputObject $app
        $null = $app.WaitForExit(5000)
    }
    foreach ($name in $envNames) {
        [Environment]::SetEnvironmentVariable($name, $oldEnv[$name], 'Process')
    }
    $resolvedScratch = (Resolve-Path -LiteralPath $scratch).Path
    if ([IO.Path]::GetDirectoryName($resolvedScratch) -eq $testRoot -and
        [IO.Path]::GetFileName($resolvedScratch) -like 'e7m-portable-test-*') {
        Remove-Item -LiteralPath $resolvedScratch -Recurse -Force
    }
}
