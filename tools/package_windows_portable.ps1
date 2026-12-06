[CmdletBinding(DefaultParameterSetName = 'Full')]
param(
    [Parameter(Mandatory)]
    [string] $PackagePath,
    [string] $BuildPython = 'python',
    [string] $BuildDotnet = 'dotnet',
    [string] $VCRuntimeDirectory,
    [Parameter(Mandatory, ParameterSetName = 'Runtime')]
    [switch] $RuntimeOnly,
    [Parameter(Mandatory, ParameterSetName = 'Resources')]
    [switch] $ResourcesOnly
)

$ErrorActionPreference = 'Stop'
$package = (Resolve-Path -LiteralPath $PackagePath).Path

function Set-PortableAgentLauncher {
    $interfacePath = Join-Path $package 'interface.json'
    Remove-Item -LiteralPath (Join-Path $package 'agent\launch-windows.cmd') -Force -ErrorAction SilentlyContinue
    $interface = Get-Content -LiteralPath $interfacePath -Raw | ConvertFrom-Json -AsHashtable
    $interface.agent.child_exec = './python/python.exe'
    $interface.agent.child_args = @('./agent/main.py')
    $interface | ConvertTo-Json -Depth 100 | Set-Content -LiteralPath $interfacePath -Encoding utf8
}

if ($ResourcesOnly) {
    Set-PortableAgentLauncher
    return
}

$desktopDll = Join-Path $package 'MFAAvalonia.dll'
$runtimeConfigPath = Join-Path $package 'MFAAvalonia.runtimeconfig.json'
if (-not (Test-Path -LiteralPath $desktopDll -PathType Leaf)) {
    throw 'The staging folder does not contain MFAAvalonia.dll.'
}
$runtimeConfig = Get-Content -LiteralPath $runtimeConfigPath -Raw | ConvertFrom-Json
if ($runtimeConfig.runtimeOptions.tfm -ne 'net10.0' -or
    $runtimeConfig.runtimeOptions.framework.name -ne 'Microsoft.NETCore.App') {
    throw 'The staged MFAAvalonia uses a different .NET runtime. Review the portable runtime before upgrading MFAAvalonia.'
}

$BuildPython = (Get-Command $BuildPython -CommandType Application -TotalCount 1).Source
$BuildDotnet = (Get-Command $BuildDotnet -CommandType Application -TotalCount 1).Source
if (-not $VCRuntimeDirectory) {
    $vswhere = Join-Path ([Environment]::GetFolderPath('ProgramFilesX86')) 'Microsoft Visual Studio\Installer\vswhere.exe'
    $redistDll = & $vswhere -all -products '*' -find 'VC\Redist\MSVC\**\x64\Microsoft.VC*.CRT\msvcp140.dll' |
        ForEach-Object { Get-Item -LiteralPath $_ } |
        Sort-Object { $_.VersionInfo.FileVersionRaw } -Descending |
        Select-Object -First 1
    if (-not $redistDll) { throw 'The MSVC x64 redistributable files were not found in Visual Studio.' }
    $VCRuntimeDirectory = $redistDll.DirectoryName
}
$vcFiles = @(Get-ChildItem -LiteralPath $VCRuntimeDirectory -Filter '*.dll' -File)
$minimumVC = [version] '14.51.36231.0'
foreach ($required in 'msvcp140.dll', 'msvcp140_1.dll', 'vcruntime140.dll', 'vcruntime140_1.dll', 'concrt140.dll') {
    $dll = $vcFiles | Where-Object Name -eq $required
    if (-not $dll) { throw "The MSVC redistribution folder is missing $required." }
    if ($dll.VersionInfo.FileVersionRaw -lt $minimumVC) {
        throw "$required is $($dll.VersionInfo.FileVersionRaw). The portable package requires a verified runtime at or above $minimumVC."
    }
}
Write-Host "Bundling MSVC x64 runtime from $VCRuntimeDirectory"
$vcFiles | Where-Object Name -eq 'msvcp140.dll' | ForEach-Object { Write-Host "MSVC version: $($_.VersionInfo.FileVersionRaw)" }

$pythonVersion = '3.13.17'
$pythonHash = '9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38'
$dotnetVersion = '10.0.15'
$dotnetHash = '06f0bedd59ae4ac722ada805a6d6bbf605bcdc790c71f59b7003878072902b5cde5dec8c40c0baa81192660d4748e9d79afdbdcb0c0ea9d6b821d0a044c4c6dd'
$pythonDir = Join-Path $package 'python'
$dotnetDir = Join-Path $package 'runtime\dotnet'
if ((Test-Path -LiteralPath $pythonDir) -or (Test-Path -LiteralPath $dotnetDir)) {
    throw 'Package a fresh staging folder to avoid mixing runtimes between builds.'
}

function Expand-VerifiedRuntime {
    param($Uri, $ZipPath, $Destination, $Algorithm, $Hash)

    Invoke-WebRequest -Uri $Uri -OutFile $ZipPath -MaximumRetryCount 3 -ConnectionTimeoutSeconds 30 -OperationTimeoutSeconds 180
    if ((Get-FileHash -LiteralPath $ZipPath -Algorithm $Algorithm).Hash -ne $Hash) {
        throw "Checksum failed for $Uri."
    }
    Expand-Archive -LiteralPath $ZipPath -DestinationPath $Destination
}

$scratch = Join-Path ([System.IO.Path]::GetTempPath()) ('e7m-portable-build-' + [Guid]::NewGuid().ToString('N'))
$null = New-Item -ItemType Directory -Path $scratch
try {
    $pythonUrl = "https://www.python.org/ftp/python/$pythonVersion/python-$pythonVersion-embed-amd64.zip"
    $dotnetUrl = "https://builds.dotnet.microsoft.com/dotnet/Runtime/$dotnetVersion/dotnet-runtime-$dotnetVersion-win-x64.zip"
    Expand-VerifiedRuntime $pythonUrl (Join-Path $scratch 'python.zip') $pythonDir SHA256 $pythonHash
    Expand-VerifiedRuntime $dotnetUrl (Join-Path $scratch 'dotnet.zip') $dotnetDir SHA512 $dotnetHash

    # The embedded runtime ignores the system's Python settings and only uses these paths.
    @('python313.zip', '.', 'Lib\site-packages', '..\agent') |
        Set-Content -LiteralPath (Join-Path $pythonDir 'python313._pth') -Encoding ascii
    $sitePackages = Join-Path $pythonDir 'Lib\site-packages'
    $pipArguments = @(
        '-m', 'pip', '--isolated', 'install', '--disable-pip-version-check', '--no-compile', '--only-binary=:all:',
        '--platform', 'win_amd64', '--python-version', '3.13', '--implementation', 'cp', '--abi', 'cp313',
        '--target', $sitePackages,
        '--requirement', (Join-Path $PSScriptRoot 'requirements-portable-win-x64.txt')
    )
    & $BuildPython @pipArguments
    if ($LASTEXITCODE -ne 0) { throw 'Installing Python wheels into the package failed.' }

    # The portable Agent loads the same MaaFramework DLLs as the desktop app.
    $wheelBin = Join-Path $sitePackages 'maa\bin'
    $desktopBin = Join-Path $package 'runtimes\win-x64\native'
    $wheelDlls = @(Get-ChildItem -LiteralPath $wheelBin -Filter '*.dll' -File)
    if (-not ($wheelDlls | Where-Object Name -eq 'MaaAgentServer.dll')) {
        throw 'The maafw wheel no longer contains the expected Windows Agent Server.'
    }
    foreach ($dll in $wheelDlls) {
        $sharedDll = Join-Path $desktopBin $dll.Name
        if (-not (Test-Path -LiteralPath $sharedDll -PathType Leaf) -or
            (Get-FileHash -LiteralPath $dll.FullName).Hash -ne (Get-FileHash -LiteralPath $sharedDll).Hash) {
            throw "MaaFramework DLL differs between the staging directory and the Python wheel: $($dll.Name)."
        }
    }
    Remove-Item -LiteralPath $wheelDlls.FullName -Force

    # The Agent processes screenshot arrays and never opens video files or streams.
    Get-ChildItem -LiteralPath (Join-Path $sitePackages 'cv2') -Filter 'opencv_videoio_ffmpeg*_64.dll' -File |
        ForEach-Object { Remove-Item -LiteralPath $_.FullName -Force }

    # Create a GUI apphost for the existing upstream DLL. AppRelative excludes global
    # installations and DOTNET_ROOT from its runtime search.
    $project = Join-Path $scratch 'apphost'
    $published = Join-Path $scratch 'published'
    $env:DOTNET_GENERATE_ASPNET_CERTIFICATE = 'false'
    $env:DOTNET_CLI_TELEMETRY_OPTOUT = '1'
    & $BuildDotnet new console --framework net10.0 --no-restore --output $project
    if ($LASTEXITCODE -ne 0) { throw 'Creating the .NET apphost project failed.' }
    $publishArguments = @(
        'publish', $project, '--configuration', 'Release', '--runtime', 'win-x64', '--self-contained', 'false',
        '--output', $published, '-p:AssemblyName=MFAAvalonia', '-p:OutputType=WinExe',
        '-p:AppHostDotNetSearch=AppRelative', '-p:AppHostRelativeDotNet=runtime\dotnet'
    )
    $logoIcon = Join-Path (Split-Path $PSScriptRoot -Parent) 'assets\logo.ico'
    if (Test-Path -LiteralPath $logoIcon -PathType Leaf) {
        $publishArguments += "-p:ApplicationIcon=$logoIcon"
    }
    & $BuildDotnet @publishArguments
    if ($LASTEXITCODE -ne 0) { throw 'Publishing the package-local .NET apphost failed.' }
    Copy-Item -LiteralPath (Join-Path $published 'MFAAvalonia.exe') -Destination $package -Force
    Copy-Item -LiteralPath $vcFiles.FullName -Destination $package -Force
    Copy-Item -LiteralPath $vcFiles.FullName -Destination $pythonDir -Force

    if (-not $RuntimeOnly) { Set-PortableAgentLauncher }
} finally {
    $tempRoot = [System.IO.Path]::GetFullPath([System.IO.Path]::GetTempPath())
    $resolvedScratch = (Resolve-Path -LiteralPath $scratch).Path
    if ([System.IO.Path]::GetDirectoryName($resolvedScratch) -eq $tempRoot.TrimEnd('\') -and
        [System.IO.Path]::GetFileName($resolvedScratch) -like 'e7m-portable-build-*') {
        Remove-Item -LiteralPath $resolvedScratch -Recurse -Force
    }
}
