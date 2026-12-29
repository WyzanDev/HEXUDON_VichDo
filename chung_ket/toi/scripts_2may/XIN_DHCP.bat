@echo off
chcp 65001 >nul
title XIN DHCP mang BTC - may Phu
rem Bam khi muon xin lai IP cua BTC NGAY (vua cam day BTC, doi phong, mat mang BTC). KAI rot ~30 s roi tu noi lai.
set "THI=%~dp0PROCON_THI"
if not exist "%THI%\setup_phu.ps1" set "THI=%~dp0"
if "%THI:~-1%"=="\" set "THI=%THI:~0,-1%"
echo ======================================================================
echo  XIN DHCP: bo IP BTC dang ghim, xin IP moi cua BTC, ghim lai + giu 10.99.99.2 cho KAI
echo ======================================================================
type nul > "C:\Users\Public\procon_xin_dhcp.flag"
schtasks /run /tn PROCON_SETUP_PHU >nul 2>&1
if not errorlevel 1 goto cho
echo Chua co task PROCON_SETUP_PHU: Windows hoi quyen admin, bam Yes...
powershell -NoProfile -Command "Start-Process powershell -Verb RunAs -Wait -WindowStyle Hidden -ArgumentList '-NoProfile','-ExecutionPolicy','Bypass','-Command','& ''%THI%\setup_phu.ps1'' *> ''%THI%\setup_phu.log'''"
goto xong
:cho
echo Dang xin IP, toi da khoang 60 s...
powershell -NoProfile -Command "Start-Sleep 3; $t=0; while ((Get-ScheduledTask PROCON_SETUP_PHU).State -eq 'Running' -and $t -lt 120) { Start-Sleep 1; $t++ }"
:xong
type "%THI%\setup_phu.log"
echo.
echo Lay chung chi server thi + kiem tra nhanh...
wsl -d Ubuntu -u huy -- bash -lc "~/procon/btc_ca.sh; ~/procon/kiemtra_2may.sh | tail -3"
pause
