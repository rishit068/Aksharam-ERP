@echo off
title Pacific Retail ERP — Dispatch Scanner
cd /d "%~dp0"

echo ================================================
echo   Pacific Retail ERP -- Dispatch Scanner
echo ================================================

:: ── Backup database ──────────────────────────────────────────────────────────
if not exist backups mkdir backups
if exist db.sqlite3 (
    for /f "tokens=2 delims==" %%I in ('wmic os get localdatetime /value') do set DT=%%I
    set TS=%DT:~0,8%_%DT:~8,6%
    copy db.sqlite3 "backups\db_backup_%TS%.sqlite3" >nul
    echo [OK] Database backed up to backups\db_backup_%TS%.sqlite3

    :: Prune backups keeping latest 30
    for /f "skip=30 delims=" %%F in ('dir /b /o-d backups\db_backup_*.sqlite3 2^>nul') do del "backups\%%F"
    echo [OK] Old backups pruned (keeping latest 30)
) else (
    echo      No database yet -- will be created on first run
)

:: ── Apply migrations ─────────────────────────────────────────────────────────
echo.
echo Applying database migrations...
python manage.py migrate --run-syncdb

:: ── Create superuser if missing ───────────────────────────────────────────────
python -c "import os,django; os.environ.setdefault('DJANGO_SETTINGS_MODULE','pacificerp.settings'); django.setup(); from django.contrib.auth import get_user_model; U=get_user_model(); U.objects.filter(username='admin').exists() or (U.objects.create_superuser('admin','admin@pacificretail.local','admin') or print('[OK] Superuser created: admin / admin  <- CHANGE THIS!'))"

:: ── Print LAN address ─────────────────────────────────────────────────────────
echo.
echo ================================================
echo   Server starting on:
echo     This computer : http://127.0.0.1:8000
for /f "tokens=2 delims=:" %%a in ('ipconfig ^| findstr /i "IPv4"') do (
    set LAN_IP=%%a
    goto :found_ip
)
:found_ip
if defined LAN_IP (
    set LAN_IP=%LAN_IP: =%
    echo     Phones on WiFi: http://%LAN_IP%:8000
)
echo.
echo   Admin panel  : http://127.0.0.1:8000/admin
echo   Login: admin / admin  (change this!)
echo ================================================
echo.
echo Press Ctrl+C to stop the server.
echo.

python manage.py runserver 0.0.0.0:8000
pause
