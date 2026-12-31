@echo off
rem Windows: run.bat BASE_GDI [options of studio.py]
set HERE=%~dp0
if exist "%HERE%.venv\Scripts\python.exe" goto run
py -3 -m venv "%HERE%.venv" || python -m venv "%HERE%.venv" || exit /b 1
"%HERE%.venv\Scripts\python.exe" -m pip install -q -r "%HERE%requirements.txt" || (rmdir /s /q "%HERE%.venv" & exit /b 1)
:run
"%HERE%.venv\Scripts\python.exe" -B "%HERE%studio.py" %*
