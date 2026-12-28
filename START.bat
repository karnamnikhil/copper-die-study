@echo off
rem =====================================================================
rem  Opens the window of the die study. Needs Python 3 with the packages
rem  of requirements.txt. Command line instead: code\chain.py --help
rem =====================================================================
cd /d "%~dp0code"
start "" pythonw -B window.py
