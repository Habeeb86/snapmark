@echo off
setlocal EnableExtensions
pushd "%~dp0"

echo ============================================================
echo   SnapMark - Uninstaller
echo ============================================================
echo.

echo [1/2] Removing Desktop and Start Menu shortcuts...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\manage_shortcuts.ps1" -Action remove

echo [2/2] Removing local virtual environment (.venv)...
if exist ".venv" (
    rmdir /s /q ".venv"
)

echo.
echo Uninstall complete! You may now delete this folder safely.
echo.
pause
popd
endlocal
exit /b 0
