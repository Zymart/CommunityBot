@echo off
setlocal
title CommunityBot - Discord community setup
cd /d "%~dp0"
python -X utf8 CommunityBot.py
if errorlevel 1 (
    echo.
    echo If Python is missing discord.py, run python -m pip install -r requirements.txt in this folder.
    pause
)
