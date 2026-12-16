# -*- coding: utf-8 -*-
"""无控制台方式启动后端服务（给计划任务/开机自启用）。

直接用 pythonw.exe 跑 uvicorn 时没有 stdout/stderr，日志模块会报错退出；
这里先把输出重定向到 logs/ 下的文件，再启动 uvicorn。

手动启动仍可用项目根目录的 start.bat 或 `python -m uvicorn app.main:app`。
"""
from __future__ import annotations

import os
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
LOG_DIR = os.path.join(BASE, "logs")
os.makedirs(LOG_DIR, exist_ok=True)

if sys.stdout is None:
    sys.stdout = open(os.path.join(LOG_DIR, "uvicorn.out.log"), "a", buffering=1, encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.path.join(LOG_DIR, "uvicorn.err.log"), "a", buffering=1, encoding="utf-8")

os.chdir(BASE)
if BASE not in sys.path:
    sys.path.insert(0, BASE)

import uvicorn  # noqa: E402

if __name__ == "__main__":
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, log_level="info")
