@echo off
rem Abre Chrome con el perfil del bot para iniciar sesion en TikTok a mano (para el bot mientras tanto).
rem Si se abre desde la carpeta original (p. ej. Descargas), el instalador se fue a la copia segura y aqui no
rem hay .venv: se recurre a uv, como desinstalar.bat (auditoria #27). Iniciar sesion solo usa la carpeta de
rem datos y el servicio del bot, asi que da igual desde que copia de la carpeta se abra.
cd /d "%~dp0.."
set "PATH=%USERPROFILE%\.local\bin;%PATH%"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -m bot iniciar-sesion
  goto fin
)
where uv >nul 2>nul
if errorlevel 1 goto sin_instalar
uv run --frozen --no-dev python -m bot iniciar-sesion
goto fin

:sin_instalar
echo El bot aun no esta instalado en esta computadora: abre primero WINDOWS\INSTALAR.

:fin
echo.
pause
