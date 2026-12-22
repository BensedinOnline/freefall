@echo off
rem Install the enhanced Freefall: Python packages, the Windows client, the tray
rem (Start menu, starts with Windows) and the Freefall tools for Claude Code.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install-enhanced.ps1" -Tray -StartWithWindows -McpForClaude
if errorlevel 1 (echo. & echo The install did not finish: see the message above.) else (echo. & echo Freefall is installed. Press Ctrl+Alt+Space to ask, Ctrl+Alt+V to speak.)
pause
