@echo off
chcp 65001 >nul
rem Горизонт — автономный запуск (Windows). Нужен только Python 3.12–3.14 с python.org (галочка "Add to PATH").
cd /d "%~dp0"
if "%PORT%"=="" set PORT=8000
where py >nul 2>nul && (set PY=py -3) || (set PY=python)
if not exist .venv\Scripts\python.exe (
  echo ==^> Создаю окружение Python
  %PY% -m venv .venv || (echo Установите Python 3.12+ с https://www.python.org/downloads/ & pause & exit /b 1)
)
if not exist .venv\.installed (
  echo ==^> Устанавливаю пакеты
  .venv\Scripts\python -m pip install -q --no-index --find-links wheels -r requirements-standalone.txt || .venv\Scripts\python -m pip install -q -r requirements-standalone.txt || (pause & exit /b 1)
  type nul > .venv\.installed
)
set DJANGO_SETTINGS_MODULE=config.settings.standalone
.venv\Scripts\python manage.py migrate --noinput -v 0
.venv\Scripts\python manage.py build_locale >nul
for /f %%i in ('.venv\Scripts\python manage.py shell -c "from apps.accounts.models import User;print(User.objects.filter(is_superuser=True).count())"') do set ADMINS=%%i
if "%ADMINS%"=="0" (
  echo.
  echo ==^> Первый запуск: создайте главного администратора
  .venv\Scripts\python manage.py createsuperuser
  .venv\Scripts\python manage.py shell -c "from apps.accounts.models import User;User.objects.filter(is_superuser=True).update(role='admin')"
  set /p DEMO=Загрузить демо-данные? [y/N] 
)
if /i "%DEMO%"=="y" .venv\Scripts\python manage.py seed_demo
echo.
echo ==============================================
echo   Горизонт запущен:  http://127.0.0.1:%PORT%
echo   Остановить: Ctrl+C
echo ==============================================
start "" http://127.0.0.1:%PORT%
.venv\Scripts\python manage.py runserver 127.0.0.1:%PORT%
