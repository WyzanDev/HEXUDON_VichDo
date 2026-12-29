@echo off
chcp 65001 >nul
title BAT DAU THI - may Phu (de cua so nay mo suot buoi thi)
rem File setup nam trong thu muc PROCON_THI canh file nay (Desktop\PROCON_THI); neu khong co thi dung chinh thu muc nay
set "THI=%~dp0PROCON_THI"
if not exist "%THI%\setup_phu.ps1" set "THI=%~dp0"
if "%THI:~-1%"=="\" set "THI=%THI:~0,-1%"
echo ======================================================================
echo  BAT DAU THI 2 MAY: Phu (ALNS + trong tai) + KAI (HEXA4U) qua LAN
echo  Huong dan lenh thi: HUONG_DAN_THI.md tren Desktop
echo ======================================================================
echo [1/2] Card mang, gio, ten server (Windows hoi quyen admin: bam Yes)...
powershell -NoProfile -Command "Start-Process powershell -Verb RunAs -Wait -WindowStyle Hidden -ArgumentList '-NoProfile','-ExecutionPolicy','Bypass','-Command','& ''%THI%\setup_phu.ps1'' *> ''%THI%\setup_phu.log'''"
type "%THI%\setup_phu.log"
echo.
echo [2/2] Ubuntu: bat may KAI, duong ham, kiem tra, giu ket noi...
wsl -d Ubuntu -u huy -- bash -lc "~/procon/phu_thi.sh"
pause
