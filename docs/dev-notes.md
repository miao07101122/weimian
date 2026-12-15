# 未眠记忆

未眠的自研记忆服务，用来替代旧系统。设计见 [docs/design.md](docs/design.md)，对接约定见工作区 `docs/weimian/interfaces.md`。

## 现在有什么（第 1 步：网关直通）

| 文件 | 内容 |
|---|---|
| `weimian_memory/app.py` | `/health`、`/v1/models`、`/v1/chat/completions`；记忆部分留了 `MemoryHooks` 接口，现在是空实现 |
| `weimian_memory/protocol.py` | OpenAI ⇄ Anthropic 互转（工具、图片、思考签名、缓存断点）；Home 的时间/消息索引挪进本轮用户话 |
| `weimian_memory/upstream.py` | 调中转站；中转站 401/403/5xx 对 Home 一律 502，错误信息去掉疑似密钥 |
| `weimian_memory/sessions.py` | 会话头约定：重 roll 后缀、自由活动、直通调用方、用量分类 |
| `weimian_memory/usage.py` | 每次调用记一行 `model_calls`（北京时间按天） |
| `weimian_memory/models.py` | 模型清单 JSON；密钥只写环境变量名 |

## 第 2 步：数据导入 + 8 个记忆工具

| 文件 | 内容 |
|---|---|
| `weimian_memory/store.py` | 表结构（记忆、修订、原话、证据、关联、沉淀、向量、命中、回执、存档） |
| `weimian_memory/importer.py` | 从旧系统只读导入（复用向量，不花钱）；导完核对条数，不对就不生成文件 |
| `weimian_memory/vectors.py` / `rerank.py` | 向量和重排（接口地址和模型自己配），向量按内容指纹判断要不要重算，失败留在队列，`/health` 能看到 |
| `weimian_memory/tools.py` + `write_tools.py` + `writes.py` | 8 个工具，见 [docs/tools.md](docs/tools.md)；写入"先查再存" |
| `weimian_memory/search.py` / `mailbox.py` / `duplicates.py` | 主动搜索和按日期翻；沉淀信箱（带前后 10 分钟聊天）；扫现有重复（每天北京时间 6 点后定时扫一次，排在关联提议前；只比已有整篇向量，不调模型、不花钱；结果进 duplicate_pairs，阿澈 memory_stats view=duplicates 能看） |

## 第 3 步：自动召回

| 文件 | 内容 |
|---|---|
| `weimian_memory/recall.py` | 本轮用户话 → 太长/只有语气词不查 → 候选（都要过向量门槛）→ 重排 ≥0.75 取 2 → 冷却 → `[typed_memory]` 卡片 |
| `weimian_memory/turns.py` | 每轮怎么带：卡片放她这句话前、时间放后；工具续轮和原样重试用同一份；最近 5 轮带过的不再带；出错这轮不带，聊天照常 |
| `eval/eval_recall.py` | 47 题和旧系统线上比（`--offline` 只用缓存不花钱） |


```sh
sudo env PYTHONPATH=. .venv/bin/python eval/eval_recall.py [--offline]
```

## 第 4 步：影子运行

`eval/shadow.py`：从旧系统只读导入一份快照（`data_private/shadow.sqlite3`，每次重建），把旧系统线上每一轮真实对话
按时间用新系统召回一遍，和旧系统实际带的比。冷却按新系统自己带的算，当时还没写的记忆不参与。
结果 `data_private/shadow_turns.sqlite3`，报告 `data_private/shadow_report.md`（含聊天原文，root 600）。

```sh
sudo env PYTHONPATH=. .venv/bin/python eval/shadow.py          # 接着上次比
sudo env PYTHONPATH=. .venv/bin/python eval/shadow.py --report-only
```

旧系统的 index.sqlite 不是 WAL，长时间读会挡住它写（它会把写失败当成配置错误、把索引暂停），
所以导入时先用 backup API 一小段一小段拷一份再读（importer.copy_live）。

## 第 5 步：自动整理 Event

`weimian_memory/organize.py`：主私聊原话按 30 分钟停顿切段，每段一次模型调用写成 Event 或续接旧 Event，程序检查后写库
（证据、修订、关键词、向量排队），每段记一行 `organize_segments`，重跑不重复。模型由 `WEIMIAN_MODEL_ORGANIZE`
（或 `WEIMIAN_MODEL_BACKGROUND`）指定，见 `llm.py`。

```sh
sudo env PYTHONPATH=. .venv/bin/python eval/eval_organize.py 2026-01-01            # 只估算，不花钱
sudo env PYTHONPATH=. .venv/bin/python eval/eval_organize.py 2026-01-01 --run      # 真调模型，回复会缓存
```

导入和扫重复（要 root 读旧系统的库，用旧系统的 venv 跑；结果在 `data_private/`，不进 git）：

```sh
sudo env PYTHONPATH=. .venv/bin/python -m weimian_memory.importer \
    --out data_private/weimian-memory.sqlite3 --cue-cache eval/cache_private/cache.sqlite3 [--replace]
sudo env PYTHONPATH=. .venv/bin/python -m weimian_memory.duplicates \
    --db data_private/weimian-memory.sqlite3      # 重新导入后要再扫一次
```

## 记忆页和用量（第 6 步）

`weimian_memory/web/`，`create_app` 里挂上（`web.mount`）。调用方只要把记忆页地址指到本服务（用量接口也在同一个服务上）。

- `GET /weimian/usage?day=YYYY-MM-DD`：结构和汇总算法沿用原后端的用量统计，是和 Home 用量页的对接约定（迁移时用 400 次随机调用逐字段比过）。只算成功的调用；
  记忆服务自己的后台调用（整理/防撤退）算 `memory_background`。
- `/memory/` 下的页面（服务端渲染 HTML + `assets/page.js`，不用构建）：记忆（列表/搜索/按情绪筛/详情/改/标过时/归档/恢复/修改历史）、
  日期线（按月翻，每天一页）、里程碑、沉淀（待选/已选入/已写成/已跳过）、整理（失败的段看原话、重试）、写重了、没想起。
  每页都有 `/memory/api/…` 的 JSON 版。旧地址 `/memory/dashboard` 307 到 `/memory/`。
- 认证：Bearer（同 `/weimian/tools`）。写请求要 JSON，带 Origin 时要和 `X-Weimian-Browser-Host` 同源；浏览器端从 Home 的
  `/api/auth/me` 拿 CSRF token 带上。在记忆页里看、搜不算"被想起"。
- 改记忆走 `memories.update`，每次留一版，actor 记 `page`（历史里显示"她的名字（记忆页）"）。受保护的身份入口在这里能改。
- 重试整理失败的段要 `WEIMIAN_MODEL_ORGANIZE`（或 `_BACKGROUND`）；在后台跑，页面几秒问一次。每天的整理正在跑时不让重试。
- 名字：`WEIMIAN_AI_NAME` / `WEIMIAN_USER_NAME`；页面上把 `WEIMIAN_MAIN_SESSIONS` 里的窗口显示成"主聊天"。
- 演示数据和截图：`python -m tests.memory_page_demo OUT_DIR` 把各页 HTML 存下来（内容是编的），再用 playwright 截图。

## 防撤退（第 6 步）

`weimian_memory/anti_retreat.py`：

- `AntiRetreatFeature`：每轮回复后判断是不是在吵架/推开/关系不安且容易缩成助手腔（≥0.55），命中就在**下一轮**
  带一次"仅你可见"的提醒（放在召回卡片后面）；带过之后同窗口至少隔 6 轮且 10 分钟；同一窗口同时只判断一个；判断最多等 4 秒。
- 模型出错只记日志，聊天照常。
- 表 `anti_retreat_state`（`anti_retreat.SCHEMA`），每个窗口一行 JSON；`anti_retreat.init(path)` 建表，可以反复跑。
- 某个窗口的状态：`anti_retreat.state(path, session)`（只读）。
- 用量分类：`memory_anti_retreat`。

已接上：`get_app` 里 `anti_retreat.init`，`AntiRetreatFeature` 进 features；`/health` 里有 `feature_<名字>`。

模型由 `task_models` 的 `anti_retreat` 任务决定（记忆页「模型」里能切换、停用）；没配模型就不跑。名字用 `WEIMIAN_AI_NAME` / `WEIMIAN_USER_NAME`（不写死）。

## 图片记忆（需求 12）

`weimian_memory/images.py`，表 `memory_images`（store.py）。Scene 挂图：只存缩略图和写入时看图模型写的描述，描述单独算文字向量。
参数格式、规则见 [docs/tools.md](docs/tools.md)"图片"一节。

- 写：`write` / `promote_event_to_scene` / `edit_memory` 收 `images`（Home 读附件、缩图、写描述后传过来），`edit_memory` 还收 `remove_images`。
  这里不调看图模型、不解码图片（镜像不用装 Pillow），只看文件头核对格式、大小、尺寸。
- 读：`read` 给描述/备注/尺寸，搜索结果写"有 N 张图"；缩略图 `GET /memory/api/images/{id}/{n}`（Bearer）给记忆页。
- 搜：图片描述进关键词，并单独一路向量。
- 自动召回（recall.py 第 8 点）：本轮末尾有 Home 的看图结果时，拿它和图片描述比，像的另外重排一次；没发图和以前一样。
- 向量没算成的图片描述跟着向量队列补（`vectors.fill_pending`），`/health` 显示 `images_vectors_pending`。

## 配置

| 环境变量 | 说明 |
|---|---|
| `WEIMIAN_MEMORY_TOKEN` | Home 调用时带的 Bearer，至少 16 位 |
| `WEIMIAN_MEMORY_DATA` | 数据目录，默认 `/data` |
| `WEIMIAN_MEMORY_MODELS` | 模型清单，默认 `$WEIMIAN_MEMORY_DATA/models.json` |
| `WEIMIAN_AI_NAME` / `WEIMIAN_USER_NAME` | 自动召回送重排时把她说的"你的/我的"换成这两个名字（和旧系统设置里的一样）；不填就不换 |
| `WEIMIAN_MODEL_ORGANIZE` / `WEIMIAN_MODEL_BACKGROUND` | 后台整理 Event 用的模型，填模型清单里的公开名；不填就不整理 |
| `WEIMIAN_MAIN_SESSIONS` | 整理哪些会话（主私聊的 X-Weimian-Session-Id，逗号分隔）。每天北京时间 4 点后整理一次，起点 meta `organize_since`（切换时设），没设不跑 |
| `WEIMIAN_MEMORY_ANTHROPIC_MAX_TOKENS` | 调用方没给 max_tokens 时的默认值，默认 1024（和旧系统一样） |
| `WEIMIAN_EMBED_API_KEY` / `WEIMIAN_RERANK_API_KEY` | 向量/重排服务的 key（重排不填就用向量的）；不填：搜索只按关键词，写入不查重，向量排队 |
| `WEIMIAN_EMBED_URL`、`WEIMIAN_EMBED_MODEL` | 向量接口地址（OpenAI 兼容 /embeddings）和模型名，必填，不写死服务商 |
| `WEIMIAN_RERANK_URL`、`WEIMIAN_RERANK_MODEL`、`WEIMIAN_RERANK_STYLE` | 重排地址（不填用向量的）、模型名、接口格式 `rerank`（默认）/ `reranks` |
| 模型清单里 `api_key_env` 写的名字 | 各中转站的 key |
| `WEIMIAN_EMBED_DIM` / `WEIMIAN_EMBED_BATCH` | 可选：向量维度（传 dimensions，不填不传）、一次最多几条（默认 32） |
| `WEIMIAN_MODEL_BACKGROUND_FALLBACK` | 备用模型（模型清单公开名），和主模型不同且配了才用 |
| `WEIMIAN_MODEL_SCENE_EVIDENCE` | 场景证据核对用的模型；不填用代码内置默认 |
| `WEIMIAN_MODEL_THREADS` / `WEIMIAN_THREAD_BATCHES` | 旧记忆自动补归线：默认不开，设了模型才跑；批数默认 6 |
| `WEIMIAN_ORGANIZE_LOOKBACK_DAYS` | 整理 Event 往回看几天，默认 3 |
| `WEIMIAN_SELF_CONTEXT` | 默认 1（开），设 0 关掉 |
| `WEIMIAN_BACKUP_DIR` / `_KEEP` / `_HOUR` / `_AUTO` | 库备份：目录（默认 数据目录/backups）、留几份（默认 7，手动和自动一起算）、每天北京时间几点后自动备份（默认 3）、设 0 关掉自动备份 |
| `WEIMIAN_LEGACY_DB` / `_INDEX` / `_PORTRAIT` | 只在从旧库迁移导入时用：旧库、旧索引、旧画像文件路径（画像默认 数据目录/portrait_state.json） |

完整样例（全是占位符和默认值）见仓库根目录 `.env.example`。

## 测试

不联网、不花钱，借 Home 的测试镜像跑（里面已有 fastapi/httpx/pytest）：

```sh
sudo docker run --rm --network none -v "$PWD":/src:ro -w /src \
  -e PYTHONPATH=/src -e PYTHONDONTWRITEBYTECODE=1 --entrypoint python \
  your-test-image:latest -m pytest -q -p no:cacheprovider tests
```

- `eval/cases_private.py`：召回测试集（47 条，含真实生活内容），只在本机，不进 git。
