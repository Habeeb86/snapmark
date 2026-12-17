@echo off
setlocal EnableExtensions EnableDelayedExpansion
pushd "%~dp0"

set "NO_PROMPT=0"
if /I "%~1"=="--no-prompt" set "NO_PROMPT=1"

echo ============================================================
echo   SnapMark - Screen Capture and Object Annotator Installer
echo ============================================================
echo.

REM 1. Locate Python 3.10+
set "PYTHON_CMD="

where py >nul 2>&1
if errorlevel 1 goto :check_python_exe
py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if not errorlevel 1 (
    set "PYTHON_CMD=py -3"
    goto :found_python
)

:check_python_exe
where python >nul 2>&1
if errorlevel 1 goto :python_not_found
python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if not errorlevel 1 (
    set "PYTHON_CMD=python"
    goto :found_python
)

:python_not_found
echo [ERROR] Python 3.10 or newer was not found on this PC.
echo.
echo Please install Python 3.10+ first, then run install.bat again:
echo   Option 1: Download from https://www.python.org/downloads/
echo             Check "Add Python to PATH" during setup.
echo   Option 2: Run in PowerShell:
echo             winget install Python.Python.3.12
echo.
if "%NO_PROMPT%"=="0" pause
popd
exit /b 1

:found_python
for /f "delims=" %%V in ('%PYTHON_CMD% -c "import sys; print(sys.version.split()[0])"') do set "PY_VER=%%V"
echo [1/4] Found Python %PY_VER% (%PYTHON_CMD%)

REM 2. Create local virtual environment
echo [2/4] Creating local virtual environment (.venv)...
if not exist ".venv\Scripts\python.exe" (
    %PYTHON_CMD% -m venv ".venv"
    if errorlevel 1 (
        echo [ERROR] Failed to create virtual environment.
        if "%NO_PROMPT%"=="0" pause
        popd
        exit /b 1
    )
) else (
    echo       Existing .venv detected - reusing it.
)

REM 3. Install dependencies
echo [3/4] Installing required packages (PyQt6)...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 (
    echo.
    echo [ERROR] Failed to install dependencies. Please check your internet connection.
    if "%NO_PROMPT%"=="0" pause
    popd
    exit /b 1
)

REM 4. Create Desktop and Start Menu shortcuts
set "APP_DIR=%CD%"
if "%SNAPMARK_SKIP_SHORTCUTS%"=="1" goto :after_shortcuts
echo [4/4] Creating Desktop and Start Menu shortcuts...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\manage_shortcuts.ps1" -Action create -AppDir "%APP_DIR%"
:after_shortcuts

echo.
echo ============================================================
echo   Installation Complete!
echo ============================================================
echo   - Launch from the "SnapMark" icon on your Desktop / Start Menu
echo   - Or double-click run.bat inside this folder
echo   - Run uninstall.bat to remove shortcuts and .venv
echo ============================================================
echo.

if "%NO_PROMPT%"=="0" (
    set /p "LAUNCH=Launch SnapMark now? (Y/N): "
    if /I "!LAUNCH!"=="Y" (
        start "" ".venv\Scripts\pythonw.exe" "%APP_DIR%\main.py"
    )
)

popd
endlocal
exit /b 0
