@echo off
REM launch-gui.bat — Windows launcher (STUB: untested backend, see ROADMAP D1).
REM The GUI (pdfs-to-epub-gui.py) is developed and verified on Linux; the
REM Windows backend is experimental. Run from a Python install instead:
REM   python pdfs-to-epub-gui.py

echo launch-gui.bat: Windows GUI launcher is experimental (see ROADMAP.md D1).
echo Falling back to the Python entry point: python pdfs-to-epub-gui.py
python pdfs-to-epub-gui.py %*
