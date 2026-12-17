@echo off
setlocal
pushd "%~dp0"

if not exist ".venv\Scripts\pythonw.exe" (
    echo First-time setup required. Running install.bat...
    call "%~dp0install.bat" --no-prompt
    if errorlevel 1 (
        pause
        popd
        exit /b 1
    )
)

start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0main.py"
popd
endlocal
exit /b 0
