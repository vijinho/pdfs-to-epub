@echo off
REM launch-gui.bat — Windows launcher.
REM Resolves the script dir via %~dp0 so it works from any cwd, and picks the
REM pdfs-to-epub conda env's python (py launcher → env → legacy surya env)
REM instead of a generic python.

set "SCRIPT_DIR=%~dp0"

REM Resolve python: py launcher first, then the conda envs (pdfs-to-epub
REM preferred; surya only as a legacy fallback), then plain python.
set "PYTHON_EXE="
where py >nul 2>&1 && set "PYTHON_EXE=py"
if not defined PYTHON_EXE (
    for %%E in (pdfs-to-epub surya) do (
        if not defined PYTHON_EXE (
            for %%B in (miniconda3 anaconda3 miniforge3 mambaforge) do (
                if exist "%USERPROFILE%\%%B\envs\%%E\python.exe" set "PYTHON_EXE=%USERPROFILE%\%%B\envs\%%E\python.exe"
            )
        )
    )
)
if not defined PYTHON_EXE set "PYTHON_EXE=python"

echo launch-gui.bat: Windows GUI launcher is experimental (untested backend).
echo launch-gui.bat: using %PYTHON_EXE%
"%PYTHON_EXE%" "%SCRIPT_DIR%pdfs-to-epub-gui.py" %*
