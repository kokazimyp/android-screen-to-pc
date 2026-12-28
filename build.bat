@echo off
rem Сборка PhoneScreen.exe (PyInstaller) и портативной папки dist\PhoneScreen
cd /d "%~dp0"

python -m PyInstaller --noconfirm --clean --onefile --noconsole --name PhoneScreen ^
  --icon "%~dp0app.ico" --collect-all customtkinter --collect-all pycaw --collect-all comtypes ^
  --distpath build_out\dist --workpath build_out\work --specpath build_out\spec main.py
if errorlevel 1 exit /b 1

if not exist "dist\PhoneScreen\tools" mkdir "dist\PhoneScreen\tools"
copy /y "build_out\dist\PhoneScreen.exe" "dist\PhoneScreen\" >nul
copy /y "app.ico" "dist\PhoneScreen\" >nul
xcopy /e /i /y "tools\scrcpy" "dist\PhoneScreen\tools\scrcpy" >nul

rem личные настройки (IP/порт телефона) не должны попадать в архив сборки
if exist "dist\PhoneScreen\settings.json" del /q "dist\PhoneScreen\settings.json"
if exist "dist\PhoneScreen-win64.zip" del /q "dist\PhoneScreen-win64.zip"
powershell -NoProfile -Command "Compress-Archive -Path 'dist\PhoneScreen' -DestinationPath 'dist\PhoneScreen-win64.zip' -CompressionLevel Optimal"

rmdir /s /q build_out

echo.
echo Готово: dist\PhoneScreen\PhoneScreen.exe
echo Архив:  dist\PhoneScreen-win64.zip
pause
