@echo off
chcp 65001 >nul
title Сборка FitTrack_Admin_PC.exe
echo Установка PyInstaller...
pip install pyinstaller
echo Сборка EXE...
pyinstaller --noconfirm --onefile --windowed --name FitTrack_Admin_PC --add-data "ui;ui" FitTrack_Admin_PC.py
echo Готово! Файл лежит в папке dist\FitTrack_Admin_PC.exe
pause
