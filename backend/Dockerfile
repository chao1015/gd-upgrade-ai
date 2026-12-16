# 2027 广东专升本 AI 备考系统 —— 后端运行镜像
# 说明：
#  - 镜像里不带 .env（密钥由 docker compose 的 env_file 在运行时注入）
#  - 镜像里不带 data/ 与 logs/（宿主机卷挂载，保证数据持久化）
#  - gcc 用于 C 语言编程题判分（题库里该题型极少，装上备用）
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    TZ=Asia/Shanghai

WORKDIR /app

# 基础镜像为 Debian：先把 apt 源换成国内镜像，避免构建时拉 gcc 超时
RUN sed -i -E 's#https?://(deb|security)\.debian\.org#http://mirrors.aliyun.com#g' \
        /etc/apt/sources.list.d/debian.sources /etc/apt/sources.list 2>/dev/null || true

RUN apt-get update \
    && apt-get install -y --no-install-recommends gcc libc6-dev \
    && rm -rf /var/lib/apt/lists/* \
    && useradd -m -u 1000 appuser

ARG PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/
COPY requirements.txt ./
RUN pip install --no-cache-dir --timeout 120 -i ${PIP_INDEX_URL} -r requirements.txt

COPY app ./app
# 运维脚本（设置管理员账号、导入访问日志）；不含 datasets / 本地数据
COPY scripts/set_admin.py scripts/import_access_log.py ./scripts/

RUN mkdir -p /app/data /app/logs && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import sys,urllib.request;sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health',timeout=3).status==200 else 1)"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
