@echo off
setlocal
title Push VNC AutoTyper len GitHub
cd /d "%~dp0"
where git >nul 2>&1 || (echo Chua cai Git. Cai bang lenh: winget install --id Git.Git -e & echo Hoac tai tai https://git-scm.com/download/win & pause & exit /b 1)
if exist "ci\build.yml" (
  if not exist ".github\workflows" mkdir ".github\workflows"
  move /y "ci\build.yml" ".github\workflows\build.yml" >nul
  rmdir "ci" 2>nul
)
if not exist ".github\workflows\build.yml" (echo Thieu file .github\workflows\build.yml & pause & exit /b 1)
if not exist ".git" git init -b main
git config user.name >nul 2>&1 || git config user.name "lenhhuy"
git config user.email >nul 2>&1 || git config user.email "lenhhuy@users.noreply.github.com"
git add -A
git diff --cached --quiet || git commit -m "VNC AutoTyper v2.0"
git remote remove origin >nul 2>&1
git remote add origin https://github.com/lenhhuy/VNC-AutoTyper.git
echo Dang day code len GitHub (co the hien cua so dang nhap GitHub)...
git push -u origin main || goto :err
git tag -f v2.0
git push -f origin v2.0 || goto :err
echo.
echo XONG! GitHub dang build file .exe, khoang 3-5 phut sau xem tai:
echo   https://github.com/lenhhuy/VNC-AutoTyper/releases
start "" https://github.com/lenhhuy/VNC-AutoTyper/actions
pause
exit /b 0
:err
echo Loi khi push. Chup man hinh doan loi phia tren de kiem tra.
pause
exit /b 1
