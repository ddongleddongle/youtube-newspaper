@echo off
cd /d "%~dp0"
if not exist data mkdir data
.venv\Scripts\python -m trend.collect 2>> data\collect_console.log
