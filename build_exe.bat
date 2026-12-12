@echo off
setlocal
title Build VNC AutoTyper.exe
cd /d "%~dp0"
call "%~dp0_findpy.bat" || goto :nopy
:havepy
set "OUT=%~dp0dist"
set "WORK=%TEMP%\vnc_autotyper_build"
echo ==================================================
echo   Build VNC AutoTyper.exe
echo   Python : %PY%
echo ==================================================
echo.
echo [1/3] Cai thu vien (customtkinter, psutil, pyinstaller)...
%PY% -m pip install --user -q -r requirements.txt pyinstaller || goto :err
echo [2/3] Dong goi thanh 1 file .exe (mat khoang 1-2 phut)...
taskkill /im "VNC AutoTyper.exe" /f >nul 2>&1
%PY% -m PyInstaller --noconfirm --clean --onefile --windowed --log-level WARN ^
  --name "VNC AutoTyper" --icon "%~dp0icon.ico" --add-data "%~dp0icon.ico;." ^
  --collect-data customtkinter --distpath "%OUT%" --workpath "%WORK%" --specpath "%WORK%" ^
  "%~dp0vnc_autotyper.py" || goto :err
echo [3/3] Don dep file tam...
rmdir /s /q "%WORK%" >nul 2>&1
echo.
echo ==================================================
echo   XONG! File exe nam o:
for %%F in ("%OUT%\VNC AutoTyper.exe") do echo   %%~fF
echo   Co the copy file nay sang may khac, khong can cai Python.
echo ==================================================
explorer /select,"%OUT%\VNC AutoTyper.exe"
pause
exit /b 0
:err
echo.
echo Loi khi build. Chup man hinh doan loi phia tren de kiem tra.
pause
exit /b 1

:nopy
:havepy
echo Dung Python: %PY%
echo [1/2] Cai thu vien...
%PY% -m pip install --user -r requirements.txt pyinstaller || goto :err
echo [2/2] Dong goi .exe...
%PY% -m PyInstaller --noconfirm --onefile --windowed --name "VNC AutoTyper" --icon icon.ico --add-data "icon.ico;." --collect-data customtkinter vnc_autotyper.py || goto :err
echo.
echo Xong! File: %~dp0dist\VNC AutoTyper.exe
explorer "%~dp0dist"
pause
exit /b 0
:err
echo.
echo Loi khi build. Chup man hinh doan loi phia tren de kiem tra.
pause
exit /b 1

:nopy
echo.
echo  Khong tim thay Python tren may.
echo  Co the cai tu dong bang winget (Python 3.12, chi cho user hien tai, khong can Admin).
choice /c YN /m " Cai Python ngay"
if errorlevel 2 goto :manual
winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
if errorlevel 1 goto :manual
call "%~dp0_findpy.bat" && goto :havepy
:manual
echo.
echo  Hay tai Python tai https://www.python.org/downloads/
echo  Khi cai, NHO tick "Add python.exe to PATH" va giu muc "tcl/tk and IDLE".
echo  Cai xong thi chay lai file nay.
pause
exit /b 1
