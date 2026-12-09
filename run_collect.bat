@echo off
cd /d "%~dp0"
if not exist data mkdir data
.venv\Scripts\python -m trend.collect >> data\collect_console.log 2>&1
