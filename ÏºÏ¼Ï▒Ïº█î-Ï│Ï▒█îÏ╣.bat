@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist .venv (
  echo در حال ساخت محيط مجازی Python...
  python -m venv .venv
)
call .venv\Scripts\activate
 echo در حال نصب پيش‌نيازها...
pip install -r requirements.txt
if errorlevel 1 pause & exit /b 1
 echo.
echo سامانه در حال اجراست. مرورگر را در آدرس http://127.0.0.1:8000 باز کنيد.
start http://127.0.0.1:8000
uvicorn main:app --host 127.0.0.1 --port 8000
pause
