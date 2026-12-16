"""在指定视口下打开页面、执行一段 JS，把结果打印出来。

用来核对「414/390 宽度下布局到底多宽」这种肉眼判断不了的事。
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import urllib.request

import websockets

from shot import call


async def probe(url: str, width: int, dsf: float, mobile: bool, wait: float):
    targets = json.load(urllib.request.urlopen("http://127.0.0.1:9222/json"))
    page = next(t for t in targets if t["type"] == "page")
    js = os.environ.get("PROBE_JS", "1")
    async with websockets.connect(page["webSocketDebuggerUrl"], max_size=64 * 1024 * 1024) as ws:
        await call(ws, "Page.enable")
        await call(
            ws,
            "Emulation.setDeviceMetricsOverride",
            {"width": width, "height": 900, "deviceScaleFactor": dsf, "mobile": mobile},
        )
        await call(ws, "Page.navigate", {"url": url})
        await asyncio.sleep(wait)
        res = await call(ws, "Runtime.evaluate", {"expression": js, "returnByValue": True})
        print(json.dumps(res.get("result", {}).get("value"), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    url, width = sys.argv[1], int(sys.argv[2])
    dsf = float(sys.argv[3]) if len(sys.argv) > 3 else 2.0
    mobile = (len(sys.argv) <= 4) or sys.argv[4] == "mobile"
    wait = float(sys.argv[5]) if len(sys.argv) > 5 else 2.5
    asyncio.run(probe(url, width, dsf, mobile, wait))
