@echo off
rem ---- Tim Python that (bo qua alias Microsoft Store). Dat bien PY va PYW.
set "PY="
set "PYW="
py -3 -c "import tkinter" >nul 2>&1 && (set "PY=py -3" & set "PYW=pyw -3" & exit /b 0)
python -c "import tkinter" >nul 2>&1 && (set "PY=python" & set "PYW=pythonw" & exit /b 0)
python3 -c "import tkinter" >nul 2>&1 && (set "PY=python3" & set "PYW=pythonw" & exit /b 0)
for /d %%D in ("%LocalAppData%\Programs\Python\Python3*" "%ProgramFiles%\Python3*" "C:\Python3*" "%UserProfile%\anaconda3" "%UserProfile%\miniconda3" "%ProgramData%\anaconda3" "%ProgramData%\miniconda3") do (
  if exist "%%~D\python.exe" (
    "%%~D\python.exe" -c "import tkinter" >nul 2>&1 && (set PY="%%~D\python.exe"& set PYW="%%~D\pythonw.exe"& exit /b 0)
  )
)
exit /b 1
