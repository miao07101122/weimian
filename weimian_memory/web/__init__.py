"""记忆页和用量（Home 的 /memory/… 和 /api/activities/usage 转发到这里）。

- 认证：和 /weimian/tools 一样的 Bearer。Home 校验未眠登录（写请求还校验 CSRF）后去掉浏览器 cookie，换成 Bearer，
  加 X-Weimian-Browser-Host（interfaces.md 2.4）。写请求再查一次：必须是 JSON，带 Origin 时要和浏览器地址同源
  。
- 页面是服务端渲染的 HTML + 一点原生 JS（assets/），不用构建工具；名字从 WEIMIAN_AI_NAME / WEIMIAN_USER_NAME 读。
- 在记忆页看、搜不算"被想起"：hits 只记阿澈自己的自动召回、搜索、按 ID 读。
"""
from __future__ import annotations

from .routes import mount

__all__ = ["mount"]
