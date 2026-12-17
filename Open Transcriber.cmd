@echo off
title Transcriber
"%~dp0venv\Scripts\python.exe" "%~dp0app.py" %*
if errorlevel 1 pause
