# 未眠（weimian）：AI 陪伴应用的前端 + 长期记忆服务

> 一个自用的 AI 陪伴应用，本仓库收录其中两部分自研代码：
> ① **未眠记忆 `weimian_memory/`**：夹在聊天后端和大模型之间的 OpenAI 兼容网关，每轮自动召回相关旧记忆，后台把聊天原话整理成结构化记忆，并提供可追溯、可纠错的记忆管理页；
> ② **未眠前端 `web/`**：手机优先的「桌面 + 应用」式网页前端，16 个应用，带一个不需要任何后端的游客模式。

| 部分 | 技术栈 | 规模 | 测试 |
| --- | --- | --- | --- |
| 记忆服务 `weimian_memory/` | Python 3.12 · FastAPI · httpx · SQLite（WAL） | 64 个 Python 文件，约 1.37 万行 | 45 个测试文件、370 个 pytest 用例，全部离线 |
| 前端 `web/` | React 18 · TypeScript · Vite · Tailwind CSS | 85 个源文件 12187 行（其中游客模式 `web/src/guest/` 25 个文件 5516 行）+ 样式 586 行 | 36 个测试文件、238 个 vitest 用例 + `tsc --noEmit` |

状态：个人项目，在自己的服务器上长期运行。这是脱敏后的展示版，不含任何真实聊天数据、密钥、数据库、备份和图片。

> **在线体验（纯前端演示，游客模式）**：<https://miao07101122.github.io/weimian/>（GitHub Pages 静态站）
>
> **真记忆后端演示**：<https://154.8.172.222/demo/memory/>（只读示例数据，可看记忆管理页的真实界面）
>
> 两个入口都是**演示**，请留意区别，不要把游客体验当成实际产品效果：
>
> - **纯前端演示（游客模式）**：数据只存在你自己的浏览器里（IndexedDB），**没有连真后端**，不上传、不留存。服务器上不放任何公共模型密钥；不填 Key 时聊天是浏览器本地生成的模拟回复，不代表真实模型效果。
> - **填自己的 API Key**：到「服务器设置 → 模型接入」填入你自己的接口和 Key，浏览器会**直接**请求你配置的模型，Key 只随这次请求走、不经过本演示服务器、不落库、不打日志、不回显。Key 只存你这台设备，用完可在同一页清除。
> - **真记忆后端演示**：上面第二个链接是独立隔离的真后端（记忆管理页 `/memory/`），展示真实记忆的列表、证据、召回等界面，配的是虚构示例数据。它和游客前端的本地数据互不相通。
> - **完整后端与一键部署**：见本 README 后文「用 docker compose 跑真后端」与「演示与部署」。Home 后端（登录、聊天编排）不在本仓库，因此「把全部功能一键部署到你自己的服务器」暂不提供；如确有需要请提 issue。

---

## 不看代码，照着点：游客模式体验路线

下面每一步都在浏览器本地真实执行，刷新后还在（IndexedDB）。想从头来，点桌面提示条或「记忆」里的「重置示例数据」。

1. **随身记着（keep_in_mind）**：打开 **Message**，发「记住我周六下午去看展」。回复下面会出现一张工具卡片，写着工具名「随身记着」、参数和结果。打开 **记忆 → 随身**，就能看到这一条。记忆页开着也会实时刷新。
2. **聊天自动出记忆稿**：发一句日常的话，不用说「记住」，比如「今天和朋友去了海边，风很大但是很开心」。
   - **记忆 → 待处理 → 记忆稿** 里会多一份稿子，可以「采纳」「改一改」（改完点「改好并采纳」）或「忽略」（转到「忽略了的」）。
   - 采纳后进入 **记忆** 列表。同时 **日期线** 当天多一条事件，**成长** 多一条「最近」阶段的记录，**认知 → 对你的认知** 末尾补一行「最近：…」，标签相同的旧记忆会被自动串进 **线索**。
3. **翻记忆（search_memory）**：发「还记得海边吗」。工具卡片里能看到搜索词、命中的记忆，以及这次召回走到了哪一步。
4. **其余工具**：
   - 发「记忆概况」触发 memory_stats，加上「重复」两个字就列出疑似重复；
   - 发「待处理的记忆稿」触发 review_memory_drafts；
   - 发「看看线索」触发 memory_threads；
   - 发「加个计划：周五前交报告」触发 add_plan，打开 **计划本** 就能看到；说「这个月」「今年」会放进月计划、年计划。
5. **召回模拟**：**记忆 → 召回检查 → 召回**，输入一句话（比如刚写入的内容里的词），点「试一下」。能看到每条候选的分数，以及它是在门槛、重排还是冷却这一步留下或被筛掉的。这一次召回会记进「每轮带了什么」，命中的记忆「被想起」次数加 1。
6. **重复**：写一条和旧记忆很像的内容，**记忆 → 重复** 里会出现这一对。点「合并」：原话和标签并进第一条，第二条删掉；点「忽略」：以后不再提示这一对。
7. **记忆详情**：在列表里点开一条，可以：
   - 看原话证据和修改历史（能回退）；
   - 编辑、收藏，设成「别主动想起」「不准确」或「随身」；
   - 「标记过时」，再点一次恢复；
   - 删除。
8. **工具权限**：**服务器设置 → 工具权限** 把某个工具设成「禁用」后，聊天里它的卡片会显示「已禁止」，接了模型时也不会再把它的声明发给模型。
9. **接入自己的模型（可选）**：**服务器设置 → 模型接入**，填接口类型（OpenAI 兼容 / Anthropic）、Base URL、API Key、模型名，点「测试连接」。之后：
   - 聊天改由浏览器直接请求你的接口，记忆工具的声明会一起发过去（OpenAI 的 `tools` / Anthropic 的 `tools`，两种格式都支持）；
   - 模型返回的 `tool_calls` / `tool_use` 在本地执行，结果按对应格式交回模型，模型接着回复；
   - 工具卡片照样显示在消息下面，上面几步换成真实模型回复也都能做。

## 功能全览

### 前端 16 个应用（`web/src/shell/apps.ts` 的 `APPS`）

| 应用 | 一句话说明 |
| --- | --- |
| 人设 | AI 的名字、头像、人设文本；头像只收 PNG/JPEG/WebP，保存后全局称呼跟着变 |
| 记忆 | 记忆管理页，8 组标签（见下）；真实部署嵌入记忆服务的 `/memory/`，游客模式换成功能对齐的本地版 |
| Message | 流式聊天：中途停止、重新生成、继续回复、后台回复轮询、向上翻页、消息搜索跳转、表情包批量上传、工具调用卡片 |
| 计划本 | 日 / 月 / 年 / 长期四级计划，定时同步，切日期取消旧请求，各级记住滚动位置 |
| 学习 | 词库、复习（7 档分盒间隔重复，纯函数 `studyLogic.ts`）、课表、统计、暂停 |
| 截图相册 | 只存消息 ID，按 ID 重绘聊天截图卡片；保存图片时才按需加载截图库；点卡片跳回原消息 |
| 协作群 | 多角色协作聊天，结论可存成协作记忆，一键跳计划本 |
| 手机与手环 | 手机、手环连接诊断 |
| 小金库 | 存钱目标与流水 |
| Notion | 笔记 / 日志页 |
| 活动记录 | 按「我 / 伴侣 / 系统」分栏，长记录拆成叙述 + 可折叠的工具明细，用量和回放在应用内打开 |
| 情侣空间 | 倒数日、足迹、节日（纯函数 `coupleHolidays.ts`）、心情、信、悄悄话、心愿 |
| 记账本 | 日常收支记录与分类统计 |
| 健康 | 手环数据分段、心情、经期预测（纯函数 `lib/healthBand.ts`、`lib/periodPredict.ts`） |
| 使用指南 | 每个应用怎么用、游客模式有哪些限制，集中写在这里（`apps/UserGuide.tsx`） |
| 服务器设置 | 16 个分区（`type Tab` 联合类型约束）：聊天、外观、表情包、模型、工具权限、MCP、工作区文件、备份、Notion 与小红书接入、自由活动、后台代码任务等；游客模式多一个「模型接入」 |

### 记忆服务（`weimian_memory/`）

- **分层召回：门槛 → 重排 → 冷却**
  - **要不要查**（`routes.py`、`recall.py`）：太长的、只有语气词的话直接不查；像闲聊的话和合成例句比一比就跳过；带「那个」「上次」这类指代、又有前文时不跳。
  - **候选**：向量相似度和中文两字一组的关键词索引一起出候选。
  - **重排**（`rerank.py`）：过阈值的才带，每轮最多 2 条；重排失败这一轮就不带，不拿向量分顶替。
  - **冷却**（`turns.py`）：最近几轮带过的不重复带。
  - **时间理解**（`when.py`）：把「上周三」「去年 12 月」解析成日期区间。
- **自动整理与逐字溯源**：`organize.py` 按停顿切段，交给模型出稿；`hard_check.py` 要求稿子里引用的原话能在原话库里找到连续片段，时间、数字也要核对；过了检查进 `drafts.py` 待审区，复核后才变成正式记忆。
- **原话归档**：`home_archive.py` 幂等写入已提交的消息，`/weimian/raw/forget` 删除后记墓碑，不会再写回；`repair_raw.py` 审计旧原话，只应用能机械验证的改动，默认只出报告。
- **防重复**：`writes.py` 写入前先查再存，有相近旧记忆时返回候选，让模型选 new / merge / replace / both / skip；`duplicates.py` 离线扫出疑似重复，页面上合并或忽略。
- **线索**：把相关记忆串成一条线；`link_suggest.py` 只提议关联，不自动连。
- **认知**：对自己、对用户、对关系三份认知，按新记忆定期更新（`portraits`）。
- **成长**：按阶段整理关系里的里程碑。
- **心声**（`voices.py`）：按「窗口 + 这一句」存，前端用消息 ID 对上；重新生成后旧心声一起清掉。
- **防撤退**（`persona.py`）：回复后在后台判断这一轮是否在冲突、推开或关系不安，命中就在下一轮带一次只有模型看得到的提醒；之后至少隔 6 轮、10 分钟才会再带；模型出错只记日志。
- **召回检查 / 召回模拟**：每轮带了什么、为什么没带都有记录；召回模拟可以输入一句话，走一遍真实的召回流程；「没想起」列出从没被召回过的记忆，「回头想」重新检查旧记忆还成不成立。
- **随身**：每轮都带给模型的便利贴、挂念、说到做到。
- **可疑记忆扫描**：`badscan.py` / `rescan.py` 不调模型，扫出可疑记忆后定向重新整理；默认 dry-run，加 `--apply` 才写库。
- **备份**：`backup.py` 做 SQLite 在线备份并压缩，只保留最近 N 份，页面上可以一键恢复。
- **记忆管理页**（`weimian_memory/web/`）：服务端渲染 HTML 加 JSON API，分 8 组标签：记忆（含日期线、成长、导出导入、备份）、随身、线索、认知、待处理（记忆稿、整理）、召回检查（召回、没想起、回头想）、重复、模型。页面和 API 统一鉴权，未鉴权的请求一律返回 401。

### 网关

- **透明接入**：对调用方就是一个 OpenAI 兼容接口（`/v1/models`、`/v1/chat/completions`），接入记忆不用改调用方代码。
- **多协议互转**（`protocol.py`）：OpenAI chat completions 和 Anthropic messages 双向转换，覆盖工具调用、图片、思考签名和缓存断点。
- **多模型任务路由**：`models.json` 列出渠道和模型；整理、原话回填、认知、防撤退提醒、回头想一遍、备用模型各自绑定一个模型（`task-models.json`），选「停用」就不跑。
- **用量**：`/weimian/usage` 按用途、模型和缓存命中统计。
- **故障降级**：上游返回 401/403/5xx 时统一转成 502，错误信息里疑似密钥的片段会被去掉；后台任务的主模型失败时换备用模型；召回出错时这一轮不带记忆，聊天照常。
- **超时 / 取消**（`disconnect.py`）：调用方超时或取消后立即取消上游请求，返回 499，不空扣费。

### 工具调用（8 个记忆工具 + 计划本）

| 工具 | 做什么 | 游客模式本地实现 | 本地模板回复怎么触发 |
| --- | --- | --- | --- |
| `search_memory`（search） | 搜长期记忆 | 本地走门槛 → 重排 → 冷却，记进召回记录 | 「还记得…」「上次…」「查一下…」 |
| `read_memory`（read） | 读全文、原话证据、修改记录、被想起次数 | 是 | 模型调用 |
| `write_memory`（write） | 先查再存；有相近旧记忆时返回 needs_decision 和候选 | 是，同时联动查重、线索、成长、认知 | 模型调用；采纳记忆稿时走同一套逻辑 |
| `edit_memory` | 小幅改正，必须写原因；说错的旧记忆标成过时并指向新版本 | 是，留修改历史 | 模型调用 |
| `memory_stats` | 记忆概况 / 从没用过 / 收藏 / 疑似重复 | 是 | 「记忆概况」「记了多少」 |
| `review_memory_drafts` | 处理记忆稿：list / read / accept / rewrite / reject | 是 | 「记忆稿」「待处理」 |
| `memory_threads` | 线索：list / read / add | 是 | 「线索」 |
| `keep_in_mind` | 放进随身，每轮都带 | 是 | 「记住…」 |
| `add_plan` | 往计划本加一条（日 / 月 / 年 / 长期） | 是 | 「加个计划：…」 |

- **权限**：「服务器设置 → 工具权限」里每个工具可设为自动 / 需确认 / 禁用。游客版只区分「能用」和「禁用」：禁用的工具不发给模型，触发时显示「已禁止」。
- **工具卡片**：每次调用都在消息下面显示工具名、参数、结果和状态（完成 / 失败 / 已禁止）。
- 实现：游客版在 `web/src/guest/memoryTools.ts`；后端工具在 `weimian_memory/tools.py`、`write_tools.py`，接口说明见 [docs/tools.md](docs/tools.md)。

### 后台任务、计划本与提醒

- **记忆服务定时任务**（`scheduler.py`）：自动整理、疑似重复扫描、可疑记忆扫描、回头想一遍、认知更新、自动备份。每项都能单独绑定模型或停用。
- **前端（需真后端）**：后台代码任务每 5 秒轮询，可以取消或恢复；自由活动、每日复盘、晚间整理、云端备份由服务器定时跑。
- **计划本**：聊天里可以直接加计划，接了模型时提示词会带上今天的计划。

### 主题与桌面外壳（`web/src/shell/`、`web/src/themes.css`）

- **启动器**：长按进入编辑，用 Pointer Events 拖动排序；拖到屏幕边缘自动翻页；底栏最多 4 格，满了就和目标图标互换。布局计算写成纯函数，放在 `homeLayout.ts`。
- **本机存储**：头像、背景和桌面布局只存在本机 IndexedDB；背景图先用 canvas 压缩再存。
- **主题**：5 套（暖褐、雾蓝、青绿、樱粉、夜间），共用同一组 CSS 变量，切换时只改 `<html data-theme>`，手机状态栏颜色也会跟着变。

## 整体架构

```text
 ┌──────────────── 浏览器：未眠前端 web/（React SPA，部署在同源 /next/） ────────────────┐
 │  桌面外壳 shell/ ── 16 个应用：聊天 · 记忆 · 计划本 · 学习 · 情侣空间 · 记账 · 健康…     │
 │  接口层 lib/weimianBackend.ts、lib/studyBackend.ts（cookie + X-CSRF-Token，流式读取）  │
 │  （游客模式：guest/ 在 fetch 层接管 /api/*，本地模拟层 + 本地记忆工具，数据进 IndexedDB）│
 └──────────┬───────────────────────────────────────────────┬────────────────────────────┘
            │ 同源 /api/*                                    │ 「记忆」应用：iframe 打开 /memory/
            ▼                                                ▼
 ┌──────── Home 后端（不在本仓库：登录、会话、表情包、学习、设置等业务接口）────────┐
 │   聊天：调用记忆服务的 /v1/chat/completions      记忆页：把 /memory/… 转发过去，带 Bearer 令牌   │
 └──────────┬───────────────────────────────────────────────┬────────────────────────────┘
            │ OpenAI 协议                                   │ HTML + /memory/api/*
            ▼                                                ▼
 ┌──────────────────────────── 未眠记忆 weimian_memory/ ─────────────────────────────┐
 │  /v1/chat/completions                                                              │
 │    ├─ sessions   解析会话头（重新生成 / 后台调用 / 用量分类）                       │
 │    ├─ turns      每一轮的记忆钩子 ──▶ recall：向量+关键词候选（过门槛）→ 重排 → 冷却 │
 │    ├─ protocol   OpenAI ⇄ Anthropic 消息互转                                        │
 │    └─ upstream   调上游模型，错误统一处理并脱敏 ───────────────────────────────────────┼──▶ 大模型
 │  /weimian/tools/{name}   8 个记忆工具（模型自己调用：搜、读、写、改、随身、线索…）  │
 │  /memory/…               记忆管理页（服务端渲染 HTML + JSON API）                    │
 │  scheduler（后台定时）   organize 切段 → 模型出稿 → hard_check → drafts 待审          │
 │                          duplicates / badscan / reflect / portraits / backup       │
 │  store：单个 SQLite（WAL）  记忆 · 修订历史 · 原话 · 证据 · 关联 · 向量 · 用量       │
 └────────────────────────────────────────────────────────────────────────────────────┘
```

- **聊天**：前端只调同源 `/api/*`。召回和写入全在记忆服务里完成，前端不接触记忆服务的令牌。
- **记忆页**：Home 后端转发 `/memory/…` 时才带上 Bearer 令牌，浏览器里拿不到。
- **鉴权**：前端用登录 cookie 加 `X-CSRF-Token`。CSRF 令牌第一次写请求时才取，遇到 403 自动刷新一次再重试。

## 游客模式怎么实现

- **接管请求**：`web/src/guest/` 在 `fetch` 这一层接管同源的 `/api/*`，跨域请求原样放行。本地模拟层按真后端的数据格式回答，聊天同样是 NDJSON 流式事件 `start → delta → tool → done`，所以应用代码基本不用改。
- **数据**：第一次打开时在本地生成一份虚构示例数据，之后所有操作都写进访客浏览器的 IndexedDB（不可用时退到 localStorage，再不行只放内存）。
- **记忆工具层**（`memoryTools.ts`）：上面 9 个工具的本地实现。
  - 相似度用中文两字一组计算；召回门槛 0.35，重排通过线 0.5，查重门槛 0.5，最近带过的记忆冷却；
  - 写入后联动查重、线索、成长、认知；
  - 日常类的话自动出记忆稿，并写当天的日期线。
- **自带模型**（`modelLink.ts`、`chatModel.ts`、`memoryModel.ts`、`GuestModelLink.tsx`）：
  - 浏览器直连访客配置的接口，SSE 流式转成 NDJSON；
  - 工具调用多轮往返在本地完成。
- **密钥安全**：
  - 密钥只存在 localStorage 里单独一个键，不进游客数据、导出和备份，也不打印；
  - 页面上只显示打码形式；
  - Base URL 强制 https（localhost 除外），请求不带 cookie、不带 Referer；
  - 报错信息里的密钥会被打码。
- **始终不支持的**（需要真后端）：识图 / 生图、语音朗读、MCP 接入、后台代码任务、服务器定时任务、对真实手机的控制。这些入口会明确提示「游客模式不可用」，不会 404。

## 目录结构

```text
weimian_memory/        记忆服务
  app.py               HTTP 入口：create_app() 工厂
  protocol.py upstream.py disconnect.py              协议互转、调上游、断开取消
  recall.py routes.py rerank.py vectors.py when.py   召回链路
  turns.py             每一轮怎么带记忆
  persona.py voices.py                               防撤退、心声
  home_archive.py repair_raw.py                      原话归档与修复
  organize.py hard_check.py drafts.py writes.py      整理和写入
  store.py memories.py rawindex.py                   存储与索引
  tools.py write_tools.py                            给模型用的 8 个记忆工具
  scheduler.py         后台定时任务
  web/                 记忆管理页（页面 + API）
tests/                 45 个测试文件、370 个离线用例；memory_page_demo.py 提供虚构演示数据
eval/                  离线评测脚本
scripts/demo.py        用虚构数据把记忆页渲染成静态 HTML
web/                   未眠前端（React + TypeScript）
  src/shell/           桌面外壳、主题、本机存储、应用注册表
  src/apps/            16 个应用
  src/components/      表情包管理、截图卡片、外观面板等
  src/lib/             接口层（对接同源 /api/*）
  src/guest/           游客模式：本地模拟层、示例数据、IndexedDB 存储、记忆工具层、本地记忆页
docs/
  design.md            记忆服务设计文档
  tools.md             记忆工具接口说明
  dev-notes.md         开发笔记、完整环境变量表
  resume/              简历材料
.env.example / .env.demo   环境变量样例（全是占位符和默认值）
Dockerfile / docker-compose.yml / docker/   一键起真后端（记忆服务 + 本机管理页代理）
```

## 配置：环境变量与模型清单

所有配置都从环境变量读（`weimian_memory/config.py`），密钥不写进代码、不进日志、不进 `models.json`。完整说明见 `docs/dev-notes.md`。

| 变量 | 作用 |
|---|---|
| `WEIMIAN_MEMORY_TOKEN` | **必填**。调用记忆服务带的 Bearer 令牌，至少 16 位 |
| `WEIMIAN_MEMORY_DATA` | 数据目录，默认 `/data` |
| `WEIMIAN_MEMORY_MODELS` | 模型清单路径，默认 `<数据目录>/models.json` |
| `WEIMIAN_MEMORY_ROUTES` | 闲聊例句文件，默认 `<数据目录>/routes.json`；没有时所有候选都要过向量门槛 |
| `WEIMIAN_MEMORY_ANTHROPIC_MAX_TOKENS` | 调用方没给 `max_tokens` 时的默认值，默认 1024 |
| `WEIMIAN_AI_NAME` / `WEIMIAN_USER_NAME` | 提示词和页面里显示的名字，不写死 |
| `WEIMIAN_MAIN_SESSIONS` | 要整理的主私聊会话 ID，逗号分隔；不填就不整理 |
| `WEIMIAN_MODEL_BACKGROUND` / `WEIMIAN_MODEL_BACKGROUND_FALLBACK` | 后台任务的默认模型和备用模型（填 `models.json` 里的 `name`） |
| `WEIMIAN_MODEL_ORGANIZE` / `WEIMIAN_MODEL_SCENE_EVIDENCE` | 整理、原话核对用的模型；记忆页「模型」里选过的以页面为准 |
| `WEIMIAN_MODEL_THREADS` / `WEIMIAN_THREAD_BATCHES` | 旧记忆自动补归线索，不设模型就不跑；批数默认 6 |
| `WEIMIAN_ORGANIZE_LOOKBACK_DAYS` | 整理往回看几天，默认 3 |
| `WEIMIAN_SELF_CONTEXT` | 默认 1（开），设 0 关掉 |
| `WEIMIAN_EMBED_URL` / `_MODEL` / `_API_KEY` / `_DIM` / `_BATCH` | 向量服务（OpenAI 兼容 `POST /embeddings`）；缺项时只按关键词搜 |
| `WEIMIAN_RERANK_URL` / `_MODEL` / `_API_KEY` / `_STYLE` | 重排服务；地址和 key 不填就用向量的；`_STYLE` 为 `rerank`（默认）或 `reranks` |
| `WEIMIAN_BACKUP_AUTO` / `_HOUR` / `_KEEP` / `_DIR` | 自动备份开关、几点跑、留几份、存哪 |
| `WEIMIAN_LEGACY_DB` / `WEIMIAN_LEGACY_INDEX` / `WEIMIAN_LEGACY_PORTRAIT` | 只在从旧库导入时用 |
| `models.json` 里 `api_key_env` 指向的变量 | 各渠道的 key |

`models.json` 只写渠道和模型，key 用环境变量名引用；变量没有值的模型启动时跳过并记一条警告：

```json
[
  {"name": "chat-main", "protocol": "anthropic", "base_url": "https://api.example.com/v1",
   "model": "example-chat-large", "api_key_env": "KEY_EXAMPLE_MAIN", "prompt_cache": "explicit", "cache_ttl": "5m"},
  {"name": "chat-mini", "protocol": "openai", "base_url": "https://gw.example.org/v1",
   "model": "example-chat-mini", "api_key_env": "KEY_EXAMPLE_GW"}
]
```

记忆页的「模型」标签就是网关设置：

- **模型清单**：列出所有模型，key 只显示打码形式。
- **加渠道 / 拉取模型**：填地址、协议和 key 后拉取渠道上的模型，勾选后添加。页面上加的模型存在 `custom-models.json`（权限 600），不进导出、备份和日志。
- **任务绑定**：每项后台任务单独选一个模型。
- **删除保护**：后台任务正在用的模型不能删。

## 本地运行

### 记忆服务

```sh
python3.12 -m venv .venv && . .venv/bin/activate
pip install -e '.[test]'
pytest -q                          # 370 个用例，不需要密钥，不联网
python scripts/demo.py demo-out    # 用虚构数据渲染静态记忆页，打开 demo-out/demo-index.html
cp .env.example .env               # 至少把 WEIMIAN_MEMORY_TOKEN 换成自己的随机串（≥16 位）
set -a && . ./.env && set +a
uvicorn --factory weimian_memory.app:create_app --port 8000
```

### 用 docker compose 跑真后端

```sh
cp .env.demo .env       # 一定要把 WEIMIAN_MEMORY_TOKEN 改成自己的随机串
docker compose up -d --build
# 记忆管理页  http://127.0.0.1:8080/memory/
# 原始接口    http://127.0.0.1:8000   （要带 Authorization: Bearer <令牌>）
docker compose down
```

- 只依赖 `python:3.12-slim` 这一个基础镜像，数据放在命名卷 `memory-data` 里。
- `docker/page_proxy.py` 是一个本机代理，代浏览器带上令牌，只放行 `/memory/` 和 `/health`，其余路径一律返回 404。
- 两个端口都只绑 `127.0.0.1`。
- 不配向量、重排和模型的 key 也能跑：搜索只按关键词，不做后台整理。

### 前端

需要 Node 22.22.2+（或 24.15+ / 26+，`web/.nvmrc`）。Node 18 下 vitest 起不来。

```sh
cd web
pnpm install
pnpm typecheck      # tsc --noEmit
pnpm test           # vitest run：36 个文件、238 个用例，不需要后端
pnpm dev            # 开发服务器，/api 代理到 WEIMIAN_HOME_URL
VITE_GUEST_MODE=1 pnpm dev                      # 本地游客模式（或地址后加 ?guest=1）
VITE_GUEST_MODE=1 WEIMIAN_WEB_BASE=./ pnpm build && npx vite preview
```

## 测试

- **后端**：45 个测试文件、370 个 pytest 用例，全部离线。上游模型、向量和重排服务都用依赖注入换成假实现。
- **前端**：36 个测试文件、238 个 vitest 用例，`tsc --noEmit` 零报错。覆盖范围：
  - 桌面布局与外壳、聊天取消 / 刷新 / 轮次拆分、表情包上传、截图卡片；
  - 复习逻辑、情侣空间、健康、小金库；
  - 游客模式：本地数据与迁移、NDJSON 流式回复、模型接入（请求构造、SSE 解析、中文报错、密钥打码）；
  - 记忆工具层：意图路由、先查再存、查重、线索、召回门槛 → 重排 → 冷却；
  - OpenAI / Anthropic 两种工具调用往返；
  - 记忆页与聊天联动：实时刷新、记忆稿的采纳 / 改一改 / 忽略、召回模拟记录、标记过时后刷新保留。

## 演示与部署

- **不起任何服务也能看的**：在线或本地游客模式、`pytest -q`、`python scripts/demo.py`、`pnpm typecheck` 和 `pnpm test`。
- **GitHub Pages**：前端用 `VITE_GUEST_MODE=1`、`WEIMIAN_WEB_BASE=/weimian/` 构建，发布在 `gh-pages` 分支。纯前端游客站，没有真后端。
- **公网演示实例**：入口 <https://154.8.172.222/demo/>（同源提供前端 + 真记忆页）。前端是游客模式静态构建（`VITE_GUEST_MODE=1`、`WEIMIAN_WEB_BASE=/demo/`），`<https://154.8.172.222/demo/memory/>` 是独立的真记忆后端演示页（反代到本机 `127.0.0.1:18080`，示例数据可重置）。服务端不放公共模型 Key；访客填的 Key 只在浏览器直连模型时用，不落库、不打日志。入口按 IP 限流 `limit_req`，演示数据定期重置、与个人使用环境完全隔离。
- **自用部署**：记忆服务起在内网端口；`web/dist/` 由 Home 后端在同源 `/next/` 下提供；`/memory/…` 也由 Home 后端转发。全部同源，浏览器不涉及跨域，也拿不到记忆服务的令牌。
- **局限（也是演示与真实产品的边界，请留意）**：
  - Home 后端不在本仓库，非游客模式下单独 `pnpm dev` 时业务接口会失败；
  - 游客模式不接模型时，回复由本地规则生成，不代表真实模型效果；
  - 游客版的召回用字面相似度模拟，不是向量加重排。

## 记忆服务与原后端的关系

记忆服务替换的是原来用的一个开源记忆后端。为了平滑迁移，沿用了它的几项约定：记忆 ID、向量正文规则、中文关键词切分规则、对外接口格式和用量统计结构，所以导入的旧向量可以直接复用。召回链路、整理提示词、程序硬检查、召回模拟和评测都是本项目自己实现的。

## 关于脱敏

这是从私有仓库导出的展示版：

- 人名和个人细节都换成了虚构内容（演示名为 阿澈 / 小满）；
- 私有网关地址、服务器路径和依赖内网环境的迁移脚本都已移除；
- 情侣空间、健康、记账这类生活页面保留了界面和逻辑，只配虚构的示例数据；
- 仓库里不含任何数据库、聊天记录、备份、图片和密钥；
- 文档和示例里的模型名、接口地址都是 `example` 占位符。
