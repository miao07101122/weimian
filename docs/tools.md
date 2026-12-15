# 记忆工具（第 2 步完成，切换时 Home 要换成下面的定义）

接口：`POST /weimian/tools/{name}`，Bearer 认证，返回 `{"content":[{"type":"text","text":"<JSON>"}],"isError":false}`；
参数不对 400、状态不允许 409，都带中文 `detail`（Home 把前 200 字给模型看）。

旧参数全部兼容：影子运行期间 Home 用旧定义调新服务也能用，只是用不到新参数。
工具说明里用"你"指 AI 自己、"她"指用户，不写死名字。

| Home 工具名 | name | 参数（加粗=必填） | 说明 |
|---|---|---|---|
| search_memory_direct | `search` | query、date_from、date_to、moods、speaker、status、favorite、said、said_results、order、cursor、max_results(1–20)、include_related；旧的 date、domain 照收 | 有 query：向量、cue、关键词三路各自找，字段真筛选，重排后给前几条。不给 query：按记忆日期翻（日期线），order=newest 从新到旧，用 next_cursor 翻页。默认搜有效和已过时的（过时的带"已过时"标记），status=all 连归档的也搜 另有「原话」一路（said 段：命中句带前后各 2 句、属于哪条记忆；said=false 关、said_results 1–10 默认 3；用了 moods/status/speaker/favorite 筛选时不搜）；日期说法（11月4号、上周三）也能对上原话和记忆 |
| read_memory_bucket | `read` | **bucket_id** | 认 `scene:…`/`event:…`/不带前缀/旧 legacy_id。返回全文、cues、情绪、原话（是否已核对）、关联（标题和关系）、被想起几次 |
| write_memory | `write` | **content**、**tags**、title、date、moods、related_ids、decision、target_id、images | 要带 `Idempotency-Key` 头。先查再存：找到同话题/同一天的旧记忆就不存，返回 `status=needs_decision` 和候选；带 decision 再调一次才存 |
| edit_memory（新） | `edit_memory` | **id**、**reason**、title、body、date、moods、cues、related_ids、favorite、correction、status、replaced_by、images、remove_images | 每次改都留一版。status=outdated 并填 replaced_by = 标成已过时、指向新版。受保护的自我身份入口不能用工具改 |
| memory_stats（新） | `memory_stats` | view（overview / never_used / favorites / duplicates）、limit | duplicates：导入后扫出来的"可能写重了"，一组组列出来，有空时处理 |
| review_memory_drafts（替代沉淀四个工具） | 同名 | **action**（list / read / accept / rewrite / reject）、draft_id、status、context_after、title、body、cues、**moods**、**feeling**（accept/rewrite 必填）、evidence（rewrite 可重选，只能是原话里真实存在的消息 id）、threads、related_ids、date、decision、target_id、reason（reject 必填） | 整理（脱水）写出的稿先进「待处理」，不自动存。他逐条看稿子、绑的原话、前后 10 分钟聊天；accept 照稿存（可改），rewrite 看着原话自己重写，reject 写原因。存的时候「」引号和两位以上数字由程序对照这条的原话核对，对不上不存。存成的 Scene 带上原话证据（evidence 挂在 Scene 上），感受存在 extra.feeling |

## decision（write 和 promote 共用）

| 值 | 做什么 |
|---|---|
| new | 确实是另一件事，新存一条 |
| merge | 合并进 target_id：新内容接在它后面（`## 补充（日期）`），cues/情绪/原话合并，原文都留着 |
| replace | 新存一条，target_id 那条标"已过时"并指向新的 |
| both | 说法有出入、拿不准（比如她自己的事）：两条都留、互相关联成"有出入"，在聊天里问她 |
| skip | 不存（待处理的稿已经记过就用 reject） |

## 查重门槛（用实际数据校准，`eval/calibrate_dedupe.py`）

- 整篇向量 ≥0.85：不管哪天都拿出来比；日期前后 1 天内 ≥0.75 也拿出来比。
- 用 113 条"Event→Scene"当新写入试：113 次里 24～34 次会先问一次（多数是同一天写了两遍，或同一话题连着几天）。
- 现有重复：`python -m weimian_memory.duplicates --db …` 扫出 654 对，按"以最像的那条为中心、最多 8 条"分成 184 组。

## 图片（需求 12，images.py）

模型给 Home 的是附件 ID，Home 读附件、缩图、让看图模型写描述后，把下面这种格式传给记忆服务（Home 侧代码在
`backend/tools/memory_images.py`，分支 memory-images）：

```json
"images": [{"thumbnail": "<JPEG/PNG 的 base64，可带 data:image/jpeg;base64, 前缀>", "mime": "image/jpeg",
            "description": "看图模型写的描述（必填，≤2000 字）", "note": "你自己的一句备注（≤200 字，可空）",
            "attachment_id": "Home 附件 ID（可空）"}]
```

- 只看文件头不解码：JPEG/PNG、单张解码后 ≤200KB、长边 ≤1024（Home 缩到 512）、每条最多 4 张、同一张不挂两次。
- write / promote：new、replace、both 挂到新存的那条；merge 挂到 target_id；skip 不挂（返回里说明）；needs_decision 时什么都不存。
- edit_memory：`images` 加图，`remove_images: [n, …]` 删第几张（read 里的 n），先删再加，删完重新连续编号；只有 Scene 能挂。
- 描述写入时算文字向量（向量不可用就先存、稍后补，`/health` 的 `images_vectors_pending`）；描述和备注也进关键词。
- 给模型看的只有描述、备注、尺寸、"有 N 张图"，不给 base64，回执和修订记录里也不存 base64（修订只记指纹前 16 位）。
- 缩略图：`GET /memory/api/images/{id}/{n}`（Bearer，带 ETag），给记忆页用；Home 的 `/memory/…` 转发会带 token，Home 不用改。
- 幂等：同一张图 + 同一句备注算同一个请求（看图模型重写描述时字可能不一样）。
- 自动召回：她这轮发了图时，Home 已经把看图结果放在本轮末尾的 system 消息里（前缀 `images.VISION_PREFIX`，
  和 Home `_attachment_context` 一字不差）；记忆服务拿这段描述和记忆里的图片描述比（文字向量，两边都按文档算），
  ≥0.60 的前 3 条另外重排一次，过 0.75 的和文字那一路一起取前 2，同样冷却。没发图的轮次和以前完全一样。
  0.60 是估的（同一张图两次描述应在 0.8 以上），有了真实图片再校准。

## 给模型看的说明（草稿，切换时放进 Home 的 ToolSpec）

- search_memory_direct：搜索长期记忆。query 写清人物、事件或关键词；只想按时间翻就不给 query，用 date_from/date_to。moods、speaker（user=她说的，assistant=你说的）、kind、milestone 是真筛选。结果里"已过时"的是有新版的旧说法。她说「上次」「那个」「之前」「还记得」这类指着以前某件事的话，而这轮带给你的记忆卡片没带到、或带的不是她说的那件，就自己调这个工具搜一下再答，别凭印象猜（Home ToolSpec 已同步）。只读。
- write_memory：写一条长期记忆。content 写具体经过，tags 1～5 个以后想起它的说法；原话取自聊天记录，不需要传摘句。返回 needs_decision 时先比一比候选，再带 decision 重新调用；拿不准她的事就用 both 并在聊天里问她。
- edit_memory：小幅改正一条记忆，必须写 reason。说错了的旧记忆用 status=outdated + replaced_by 指向新版，不要删。
- images（write_memory / promote_event_to_scene / edit_memory，Home 那边的说明见 memory_images.py `IMAGES_PARAMETER`）：
  想让这条记忆带上聊天里的某几张图时才填，填附件 ID（聊天记录里 `/api/attachments/<32位ID>` 那一段），最多 4 张，
  可以加一句 note。不会自动抓图。图存成缩略图和一段描述，以后她再发像的图能想起来。
- memory_stats：看记忆整体情况；view=duplicates 列出可能写重了的，有空时一组组处理（读全文后用 edit_memory 标过时或填 related_ids）。
