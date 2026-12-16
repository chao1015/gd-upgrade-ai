"""用 CDP 精确控制视口截图。

Chrome 命令行 `--window-size` 有最小宽度限制（约 500px），
想验证 390/414 这种真机宽度，只能走 DevTools 协议的设备模拟。
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import sys
import urllib.request

import websockets

_id = [0]


async def call(ws, method: str, params: dict | None = None):
    _id[0] += 1
    mid = _id[0]
    await ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
    while True:
        msg = json.loads(await ws.recv())
        if msg.get("id") == mid:
            if "error" in msg:
                raise RuntimeError(f"{method}: {msg['error']}")
            return msg.get("result", {})


async def shoot(url: str, out: str, width: int, dsf: float, mobile: bool, wait: float, max_h: int = 0):
    targets = json.load(urllib.request.urlopen("http://127.0.0.1:9222/json"))
    page = next(t for t in targets if t["type"] == "page")
    async with websockets.connect(page["webSocketDebuggerUrl"], max_size=64 * 1024 * 1024) as ws:
        await call(ws, "Page.enable")
        await call(
            ws,
            "Emulation.setDeviceMetricsOverride",
            {"width": width, "height": 900, "deviceScaleFactor": dsf, "mobile": mobile},
        )
        await call(ws, "Page.navigate", {"url": url})
        await asyncio.sleep(wait)

        # 需要先点开某个面板时，用环境变量传一段 JS（截图前执行）
        js = os.environ.get("SHOT_JS", "").strip()
        if js:
            await call(ws, "Runtime.evaluate", {"expression": js})
            await asyncio.sleep(0.9)

        height = 900
        try:
            res = await call(
                ws,
                "Runtime.evaluate",
                {"expression": "Math.max(document.body.scrollHeight, document.documentElement.scrollHeight)"},
            )
            height = int(res.get("result", {}).get("value") or 900)
        except Exception:  # noqa: BLE001
            pass

        # 整页太长时（手机上一屏几百 px 就是好几千），截前 N px 才看得清
        if max_h and height > max_h:
            height = max_h

        await call(
            ws,
            "Emulation.setDeviceMetricsOverride",
            {"width": width, "height": height, "deviceScaleFactor": dsf, "mobile": mobile},
        )
        await asyncio.sleep(0.4)
        shot = await call(ws, "Page.captureScreenshot", {"format": "png"})
        with open(out, "wb") as f:
            f.write(base64.b64decode(shot["data"]))
        print(f"{out}  {width}px @{dsf}x  h={height}")


if __name__ == "__main__":
    url, out, width = sys.argv[1], sys.argv[2], int(sys.argv[3])
    dsf = float(sys.argv[4]) if len(sys.argv) > 4 else 2.0
    mobile = (len(sys.argv) <= 5) or sys.argv[5] == "mobile"
    wait = float(sys.argv[6]) if len(sys.argv) > 6 else 2.5
    max_h = int(sys.argv[7]) if len(sys.argv) > 7 else 0
    asyncio.run(shoot(url, out, width, dsf, mobile, wait, max_h))
