@echo off
chcp 65001 >nul
setlocal EnableExtensions
title IT-Portal
rem Запуск IT-Portal на Windows (для проверки; рабочий сервер — Linux, см. deploy\install.sh).
rem Первый раз: создаёт .venv и ставит библиотеки, затем — база (manage.py setup-db). Окно не закрывается при ошибке.
pushd "%~dp0" || (echo Не удалось перейти в папку %~dp0 & goto :fail)

set "PY="
py -3 -c "import sys" >nul 2>&1 && set "PY=py -3"
if not defined PY ( python -c "import sys" >nul 2>&1 && set "PY=python" )
if not defined PY (
  echo [ОШИБКА] Python не найден. Установите Python 3.12+ с python.org, отметьте "Add python.exe to PATH".
  goto :fail
)

if not exist ".venv\Scripts\python.exe" (
  echo Создаю окружение .venv и ставлю библиотеки...
  %PY% -m venv .venv || goto :fail
  ".venv\Scripts\python.exe" -m pip install -q -r requirements.txt || goto :fail
)
set "VPY=.venv\Scripts\python.exe"

if not exist config.ini (
  echo.
  echo Нет config.ini — заводим базу PostgreSQL. Понадобится пароль суперпользователя postgres
  echo ^(тот, что задавали при установке PostgreSQL^). Он нигде не сохраняется.
  "%VPY%" manage.py setup-db || goto :fail
)

rem Брандмауэр Windows: коллеги по сети заходят на порт сайта, а новые сообщения чата получают с порта доставки
rem (оба — из config.ini). Правило — только входящие, сеть домена и частная. Добавить его может только администратор
set "PORTS="
for /f "usebackq delims=" %%p in (`%VPY% -c "from portal.config import Config as C; c=C(); print(','.join(str(p) for p in (c.port, c.chat_events_port) if p) if c.host not in ('127.0.0.1','localhost') else '')"`) do set "PORTS=%%p"
if defined PORTS (
  netsh advfirewall firewall show rule name="IT-Portal %PORTS%" >nul 2>&1
  if errorlevel 1 (
    net session >nul 2>&1
    if errorlevel 1 (
      echo [!] Порты %PORTS% закрыты брандмауэром — с других компьютеров сайт и чат не откроются.
      echo     Один раз запустите этот файл правой кнопкой - "Запуск от имени администратора".
    ) else (
      netsh advfirewall firewall add rule name="IT-Portal %PORTS%" dir=in action=allow protocol=TCP localport=%PORTS% profile=domain,private >nul ^
        && echo Брандмауэр: открыты порты %PORTS% для локальной сети
    )
  )
)

echo.
echo Открывайте в браузере http://localhost:ПОРТ — порт в строке ниже. Первый вход: admin / admin
echo Чтобы остановить — закройте это окно или нажмите Ctrl+C.
echo.
"%VPY%" run.py
if errorlevel 1 goto :fail
popd
exit /b 0

:fail
echo.
echo Сделайте снимок этого окна и пришлите — разберёмся.
pause
popd
exit /b 1
