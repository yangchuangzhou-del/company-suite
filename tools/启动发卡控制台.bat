@echo off
chcp 65001 >nul
cd /d "%~dp0\.."
echo 正在启动 景芯智ERP 商业授权发卡控制台 (http://127.0.0.1:18888) ...
python tools\keygen_web.py --port 18888
pause
