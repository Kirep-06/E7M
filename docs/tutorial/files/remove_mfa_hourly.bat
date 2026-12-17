@echo off
chcp 65001 >nul
title Remove MFA Hourly Task
set "SELF_BAT=%~f0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "& ([ScriptBlock]::Create(((Get-Content -LiteralPath $env:SELF_BAT -Raw -Encoding UTF8) -split '(?m)^#__PS_START__\r?$', 2)[1]))"
echo.
pause
exit /b

#__PS_START__
$ErrorActionPreference = 'Stop'
$taskName = 'E7M_MFA_Hourly'

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator
)

$task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if (-not $task) {
    Write-Host "[INFO] Task not found: $taskName (already removed)." -ForegroundColor Yellow
    exit 0
}

try {
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false -ErrorAction Stop
    $remaining = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
    if ($remaining) {
        throw "Task '$taskName' still exists after removal."
    }
    Write-Host "[OK] Task removed: $taskName" -ForegroundColor Green
} catch {
    if (-not $isAdmin) {
        Write-Host '[INFO] Elevation required to remove admin task, requesting UAC...' -ForegroundColor Yellow
        try {
            Start-Process -FilePath $env:SELF_BAT -Verb RunAs
            Write-Host '[INFO] Please check the elevated window for the final result.' -ForegroundColor Cyan
            exit 0
        } catch {
            Write-Host '[ERROR] Administrator elevation was cancelled or failed.' -ForegroundColor Red
            Write-Host 'Hint: Right-click this script and select "Run as administrator".' -ForegroundColor Yellow
            exit 1
        }
    }
    Write-Host "[ERROR] Failed to remove task: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
