@echo off
chcp 65001 >nul
cd /d "%~dp0" || exit /b 1
title Районы Москвы
set "envdir=%LOCALAPPDATA%\vkr\server-env"
set "pyexe=%envdir%\Scripts\python.exe"
if not exist "%pyexe%" python -m venv "%envdir%"
if not exist "%pyexe%" goto error
"%pyexe%" -c "import fastapi, uvicorn, shapely, argon2, email_validator" 2>nul
if errorlevel 1 (
    "%pyexe%" -m pip install -r backend\requirements.txt || goto error
)
"%pyexe%" launch.py %*
if not errorlevel 1 exit /b 0
:error
echo Не удалось запустить сайт. Проверьте сообщения выше.
pause
exit /b 1
