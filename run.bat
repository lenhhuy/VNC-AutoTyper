@echo off
setlocal
cd /d "%~dp0"
call "%~dp0_findpy.bat" || goto :nopy
:havepy
%PY% -c "import customtkinter, psutil" >nul 2>&1 || (
  echo Dang cai thu vien lan dau...
  %PY% -m pip install --user -r requirements.txt || (echo Loi khi cai thu vien. & pause & exit /b 1)
)
start "" %PYW% "%~dp0vnc_autotyper.py"
exit /b 0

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
