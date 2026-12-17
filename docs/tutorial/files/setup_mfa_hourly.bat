@echo off
chcp 65001 >nul
title Setup MFA Hourly Task
set "SELF_BAT=%~f0"
set "SELF_DIR=%~dp0"
set "TARGET_EXE=%~1"
powershell.exe -NoProfile -ExecutionPolicy Bypass -STA -Command "& ([ScriptBlock]::Create(((Get-Content -LiteralPath $env:SELF_BAT -Raw -Encoding UTF8) -split '(?m)^#__PS_START__\r?$', 2)[1]))"
echo.
pause
exit /b

#__PS_START__
$ErrorActionPreference = 'Stop'
$taskName = 'E7M_MFA_Hourly'

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator
)
$runLevel = if ($isAdmin) { 'Highest' } else { 'Limited' }

Write-Host '============================================'
Write-Host '  MFA Hourly Task Setup'
Write-Host '============================================'
Write-Host ("  Mode: " + $(if ($isAdmin) { 'Administrator (Highest)' } else { 'Standard User (Limited)' }))
Write-Host '  Tip: Right-click -> Run as administrator if your emulator requires admin.'
Write-Host ''

$exePath = $null
if (-not [string]::IsNullOrWhiteSpace($env:TARGET_EXE)) {
    $exePath = $env:TARGET_EXE.Trim().Trim('"')
} else {
    $localCandidate = Join-Path $env:SELF_DIR 'MFAAvalonia.exe'
    if (Test-Path -LiteralPath $localCandidate -PathType Leaf) {
        Write-Host "Found MFAAvalonia.exe in current folder:"
        Write-Host "  $localCandidate"
        $ans = Read-Host 'Press Enter to use it, or type C to choose another file'
        if ([string]::IsNullOrWhiteSpace($ans) -or $ans.Trim().ToUpper() -ne 'C') {
            $exePath = $localCandidate
        }
    }
}

if (-not $exePath) {
    try {
        Add-Type -AssemblyName System.Windows.Forms
        $dlg = New-Object System.Windows.Forms.OpenFileDialog
        $dlg.Title = 'Select MFAAvalonia.exe'
        $dlg.Filter = 'MFAAvalonia.exe|MFAAvalonia.exe|Executable (*.exe)|*.exe|All Files (*.*)|*.*'
        $dlg.CheckFileExists = $true
        if ($dlg.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) {
            $exePath = $dlg.FileName
        } else {
            Write-Host '[CANCELLED] No file selected.' -ForegroundColor Yellow
            exit 0
        }
    } catch {
        $raw = Read-Host 'Paste/drag MFAAvalonia.exe path'
        $exePath = $raw.Trim().Trim('"')
    }
}

if (-not (Test-Path -LiteralPath $exePath -PathType Leaf)) {
    Write-Host "[ERROR] File not found: $exePath" -ForegroundColor Red
    exit 1
}

$exePath = (Resolve-Path -LiteralPath $exePath).Path
$workDir = Split-Path -Parent $exePath

if ($exePath -match '[^\x00-\x7F]') {
    Write-Host '[WARN] Path contains non-ASCII characters. Task Scheduler supports it,' -ForegroundColor Yellow
    Write-Host '       but an English-only folder path is recommended for MFA/Python stability.' -ForegroundColor Yellow
}

try {
    $userId = [Security.Principal.WindowsIdentity]::GetCurrent().Name
    $action = New-ScheduledTaskAction -Execute $exePath -WorkingDirectory $workDir
    $trigger = New-ScheduledTaskTrigger -Once -At '00:00' -RepetitionInterval (New-TimeSpan -Hours 1)
    $settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries

    $registerParams = @{
        TaskName    = $taskName
        Action      = $action
        Trigger     = $trigger
        Settings    = $settings
        Force       = $true
        ErrorAction = 'Stop'
    }
    if ($isAdmin) {
        $registerParams['Principal'] = New-ScheduledTaskPrincipal -UserId $userId -LogonType Interactive -RunLevel 'Highest'
    }

    Register-ScheduledTask @registerParams | Out-Null

    $verified = Get-ScheduledTask -TaskName $taskName -ErrorAction Stop
    if (-not $verified) {
        throw "Task '$taskName' was not found after registration."
    }

    Write-Host ''
    Write-Host "[OK] Task created: $taskName" -ForegroundColor Green
    Write-Host "  Exe  : $exePath"
    Write-Host "  Dir  : $workDir"
    Write-Host "  Level: $runLevel"
    Write-Host '  Rule : Every 1 hour from 00:00 (IgnoreNew / Battery allowed)'
} catch {
    Write-Host ''
    $errMsg = $_.Exception.Message
    if (-not $isAdmin) {
        Write-Host "[WARN] Standard user registration failed: $errMsg" -ForegroundColor Yellow
        Write-Host '[INFO] Requesting administrator elevation (UAC) to retry...' -ForegroundColor Yellow
        try {
            Start-Process -FilePath $env:SELF_BAT -ArgumentList "`"$exePath`"" -Verb RunAs
            Write-Host '[INFO] Please check the elevated window for the final result.' -ForegroundColor Cyan
            exit 0
        } catch {
            Write-Host '[ERROR] Administrator elevation was cancelled or failed.' -ForegroundColor Red
            Write-Host 'Hint: Right-click this script and select "Run as administrator".' -ForegroundColor Yellow
            exit 1
        }
    }
    Write-Host "[ERROR] Failed to register task: $errMsg" -ForegroundColor Red
    exit 1
}
