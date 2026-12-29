@echo off
rem Lay de, chay loi giai va gui: tuong duong "python sol.py -g -s" trong thu muc room.
cd /d "%~dp0"
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
python sol.py -g -s
set CODE=%ERRORLEVEL%
echo.
echo Ma thoat: %CODE%  (0 da gui, 1 khong gui, 2 loi config, 3 bi tu choi, 4 khong ro)
pause
exit /b %CODE%
