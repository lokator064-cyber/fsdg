@echo off
chcp 65001 >nul
title FitTrack Admin PC
python FitTrack_Admin_PC.py
if errorlevel 1 (
    echo.
    echo Python 3 не найден. Установите Python 3 с https://www.python.org/downloads/
    pause
)
