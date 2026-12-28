@echo off
REM launch-gui.bat — Windows launcher.
REM Resolves the script dir via %~dp0 so it works from any cwd, and picks the
REM pdfs-to-epub conda env's python (py launcher → env → legacy surya env)
REM instead of a generic python.

set "SCRIPT_DIR=%~dp0"

REM Resolve python: py launcher first, then the pdfs-to-epub conda env, then
REM the legacy surya env (older installs), then plain python.
set "PYTHON_EXE="
where py >nul 2>&1 && set "PYTHON_EXE=py"
if not defined PYTHON_EXE (
    for %%P in (
        "%USERPROFILE%\miniconda3\envs\pdfs-to-epub\python.exe"
        "%USERPROFILE%\anaconda3\envs\pdfs-to-epub\python.exe"
        "%USERPROFILE%\miniforge3\envs\pdfs-to-epub\python.exe"
        "%USERPROFILE%\mambaforge\envs\pdfs-to-epub\python.exe"
    ) do if exist "%%P" set "PYTHON_EXE=%%P"
)
if not defined PYTHON_EXE (
    for %%P in (
        "%USERPROFILE%\miniconda3\envs\surya\python.exe"
        "%USERPROFILE%\anaconda3\envs\surya\python.exe"
        "%USERPROFILE%\miniforge3\envs\surya\python.exe"
        "%USERPROFILE%\mambaforge\envs\surya\python.exe"
    ) do if exist "%%P" set "PYTHON_EXE=%%P"
)
if not defined PYTHON_EXE set "PYTHON_EXE=python"

echo launch-gui.bat: Windows GUI launcher is experimental (untested backend).
echo launch-gui.bat: using %PYTHON_EXE%
"%PYTHON_EXE%" "%SCRIPT_DIR%pdfs-to-epub-gui.py" %*