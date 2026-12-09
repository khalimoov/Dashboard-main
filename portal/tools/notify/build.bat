@echo off
rem Сборка программы уведомлений IT-Portal (Notify.cs) компилятором C#, который есть в каждой Windows (.NET Framework 4).
rem Результат — itportal-notify.exe рядом с этим файлом: его отдаёт «Администрирование → Программы»
rem (portal/tools/__init__.py) и меню «Уведомления на компьютер». Собирать на любом компьютере с Windows;
rem на сервер (в том числе Linux) переносится готовый exe вместе с порталом.
setlocal
chcp 65001 >nul
cd /d "%~dp0"
set CSC=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe
if not exist "%CSC%" set CSC=%WINDIR%\Microsoft.NET\Framework\v4.0.30319\csc.exe
if not exist "%CSC%" (echo Не найден csc.exe ^(.NET Framework 4^) & exit /b 1)
"%CSC%" /nologo /target:winexe /optimize+ /codepage:65001 /win32icon:..\..\static\favicon.ico ^
  /out:itportal-notify.exe ^
  /r:System.dll /r:System.Drawing.dll /r:System.Windows.Forms.dll /r:System.Security.dll /r:System.Web.Extensions.dll ^
  Notify.cs
if errorlevel 1 exit /b 1
echo Готово: portal\tools\notify\itportal-notify.exe
