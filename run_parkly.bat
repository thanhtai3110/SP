@echo off
chcp 65001 >nul
echo ============================================
echo   Khoi dong may chu Parkly (http://127.0.0.1:8000/)
echo   Giu nguyen cua so nay khi su dung web.
echo   Nhan Ctrl+C de dung may chu.
echo ============================================
cd /d "%~dp0"
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py runserver --noreload
pause
