@echo off
chcp 65001 >nul
cd /d "%~dp0"
python make_ico.py
python -m PyInstaller --noconfirm --clean --onefile --noconsole ^
  --name "GitHub账号切换器" ^
  --add-data "webui.html;." ^
  --icon "app.ico" ^
  main.py
echo.
echo 打包完成: dist\GitHub账号切换器.exe
pause
