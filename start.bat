@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ========================================
echo   2027 广东专升本 AI 备考系统
echo ========================================

if not exist "backend\.env" (
  copy "backend\.env.example" "backend\.env" >nul
  echo [初始化] 已生成 backend\.env，AI 密钥请在这里填
)

if not exist "frontend\dist\index.html" (
  echo [构建] 首次运行，正在安装前端依赖并构建，请稍等...
  pushd frontend
  call npm install --no-audit --no-fund
  call npm run build
  popd
)

for /f "delims=" %%i in ('powershell -NoProfile -Command "(Get-NetIPAddress -AddressFamily IPv4 ^| Where-Object {$_.IPAddress -notlike '127.*' -and $_.PrefixOrigin -ne 'WellKnown'} ^| Select-Object -First 1).IPAddress"') do set LOCALIP=%%i

echo.
echo 本机访问:   http://127.0.0.1:8000
if defined LOCALIP echo 手机访问:   http://%LOCALIP%:8000  ^(需连同一 WiFi^)
echo 手机用流量: 另开一个窗口运行 share.bat ^(需先启用访问口令^)
echo 接口文档:   http://127.0.0.1:8000/docs
echo.
echo 按 Ctrl+C 停止服务
echo.

cd backend
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
pause
