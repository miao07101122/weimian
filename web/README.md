# 未眠前端（web/）

未眠的网页前端：React 18 + TypeScript + Vite + Tailwind CSS，手机优先的「桌面 + 应用」式界面。

## 收录的页面

| 页面 | 说明 |
| --- | --- |
| 桌面（`src/shell/`） | 组件 + 应用图标的桌面，可拖动排序、分页、底栏 4 格；布局、头像、背景只存在本机 IndexedDB |
| 聊天 | 流式回复、分条显示、表情包、原话截图卡片、保底问候标签 |
| 人设 | 伴侣名字、人设、头像 |
| 记忆 | 内嵌记忆服务提供的记忆页 `/memory/`（见下文「和后端的对接」） |
| 学习 | 词库、间隔复习、课表、统计、暂停 App |
| 截图相册 | 聊天里存下的原话截图，可跳回原位置 |
| 计划本 / 活动记录 | 每日到长期的计划；伴侣和系统的活动流水 |
| 服务器设置 | 模型、外观主题与背景、表情包管理、工作区、代码任务、云端备份、自由活动、工具权限、MCP、账户 |

展示版不收录涉及个人生活数据的页面（如健康、记账等），对应接口也已从接口层删除。

## 和后端的对接

- 前端打包后由 Home 后端在同源 `/next/` 下提供（`vite.config.ts` 的 `base`）。
- 业务接口全部走同源 `/api/*`：登录 cookie + `X-CSRF-Token`，封装在 `src/lib/weimianBackend.ts`、`src/lib/studyBackend.ts`。
- 记忆页：「记忆」应用用 iframe 打开 `/memory/`。这个页面和它的 JSON 接口（`/memory/api/*`）由本仓库的记忆服务 `weimian_memory/web/` 提供，Home 后端把 `/memory/…` 转发过去并带上 Bearer 令牌。
- 聊天：Home 后端调用记忆服务的 OpenAI 兼容接口 `/v1/chat/completions`，记忆召回、写入在记忆服务里完成，前端不直接接触。
- Home 后端本身不在本仓库内；本地开发时用 `WEIMIAN_HOME_URL` 指定它的地址（默认 `http://127.0.0.1:18120`）。

## 运行

需要 Node 22.22+（测试环境 jsdom 30 的要求；Node 18 下 vitest 会因 `ERR_REQUIRE_ESM` 起不来）。

```sh
cd web
pnpm install        # 或 npm install
pnpm typecheck      # tsc --noEmit
pnpm test           # vitest run
pnpm dev            # 开发服务器，/api 代理到 WEIMIAN_HOME_URL
pnpm build          # 类型检查 + 打包到 dist/
```

本机数据存在 IndexedDB `weimian_web`（头像、背景、桌面布局），服务器不保存。
