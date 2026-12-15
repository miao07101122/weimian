"""记忆页「模型」：用她填的地址和 key 去渠道拉可用模型名。key 不落日志、不回显。"""
from __future__ import annotations

from urllib.parse import urlparse

import httpx


async def fetch_names(client: httpx.AsyncClient, base_url: str, api_key: str) -> list[str]:
    base_url, api_key = base_url.strip().rstrip("/"), api_key.strip()
    if urlparse(base_url).scheme not in {"http", "https"} or not urlparse(base_url).hostname:
        raise ValueError("地址要以 http:// 或 https:// 开头，一般以 /v1 结尾")
    if not api_key:
        raise ValueError("key 没填")
    try:
        r = await client.get(base_url + "/models", timeout=20,
                             headers={"Authorization": f"Bearer {api_key}", "x-api-key": api_key})
    except httpx.HTTPError:
        raise ValueError("连不上这个地址，检查一下有没有写错") from None
    if r.status_code in (401, 403):
        raise ValueError(f"渠道不认这个 key（{r.status_code}）")
    if r.status_code == 404 and not base_url.endswith("/v1"):
        raise ValueError("没找到模型列表，地址后面加上 /v1 再试")
    if not r.is_success:
        raise ValueError(f"渠道返回 {r.status_code}，拉不到模型列表")
    try:
        data = r.json()
    except ValueError:
        raise ValueError("渠道返回的不是模型列表，地址多半不对（一般以 /v1 结尾）") from None
    items = data.get("data") if isinstance(data, dict) else data
    names = sorted({str(i.get("id") or "").strip() for i in items or [] if isinstance(i, dict)} - {""})
    if not names:
        raise ValueError("这个渠道没有返回任何模型")
    return names
