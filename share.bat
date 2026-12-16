@echo off
chcp 65001 >nul
cd /d "%~dp0"
setlocal enabledelayedexpansion

set "CLOUDFLARED=backend\tools\cloudflared.exe"
set "GHURL=https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"
set "MIRROR1=https://gh-proxy.com/%GHURL%"
set "MIRROR2=%GHURL%"
set "MIRROR3=https://ghfast.top/%GHURL%"
set "PROBE=%TEMP%\zb_probe.txt"

echo ========================================
echo   公网访问（手机用流量也能打开）
echo ========================================
echo.

if not exist "backend\tools" mkdir "backend\tools" >nul 2>&1

if not exist "%CLOUDFLARED%" (
  echo [准备] 首次使用，正在下载 cloudflared，约 30MB，请稍等...

  echo       源 1/3：镜像加速
  powershell -NoProfile -Command "try { [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -Uri '%MIRROR1%' -OutFile '%CLOUDFLARED%' -UseBasicParsing; 'ok' } catch { 'fail' }" >nul 2>&1

  if not exist "%CLOUDFLARED%" (
    echo       源 2/3：GitHub 直连
    powershell -NoProfile -Command "try { [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -Uri '%MIRROR2%' -OutFile '%CLOUDFLARED%' -UseBasicParsing; 'ok' } catch { 'fail' }" >nul 2>&1
  )

  if not exist "%CLOUDFLARED%" (
    echo       源 3/3：备用镜像
    powershell -NoProfile -Command "try { [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -Uri '%MIRROR3%' -OutFile '%CLOUDFLARED%' -UseBasicParsing; 'ok' } catch { 'fail' }" >nul 2>&1
  )

  rem 下到错误页也会生成文件，必须校验体积，否则后面报"不是有效的 Win32 应用"
  if exist "%CLOUDFLARED%" (
    powershell -NoProfile -Command "if((Get-Item '%CLOUDFLARED%').Length -gt 5000000){'ok'}else{'small'}" > "%PROBE%" 2>nul
    set /p SIZE=<"%PROBE%"
    if not "!SIZE!"=="ok" (
      del "%CLOUDFLARED%" >nul 2>&1
    )
  )

  if not exist "%CLOUDFLARED%" (
    echo.
    echo [失败] 三个源都没下载成功。
    echo        请手动下载后放到这个位置：
    echo        %CD%\%CLOUDFLARED%
    echo        下载地址（浏览器打开）：%GHURL%
    echo.
    pause
    exit /b 1
  )
  echo [完成] cloudflared 已就绪
)

echo [检查] 本地服务是否在运行...
powershell -NoProfile -Command "try { $r=Invoke-WebRequest -Uri 'http://127.0.0.1:8000/api/health' -UseBasicParsing -TimeoutSec 4; if($r.StatusCode -eq 200){'200'}else{'ERR'} } catch { 'ERR' }" > "%PROBE%" 2>nul
set /p HEALTH=<"%PROBE%"
if not "%HEALTH%"=="200" (
  echo.
  echo [停止] 检测不到 8000 端口的服务。
  echo        请先运行 start.bat 启动系统，再运行本脚本。
  echo.
  pause
  exit /b 1
)
echo [通过] 服务在线

echo [检查] 访问口令是否已启用...
powershell -NoProfile -Command "try { $s=(Invoke-WebRequest -Uri 'http://127.0.0.1:8000/api/auth/status' -UseBasicParsing -TimeoutSec 4).Content | ConvertFrom-Json; if($s.enabled){'YES'}else{'NO'} } catch { 'ERR' }" > "%PROBE%" 2>nul
set /p PINON=<"%PROBE%"
del "%PROBE%" >nul 2>&1

if not "%PINON%"=="YES" (
  echo.
  echo ============================================================
  echo  [已阻止] 还没有设置访问口令
  echo.
  echo  公网地址一旦生成，任何拿到链接的人都能看到你的学习数据，
  echo  也能改题库、删错题。所以这里不给裸奔的机会。
  echo.
  echo  请先打开   http://127.0.0.1:8000/settings
  echo  在「访问口令」里设置一个 4-6 位口令，再重新运行本脚本。
  echo ============================================================
  echo.
  pause
  exit /b 1
)
echo [通过] 口令已启用

echo.
echo ============================================================
echo  正在建立隧道，请等 5-15 秒...
echo.
echo  下面日志里出现的那行  https://xxxx.trycloudflare.com
echo  就是手机访问地址，复制到手机浏览器打开即可。
echo.
echo  地址每次重启都会变，只在本次窗口开着时有效。
echo  关闭窗口 = 立刻断开公网访问（本机访问不受影响）。
echo ============================================================
echo.

"%CLOUDFLARED%" tunnel --url http://127.0.0.1:8000

echo.
echo 隧道已关闭。
pause
