#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"

[ -f backend/.env ] || cp backend/.env.example backend/.env

if [ ! -f frontend/dist/index.html ]; then
  echo "[构建] 首次运行，安装依赖并构建前端..."
  (cd frontend && npm install --no-audit --no-fund && npm run build)
fi

IP=$(hostname -I 2>/dev/null | awk '{print $1}')
echo "本机访问: http://127.0.0.1:8000"
[ -n "$IP" ] && echo "手机访问: http://$IP:8000 （同一 WiFi）"
echo "接口文档: http://127.0.0.1:8000/docs"

cd backend
exec python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
