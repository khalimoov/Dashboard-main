@echo off
rem Zayavki IT: helper for the "send by e-mail" button (Lotus Notes). Installs once, for the current user, no admin rights.
rem Builds ZayavkiLotus.exe from the C# source appended by the server after the ::CS:: line (.NET Framework compiler
rem that ships with Windows) and registers zayavki-mail: links for it. Run with /u to remove.
chcp 65001 >nul
setlocal
set "D=%LOCALAPPDATA%\ZayavkiLotus"
if /i "%~1"=="/u" goto :remove

if not exist "%D%" mkdir "%D%"
del /q "%D%\send.ps1" 2>nul
powershell -NoProfile -ExecutionPolicy Bypass -Command "$t = [IO.File]::ReadAllText('%~f0', [Text.Encoding]::UTF8); $i = $t.LastIndexOf('::CS::'); [IO.File]::WriteAllText('%D%\ZayavkiLotus.cs', $t.Substring($i + 6).TrimStart(), (New-Object Text.UTF8Encoding $true))"
if errorlevel 1 goto :fail

rem Lotus Notes is 32-bit: build an x86 program, otherwise its automation objects are not visible
set "CSC=%WINDIR%\Microsoft.NET\Framework\v4.0.30319\csc.exe"
if not exist "%CSC%" goto :nocsc
"%CSC%" -nologo -codepage:65001 -target:winexe -platform:x86 -out:"%D%\ZayavkiLotus.exe" "%D%\ZayavkiLotus.cs" >"%D%\build.log" 2>&1
if errorlevel 1 (type "%D%\build.log" & goto :fail)

reg add "HKCU\Software\Classes\zayavki-mail" /ve /d "URL:Zayavki - Lotus Notes" /f >nul || goto :fail
reg add "HKCU\Software\Classes\zayavki-mail" /v "URL Protocol" /d "" /f >nul || goto :fail
reg add "HKCU\Software\Classes\zayavki-mail\DefaultIcon" /ve /d "\"%D%\ZayavkiLotus.exe\",0" /f >nul
reg add "HKCU\Software\Classes\zayavki-mail\shell\open\command" /ve /d "\"%D%\ZayavkiLotus.exe\" \"%%1\"" /f >nul || goto :fail

echo.
echo Готово. Кнопка «Отправить по почте» в заявке теперь открывает новое письмо Lotus Notes с PDF заявки.
echo При первом нажатии браузер спросит, открыть ли «Mercury — письмо в Lotus Notes»:
echo отметьте «Всегда разрешать» и нажмите «Открыть».
echo.
echo Удалить помощник: запустите этот файл с параметром /u
pause
exit /b 0

:nocsc
echo.
echo Не найден компилятор .NET Framework 4 (%CSC%) — он входит в Windows 10 и 11.
goto :fail

:remove
reg delete "HKCU\Software\Classes\zayavki-mail" /f >nul 2>&1
rmdir /s /q "%D%" 2>nul
echo Помощник удалён.
pause
exit /b 0

:fail
echo.
echo Не удалось установить помощник. Сделайте снимок этого окна и пришлите.
pause
exit /b 1
