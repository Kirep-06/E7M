@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0.." || exit /b 1

set "AGENT_PYTHON=python.exe"
for %%P in ("python\python.exe" "%E7M_PYTHON%" "%M7A_PYTHON%" ".venv\Scripts\python.exe" "venv\Scripts\python.exe" "..\.venv\Scripts\python.exe" "..\venv\Scripts\python.exe") do (
    if not "%%~P"=="" if exist "%%~P" (
        set "AGENT_PYTHON=%%~fP"
        goto run
    )
)
where.exe /q python.exe || (
    >&2 echo Agent Python was not found. Set E7M_PYTHON or install the full portable package.
    exit /b 1
)

:run
"%AGENT_PYTHON%" "%~dp0main.py" %*
exit /b %errorlevel%
