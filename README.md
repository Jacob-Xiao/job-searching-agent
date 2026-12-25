# 寻岗 · Job Scout

[中文](#zh) · [English](#en) · [运行截图 / Screenshots](#screenshots) · [本机运行 / Quick start](#run) · [验证 / Verification](#verify) · [操作手册](OPERATIONS.md)

**在本地岗位库中筛选职位，按需查询公开招聘页，随时回到上一次的搜索结果。**

Search a local job catalog, optionally check public listings, and reopen the results you saw earlier.

本项目是单机开发预览，界面以简体中文为主。支持北京、上海、杭州、深圳、广州和独立的远程岗位预览。

Single-process development preview with a Chinese interface, five mainland cities and a separate remote-job view.

**智能寻岗 / Guided search** · 启用 DeepSeek 后，先判断输入是否明确，再决定是否追问、检索岗位或浏览新来源。[工作流程](#agent) · [Tools and workflow](#agent-en) · [真实模型验收 / Live review test](#live-review)

<a id="screenshots"></a>

## 运行截图 / Screenshots

以下截图来自同一次实际运行，使用独立访客环境和临时演示账号。左侧为桌面端，右侧为 Chrome 模拟的移动端。点击图片可查看原图。

Captured in Chrome at desktop (1440 × 900) and emulated mobile (390 × 844) sizes using an isolated guest profile and a temporary demo account. Select an image for full resolution.

### 联网搜索 · Web search

搜索「杭州产品经理」时，8 个平台共返回 81 条网页，过滤和合并后展示 10 个岗位。桌面端右侧显示分站统计，移动端点「查看分站统计」即可跳转。

This search for product managers in Hangzhou returned 81 pages across eight sites. Filtering and deduplication left 10 jobs. See the site breakdown on the right, or tap the link above the mobile results.

<p align="center">
  <a href="docs/screenshots/desktop-search.png"><img width="76%" src="docs/screenshots/desktop-search.png" alt="桌面端 · 杭州产品经理的联网岗位与分站统计 / Hangzhou product manager results and site breakdown"></a>
  <a href="docs/screenshots/mobile-search.png"><img width="22%" src="docs/screenshots/mobile-search.png" alt="移动端 · 杭州产品经理的岗位卡片与核验标记 / Job cards and verification status for Hangzhou product managers"></a>
</p>

### 历史会话 · Session history

从侧栏切回「上海主厨」，直接查看上次保存的 9 个岗位，无需重新搜索。打开会话旁的「…」可以重命名或删除。

Switch back to the Shanghai head chef search to see the same nine jobs without rerunning the search. Use the menu beside a session to rename or delete it.

<p align="center">
  <a href="docs/screenshots/desktop-history.png"><img width="76%" src="docs/screenshots/desktop-history.png" alt="桌面端 · 上海主厨的原搜索结果与会话菜单 / Restored Shanghai chef results and session menu"></a>
  <a href="docs/screenshots/mobile-history.png"><img width="22%" src="docs/screenshots/mobile-history.png" alt="移动端 · 侧栏中的两条会话与重命名、删除操作 / Two sessions with rename and delete actions in the drawer"></a>
</p>

### 访客收藏 · Guest favorites

未登录时，从两次搜索中各收藏一个岗位。在「收藏的岗位」里可以查看原站或取消收藏。

A guest bookmarked one job from each search. Open Favorites to visit the original listings or remove a bookmark.

<p align="center">
  <a href="docs/screenshots/desktop-favorites.png"><img width="76%" src="docs/screenshots/desktop-favorites.png" alt="桌面端 · 访客收藏的杭州和上海岗位 / Guest bookmarks from Hangzhou and Shanghai"></a>
  <a href="docs/screenshots/mobile-favorites.png"><img width="22%" src="docs/screenshots/mobile-favorites.png" alt="移动端 · 两条访客收藏及原站入口 / Two guest bookmarks with links to the original listings"></a>
</p>

### 登录合并 · Merge on sign-in

登录后，侧栏确认 2 条会话和 2 个收藏已归入演示账号。当前仍是「杭州产品经理」，原联网结果和收藏状态都保留了下来。

After sign-in, the sidebar confirms that both sessions and both bookmarks moved to the demo account. The Hangzhou search stays open with its original results and bookmark status.

<p align="center">
  <a href="docs/screenshots/desktop-merge.png"><img width="76%" src="docs/screenshots/desktop-merge.png" alt="桌面端 · 登录合并提示和保留的杭州岗位 / Merge confirmation beside the original Hangzhou results"></a>
  <a href="docs/screenshots/mobile-merge.png"><img width="22%" src="docs/screenshots/mobile-merge.png" alt="移动端 · 侧栏提示已合并两条会话、保留原联网结果并新增两个收藏 / Drawer confirming two merged sessions, preserved results and two bookmarks"></a>
</p>

**SVG 设计稿 / Design mockups** &nbsp; [桌面端 / Desktop](design/session-merge-desktop.svg) · [移动端 / Mobile](design/session-merge-mobile.svg) · [会话合并 / Sign-in flow](design/session-merge-flow.svg) · [收藏 / Favorites](design/web-favorites-library.svg)

<a id="zh"></a>

## 中文

在首页输入「上海主厨」，再新建一次「杭州产品经理」搜索。左侧会出现两个会话。点击任意一个，页面会显示当时保存的联网岗位、搜索时间、原站入口和分站统计。即使把两个会话改成相同标题，仍能分别打开。访客登录后，会话和联网收藏会一起归入账号。

**读结果时要区分两种时间。** 联网标签展示上一次成功保存的结果，原站可能已经撤岗。本地标签会重新检查来源许可、岗位有效期和当前证据。两边的计数独立，联网链接不计入本地岗位总数。应用不代投简历。

<a id="architecture"></a>

### 架构与数据流

应用以 Django 为入口。HTML 页面和 JSON API 共用查询契约和搜索服务，PostgreSQL 保存可恢复的业务状态。进程内缓存负责短期快照、编辑锁和部分限流。下图的箭头表示数据依赖，具体调用顺序见后面的编排步骤。

```mermaid
flowchart TD
    UI["网页 / Web UI"] --> V["Django views"]
    API["JSON API"] --> V
    V -->|模型已启用 / Free text| A["无工具判断 / Input review"]
    A -->|clarify| Q["补充条件 / Clarify"]
    A -->|ready| P["普通搜索 / SearchSpec"]
    V -->|组合筛选或本地模式| P
    A -->|ready| T["智能寻岗 / AgentTask"]
    T --> G["规划与工具 / Planner and tools"]
    G -->|ask_user| Q
    G --> L
    G --> W
    G --> F["发现来源 / Browser and evidence"]
    F --> DB
    T --> H
    P --> O["search.py · create / change / result"]
    O --> L["本地 / Recall → Match → Rank"]
    O --> W["联网 / web_jobs.search"]
    W --> S["DeepSeek Search"]
    W --> D["原站核验 / Detail checks"]
    W -.-> C["标题分类 / Title model"]
    L --> R["Snapshot"]
    W --> R
    R --> K["进程缓存 / Local cache"]
    R --> H["网页历史 / SearchSession"]
    H --> DB[("PostgreSQL")]
    I["来源同步 / Ingestion"] --> DB
    DB --> L
    DB --> B["保存条件复查 / Saved-search review"]
```

| 层 | 职责与代码入口 |
|---|---|
| 交互与请求 | [路由](jsa/urls.py)、[视图](jobs/views.py) 和 [页面模板](jobs/templates/jobs/) 处理表单、CSRF、会话归属、翻页和移动端抽屉。页面由 Django 渲染，原生 JS 管理局部交互。 |
| 查询契约 | [contracts.py](jobs/contracts.py) 要求 `text`、`spec` 二选一。[natural.py](jobs/natural.py) 提取条件，[revisions.py](jobs/revisions.py) 限定可编辑字段。硬条件放在 `must`，排除项放在 `exclude`，偏好放在 `prefer`。 |
| 岗位与来源 | [sources.py](jobs/sources.py) 管理许可、暂停与撤权。[ingestion.py](jobs/ingestion.py) 和适配器同步授权数据。[models.py](jobs/models.py) 用 `Posting` 表示来源记录，用 `Opportunity` 关联同一机会的多个入口。来源目录中的链接不会自动入库。 |
| 本地匹配 | [recall.py](jobs/recall.py) 利用 PostgreSQL 标题索引缩小候选集。[matching.py](jobs/matching.py) 逐条判定满足、待确认或排除。[ranking.py](jobs/ranking.py) 计算可解释分数。 |
| 联网检索 | [web_jobs.py](jobs/web_jobs.py) 负责分站查询、来源发现与去重。[job_details.py](jobs/job_details.py) 核验已支持平台的单岗链接。 |
| 模型与工具 | [deepseek.py](jobs/deepseek.py) 负责输入判断、别名提取、标题分类和模型请求计数。[planner.py](jobs/agent/planner.py) 选择下一步，[runtime.py](jobs/agent/runtime.py) 校验并执行。 |
| 个人工作区 | [history.py](jobs/history.py) 保存搜索状态，[favorites.py](jobs/favorites.py) 处理收藏与登录合并，[review.py](jobs/review.py) 对已保存条件运行本地复查。 |

<a id="agent"></a>

### 先判断输入，再选择搜索路径

首页的发送按钮执行普通搜索。启用模型且额度可用时，大陆岗位首页还会显示 **智能寻岗**。两条路径都先检查输入格式与隐私，再把自然语言输入交给 DeepSeek 判断。此时请求中没有工具定义。

- **需要补充**　例如「你好」「随便找个工作」或「杭州明天适合晒被子吗？」。模型返回 `clarify`，页面保留原文并提示修改，API 返回 HTTP 422 和 `clarifications`。不新建搜索、不提交后台任务。已有任务保留原问题和版本。
- **条件明确**　例如「你好，想找杭州的工作」。模型返回 `ready` 后，普通搜索解析条件，智能寻岗才创建或继续任务。智能寻岗会结合上次追问和已确认条件理解「可以」等短答。
- **模型不可用**　已启用判断但调用超时、响应无效或额度耗尽时，暂停处理并提示重试或使用组合筛选。默认 `JSA_DEEPSEEK_LIMIT=0` 时，普通搜索使用本地规则，智能寻岗关闭。组合筛选和结构化 `spec` 不调用模型判断。

### 智能寻岗如何调用工具

每轮先调用 `update_requirements` 拆分硬条件、偏好、排除项和待核实事项。若仍无法生成有效的 `SearchSpec`，下一步只能 `ask_user`。有可执行条件时，模型根据结果选择继续调查、追问或结束。执行器每步只开放当前可用的[工具](jobs/agent/tools/registry.py)，按[参数契约](jobs/agent/contracts.py)检查模型输出。

| 用途 / Purpose | 工具 / Tools |
|---|---|
| 拆解、追问与结束 / Requirements and dialogue | `update_requirements`, `ask_user`, `finish_task` |
| 本地检索、评估与排序 / Local results | `search_local`, `evaluate_jobs`, `rank_jobs` |
| 复用八站工作流与单岗核验 / Existing search and verification | `search_web`, `verify_job` |
| 查看与发现来源 / Source discovery | `list_sources`, `discover_sources` |
| 浏览公开页面与提取线索 / Browsing and evidence | `browser_open`, `browser_snapshot`, `browser_interact`, `extract_jobs` |
| 查看检索统计 / Progress | `get_search_stats` |

例如「上海酒店主厨，必须双休，优先查酒店官网」。智能寻岗可以先查本地和分站结果，再发现企业招聘入口，按任务内的链接编号打开公开页面，提取带来源和核验时间的片段。网页片段是待核实线索。新来源不会自动进入岗位库。浏览器限制访问目标和可操作控件，不接收模型提供的任意脚本，不登录、不代投。

后台线程按轮执行，每轮最多 12 次规划决策，时间预算 180 秒。每个任务最多 10 轮、30 次浏览器文档请求、64 条候选链接和 8 个新增主机。任务及步骤保存在 PostgreSQL，停止任务后迟到的结果不会写回。进程重启不会自动恢复执行。

### 普通搜索编排器

普通搜索采用 [search.py](jobs/search.py) 的固定流程和 [web_jobs.py](jobs/web_jobs.py) 的并发任务。智能寻岗也可通过 `search_web` 调用这套分站检索流程。

1. **解析。** `views.home` 或 `views.start` 接收请求。启用模型时，普通搜索在同一次输入判断中提取别名，再由本地规则生成并校验 `SearchSpec`。组合筛选直接提交结构化条件。遇到无法判断的金额或相互矛盾的条件，返回 422 并要求澄清。
2. **创建。** `create` 为每次搜索分配 UUID 和 `Snapshot`。符合条件的 `china` 文本搜索先执行 `fetch_web`，随后 `freeze` 固定本地次序。并行发生在联网分支内部。远程预览和结构化新搜索跳过分站检索。
3. **联网。** 从硬条件提取城市和职位词，缺少职位时可用已知技能。最多 8 个线程分站查询近 30 天的索引，每站最多 40 条，搜索阶段最多等待 7 秒。过滤日期、域名、关闭提示和重复链接后，交错安排各站候选，避免单个站点占满核验队列。
4. **核验和合并。** 另一个 8 线程池读取详情，同时按批次判断标题。保留关键词命中或语义命中的候选，再排除已关闭、标题变化和地点冲突的记录。优先展示已核验、索引日期较新的岗位。仅在可靠公司、规范化职位和单一城市匹配时合并，其他链接保留为同岗入口。最多展示 10 个岗位。7 秒仅覆盖分站搜索，整轮还要等待详情和分类。
5. **本地排序。** 在许可和时效范围内召回候选，按机会分组并选取证据最合适的来源。硬条件失败的记录排除，证据不足的记录单列。相关性默认权重为职位 40、技能 25、偏好 20、新鲜度 10、证据 5，仅对启用项归一化。新鲜度半衰期为 14 天。也可按发布时间排序。
6. **提交与读取。** 网页搜索写入 `SearchSession`。读取时 `snapshot` 校验归属和版本，`result` 重新检查本地岗位。签名游标包含快照标记、修订号、位置和分组。过期写入或失效游标返回 409，越权或不存在的会话返回 404。

| 操作 | 状态变化 | 是否重新联网检索 |
|---|---|---|
| 打开历史、切换会话、翻页、改名、收藏 | 读取已有结果，或只修改对应元数据 | 否 |
| 追问、移除条件、改偏好、撤销 | 基于当前条件生成新修订，撤销最多回退 10 步 | 已有联网搜索的硬条件发生变化时可能检索 |
| `preview` | 在本地可用子集试算新增匹配数，保留原修订 | 否 |
| `refresh` | 重建快照。已保存的联网结果在刷新失败或额度不足时保留 | 联网会话可重新检索 |
| `supplement` | 请求固定来源的一个数据切片，完成后不改动当前快照 | 可访问来源接口，不调用分站搜索 |

### Context window 设计

系统把**长期搜索状态**和**本次模型可见内容**分开。输入判断和标题分类只发送系统指令和数据消息。智能寻岗的规划请求还可带上一步工具调用及结果。代码按字符、候选条数和响应大小限制上下文，没有按模型分词器计算完整输入长度。

| 环节 | 可见内容与上限 | 校验和回退 |
|---|---|---|
| 输入判断与别名 | 每次输入最多 500 字符。智能寻岗续答包含上个问题与计划 | 只有明确的 `ready` 才可继续。普通搜索最多采用 8 个别名，源片段必须唯一、连续且互不重叠，目标须在词表内 |
| 智能寻岗规划 | 当前计划、统计、剩余额度、最近 8 步、最多 20 条链接引用和 6 组证据。每轮首步附输入原文 | 每步一次工具调用，输出上限 1,800 tokens。执行前检查工具权限和参数，写回前检查任务状态和版本 |
| 分站搜索 | 城市、职位或技能词，加站点和日期限定。每站最多 40 条，最多 8 站 | 独立的 Search 接口，`need_content=false`。保留各站超时、额度不足及过滤原因 |
| 职位语义分类 | 目标职位词及本批编号标题，每批最多 48 条，每条取前 80 字符 | 仅接受本批内不重复的合法编号。无效、超时或额度用尽时，该批仍可依赖关键词 |
| 原站详情 | 核验器读取页面前 256,000 字节，网络操作超时 3 秒 | 正文在本地处理，不送入分类提示。核验标志只表示标题和适用城市有证据，薪资及在招状态须到原站确认 |

[模型客户端](jobs/deepseek.py) 使用 `deepseek-flash`，关闭思考，温度为 0。输入判断和标题分类要求 JSON，单次输出上限 256 tokens，网络操作超时 8 秒，失败不自动重试。模型响应体上限为 32 KiB。普通搜索最多需要 1 次输入判断和 7 批标题分类（8 × 40 个候选）。分站查询另计最多 8 次。

<a id="example-spec"></a>

**示例**　「上海主厨」会产生下面的条件。接着输入「只看杭州」，本地编辑器以当前条件为基础替换城市，保留 `head_chef`。保存时修订号递增。另起「杭州产品经理」会生成独立的 `product_manager` 会话。

```json
{
  "schema_version": 1,
  "revision": 1,
  "must": {
    "role_any": ["head_chef"],
    "work_options_any": [{"city_any": ["CN-Shanghai"]}]
  },
  "unknown_policy": "separate",
  "sort": "relevance"
}
```

### 会话、收藏与恢复

- **网页历史**保存在 PostgreSQL。30 分钟是页面快照缓存期限。缓存失效后按 UUID 恢复结构化条件、最近 10 步撤销、联网结果及时间，重新检查本地数据。只保存可展示的联网字段，历史上从未保存的结果无法补回。
- **独立 API 搜索**使用 15 分钟临时缓存。登录会话另有 30 分钟有效期，并设置为关闭浏览器时过期。重新登录可以访问账号历史。
- **访客归属**依赖有效期一年的 HttpOnly 随机 Cookie，数据库只存其摘要。清除凭据后无法找回未合并记录。登录信号在事务中将当前浏览器的会话原地转入账号，同名保留，联网收藏按链接去重。退出后访客无法访问已转入账号的会话。
- **保存条件**用于后续复查，独立于会话和收藏。首轮成功复查建立基线，后续比较获准跟踪的本地数据，在站内提示变化。删除历史不会删除独立收藏或已保存条件。

<a id="en"></a>

## English

Search for `上海主厨` (head chef in Shanghai), then start another search for `杭州产品经理` (product manager in Hangzhou). Open either session in the sidebar to see its original web listings, search time, source links and per-site counts. Giving both sessions the same title keeps them separate. Signing in brings this browser's guest sessions and web bookmarks into your account.

**The two result tabs have different time semantics.** Web results reflect the last saved search. A listing may have closed since then. Local results are checked against current source permissions, expiry and available evidence. Each tab has its own count. Job Scout opens the original application site and leaves submission to the user.

### Architecture and data flow

See the [shared data-flow diagram](#architecture). Django serves HTML and a JSON API over the same search contract. PostgreSQL holds durable application state. A process-local cache holds working snapshots, edit locks and some rate limits. The runtime is designed for one local process.

| Layer | Responsibility and implementation |
|---|---|
| Interface | [Routes](jsa/urls.py), [views](jobs/views.py) and [templates](jobs/templates/jobs/) handle forms, CSRF, access checks, pagination and the mobile drawer. Django renders the pages. Vanilla JavaScript handles actions such as renaming sessions and undoing a bookmark change. |
| Query contract | [contracts.py](jobs/contracts.py) accepts either `text` or `spec`. [natural.py](jobs/natural.py) extracts constraints. [revisions.py](jobs/revisions.py) restricts editable fields. `must` holds requirements, `exclude` holds disqualifiers and `prefer` affects ranking. |
| Sources | [sources.py](jobs/sources.py) governs permissions, pauses and revocation. [ingestion.py](jobs/ingestion.py) and source adapters synchronize approved data. In [models.py](jobs/models.py), a `Posting` represents one source record. An `Opportunity` can group several records for the same opening. Directory links do not automatically enter the catalog. |
| Local retrieval | [recall.py](jobs/recall.py) uses PostgreSQL title indexes to narrow the candidate set. [matching.py](jobs/matching.py) evaluates each record as pass, unknown or fail. [ranking.py](jobs/ranking.py) exposes the score components. |
| Web retrieval | [web_jobs.py](jobs/web_jobs.py) schedules per-site queries, selects candidates and deduplicates results. [job_details.py](jobs/job_details.py) checks allowlisted HTTPS job pages. [deepseek.py](jobs/deepseek.py) handles alias extraction and title classification. |
| Workspace | [history.py](jobs/history.py) persists searches. [favorites.py](jobs/favorites.py) handles bookmarks and sign-in transfers. [review.py](jobs/review.py) rechecks saved criteria against eligible local data. |

<a id="agent-en"></a>

### Input review and guided search

The send button runs ordinary search. With a working DeepSeek key and remaining model budget, the mainland start page also offers **智能寻岗** (guided search). Both paths check natural-language input before starting work. The review request exposes no tools.

- A greeting, noise, an unrelated request or contradictory requirements should return `clarify`. The UI keeps the text for editing. The API returns HTTP 422 with `clarifications`. No new search or worker starts. An existing task keeps its pending question and revision.
- A `ready` verdict lets ordinary search parse the criteria or guided search create or resume a task. Guided review includes the previous question and plan so a short reply such as “yes” can be meaningful.
- A timeout, invalid response or exhausted model budget blocks the request when review is enabled. With the default `JSA_DEEPSEEK_LIMIT=0`, ordinary search uses local rules and guided search is unavailable. Structured filters and `spec` bypass model review.

The [planner](jobs/agent/planner.py) chooses one of the [15 tools listed above](#agent) per step. It starts each turn with `update_requirements`. Without an executable `SearchSpec`, only `ask_user` is available next. With one, it can reuse the existing eight-site workflow, discover new sources, open task-scoped link IDs, inspect public pages, save excerpts or ask for clarification. The [executor](jobs/agent/tools/registry.py) validates tool availability and arguments. Browser controls are restricted. Discovered pages provide leads and do not grant permission to import listings.

Each background turn has a budget of 12 planning decisions and 180 seconds. A task allows up to 10 turns, 30 browser document requests, 64 links and eight additional hosts. PostgreSQL retains progress. Stopping a task prevents late results from being committed. A restart does not automatically resume execution.

### Ordinary search orchestrator

The orchestrator consists of explicit control flow in [search.py](jobs/search.py) and concurrent work in [web_jobs.py](jobs/web_jobs.py). Django selects the path from the requested action. Application code controls network destinations, database writes and changes to hard constraints.

1. **Parse.** `views.home` and `views.start` accept searches. When enabled, a single model request reviews the input and extracts aliases before local rules construct and validate a `SearchSpec`. The filter form supplies structured fields directly. Ambiguous amounts and contradictory constraints can trigger a 422 clarification.
2. **Create.** `create` assigns a UUID and a `Snapshot`. An eligible mainland text search runs `fetch_web` before `freeze` establishes local ordering. Concurrency sits inside the web branch. Structured searches and the remote preview skip per-site web search.
3. **Retrieve.** Extract city and role terms from hard constraints, with known skills as a fallback. Up to eight workers search the last 30 days of indexed pages, at most 40 hits per site. The orchestrator waits up to seven seconds for this stage. It filters dates, domains, closure signals and duplicate URLs, then interleaves sites so one host cannot fill the verification queue.
4. **Verify and consolidate.** A second eight-worker pool fetches individual listings while the service classifies titles in batches. A keyword or semantic match is required. Closed pages, changed titles and location conflicts are rejected. Verified results come first, then newer index dates. Reliable employer, normalized role and a single city must agree to merge entries. Alternate links remain available. At most ten listings are displayed. Detail checks and classification can extend the total time beyond seven seconds.
5. **Rank locally.** Retrieve permitted, unexpired records, group them by opportunity and select the best-supported record. Failed requirements exclude an opening. Incomplete evidence places it in a separate group. Relevance weights are role 40, skills 25, preferences 20, freshness 10 and evidence 5. Only applicable components enter the denominator. Freshness has a 14-day half-life. Users can also sort by publication time.
6. **Persist and read.** Browser searches write a `SearchSession`. On read, `snapshot` checks ownership and version. `result` rechecks local visibility. Signed cursors bind a snapshot stamp, revision, offset and group to the search. Stale writes and invalid cursors return 409. Missing or inaccessible sessions return 404.

| Action | State change | External work |
|---|---|---|
| Open history, switch, paginate, rename or bookmark | Read the snapshot or update metadata | No new web search |
| Refine, remove, prefer or undo | Apply a revision to the current criteria. Keep up to ten undo steps | Changed hard constraints can rerun an existing web search |
| `preview` | Estimate new matches against an available local subset without committing | Local only |
| `refresh` | Rebuild the snapshot. A failed or quota-limited refresh preserves previously saved web results | Web-enabled sessions can search again |
| `supplement` | Fetch one predefined source slice without mutating the current result snapshot | May contact a source feed directly |

### Context window design

The application separates **durable search state** from **what the model sees in one request**. Review and classification use one system instruction and one data message. Planning can also include the previous tool call and its result. Input limits use characters and item counts.

| Stage | Data and budget | Validation and fallback |
|---|---|---|
| Review and aliases | Up to 500 characters of input. Guided follow-ups include the pending question and plan | Only an explicit `ready` passes. Ordinary search accepts up to eight non-overlapping, unique literal spans and allowlisted targets |
| Guided planning | Current plan, stats, remaining limits, last eight steps, up to 20 link references and six evidence records. The first step gets the user input | One tool call per step, up to 1,800 output tokens. Check allowed tools and arguments before execution, then task status and revision before committing |
| Site search | City, role or skill terms with site and date restrictions. Up to eight sites and 40 hits per site | Separate Search endpoint with `need_content=false`. Timeouts, quota gaps and filtering reasons are tracked per site |
| Title classification | Target role terms and numbered titles from this batch only. Up to 48 titles, each clipped to 80 characters | Accept only unique in-range indices. If the response is invalid, times out or exceeds the request budget, keyword matches remain eligible |
| Listing verification | Read the first 256,000 bytes of an allowed listing with a three-second network-operation timeout | Page bodies stay out of classifier prompts. Verification concerns title and applicable city. Check compensation and current availability at the source |

The [model client](jobs/deepseek.py) requests `deepseek-flash` with thinking disabled, temperature zero and a 32 KiB response limit. Review and classification use JSON, up to 256 output tokens and an eight-second network-operation timeout without automatic retries. An ordinary search can require one review and up to seven classification batches for 320 candidates. The eight possible site-search calls use a separate budget.

**Example.** The [example contract](#example-spec) maps `上海主厨` to `head_chef` and `CN-Shanghai`. Following up with `只看杭州` (Hangzhou only) changes the city to `CN-Hangzhou` while retaining the role. The service increments the revision when committing the edit. Starting a new search for `杭州产品经理` creates a separate `product_manager` session.

### Sessions, bookmarks and recovery

- **Browser history** lives in PostgreSQL. The 30-minute page-cache lifetime controls the working snapshot. A cache miss restores the criteria, up to ten undo steps, saved web results and timestamp by UUID. Local availability is checked again. Only displayable web fields persist. Results never saved by older versions cannot be reconstructed.
- **Standalone API searches** use a 15-minute transient cache. The login session has a separate 30-minute lifetime and expires on browser close. Sign in again to access account history.
- **Guest ownership** uses a random HttpOnly cookie valid for one year. The database stores its digest. Clearing the cookie loses access to unclaimed data. On login, a transaction transfers this browser's rows in place, preserves duplicate titles and deduplicates web bookmarks by URL. Signing out prevents guest access to transferred sessions.
- **Saved searches** store criteria for future checks independently of history and favorites. The first successful review establishes a baseline. Later reviews compare local records approved for tracking and create in-app notices. Deleting history leaves independent bookmarks and saved criteria intact.

<a id="run"></a>

## 本机运行 / Quick start

需要 Python 3.12 或 3.13、uv 和独立的 PostgreSQL 开发库。推荐 PostgreSQL 17。迁移会创建 `pg_trgm` 扩展和 GIN 索引，需允许创建扩展或提前由管理员安装。

Use Python 3.12 or 3.13, uv and a dedicated development database, preferably PostgreSQL 17. [Migration 0003](jobs/migrations/0003_title_indexes.py) creates `pg_trgm` and GIN indexes. Allow extension creation or have the database administrator install the extension first.

### 1. 安装与配置 / Install and configure

```sh
git clone https://github.com/Jacob-Xiao/job-searching-agent.git
cd job-searching-agent
uv sync --locked --python 3.12
```

浏览器工具和界面测试按顺序尝试本机 Chrome、Edge 和 Playwright Chromium。若没有可用浏览器，运行 `uv run --frozen playwright install chromium`。

The browser tools and UI tests try Chrome, Edge and Playwright Chromium in that order. If none is available, run `uv run --frozen playwright install chromium`.

先创建数据库和角色，再通过当前终端或密钥管理器设置变量。项目直接读取进程环境。

Create the database and role first. Supply variables through the process environment or a secret manager.

| 变量 / Variable | 默认值 / Default | 用途 / Purpose |
|---|---|---|
| `JSA_DB_HOST`, `JSA_DB_PORT` | `127.0.0.1`, `55439` | PostgreSQL 地址。常规安装可改为 5432 / Database endpoint. Set 5432 for a typical installation |
| `JSA_DB_USER`, `JSA_DB_NAME` | `jsa`, `jsa_m1` | 开发角色和数据库 / Development role and database |
| `JSA_DB_PASSWORD` | `.local/pg.pass` if present | 本地密码文件仅为回退 / Local password file is a fallback |
| `JSA_SECRET_KEY` | 每次启动随机 / Random per process | 固定密钥可维持签名一致性，须保密 / Use a private stable key for consistent signing across restarts |
| `DEEPSEEK_API_KEY` | 未设置 / Unset | 两项可选云端功能共用 / Shared by the two optional cloud features |
| `JSA_DEEPSEEK_LIMIT` | `0` | 输入判断、别名、规划和标题分类共用 / Shared across review, aliases, planning and classification |
| `JSA_WEB_LIMIT` | `0` | 分站检索和发现新来源共用 / Per-site queries and source discovery |

### 2. 启动 / Start

```sh
uv run --frozen python manage.py migrate
uv run --frozen python manage.py check
uv run --frozen python manage.py runserver 127.0.0.1:8108 --noreload
```

打开 [首页 / Home](http://127.0.0.1:8108/)。如需账号，另开终端运行 `uv run --frozen python manage.py createsuperuser`，再在 [后台](http://127.0.0.1:8108/admin/) 创建普通账号。无默认账号。

Open the home page. For account features, run the command above in another terminal and create a regular account in the [admin](http://127.0.0.1:8108/admin/). No default user is included.

新库没有岗位。先核对来源许可和时效，再按[操作手册](OPERATIONS.md)同步，或启用下方联网检索。手册中的 8107 是另一示例端口，请以实际启动端口为准。开发服务器只绑定本机。

A new database starts empty. Check source permissions and freshness before synchronizing data, or enable web retrieval below. The [operations manual](OPERATIONS.md) uses 8107 as an alternative port. Use the port you started. Keep the development server on loopback.

```sh
# 诊断 / Inspect source health
uv run --frozen python manage.py source_health
# 可选联网同步 / Optional network sync after source approval
uv run --frozen python manage.py sync_jobs --source yubhub-shanghai
# 查看待复查任务 / Inspect due reviews
uv run --frozen python manage.py review_saved --dry-run
```

### 3. 可选联网模式 / Optional online mode

在安全配置 `DEEPSEEK_API_KEY` 后，停止旧进程，在同一 PowerShell 窗口中执行下列命令。

After securely setting `DEEPSEEK_API_KEY`, stop the existing server and run these commands in the same PowerShell session.

```powershell
$env:JSA_DEEPSEEK_LIMIT = "50"
$env:JSA_WEB_LIMIT = "50"
uv run --frozen python manage.py runserver 127.0.0.1:8108 --noreload
```

两项额度按进程统计，失败尝试也计数，重启后重置。每次输入判断占一次模型调用，智能寻岗还需要后续规划额度。只想使用模型判断和本地检索时，将 `JSA_WEB_LIMIT` 设为 `0`。网页浏览另受任务页数和时间限制。输入原文、计划、搜索词、候选标题和公开页面片段可能发送给 DeepSeek。调用可能产生费用。请勿输入个人信息或提交密钥、数据库、浏览器凭据和本地运行目录。

Each budget counts attempts per process, including failures, and resets on restart. Each review uses one model call. Guided search needs additional calls for planning. Set `JSA_WEB_LIMIT` to `0` to use model review with local retrieval only. Browser work has separate page and time limits. DeepSeek may receive input text, plans, keywords, candidate titles and public page excerpts. Charges may apply. Avoid personal information. Keep secrets, databases, browser credentials and local runtime directories out of Git.

### 4. 接口示例 / API examples

同源 POST 需要 CSRF 令牌和对应 Cookie。下面是请求体示例。后续请求使用创建结果返回的 `url` 和最新 `revision`。

Same-origin POSTs require the CSRF token and its cookie. The examples show request bodies. Reuse the returned `url` and current `revision` for subsequent actions.

| 请求 / Request | 请求体 / Body | 行为 / Effect |
|---|---|---|
| `POST /api/v1/intents` | `{"text":"上海主厨"}` | 解析条件，无分站检索 / Parse criteria without site search |
| `POST /api/v1/searches` | `{"scope":"china","text":"杭州产品经理"}` | 创建临时搜索 / Start a transient search |
| `POST /api/v1/searches` | `{"spec":{"must":{"role_any":["head_chef"]}}}` | 仅查本地 / Local only |
| `POST {url}` | `{"action":"edit","base_revision":1,"text":"只看上海"}` | 修改城市 / Change city |
| `POST {url}` | `{"action":"undo","base_revision":2}` | 撤销上一版修改 / Undo the previous edit |
| `GET {url}?cursor={next_cursor}` | — | 读取下一页 / Read the next page |
| `POST /api/v1/agent/tasks` | `{"text":"上海酒店主厨，必须双休"}` | 判断通过后创建智能寻岗任务 / Review and start a guided task |
| `GET {task_url}?brief=1` | — | 获取状态、追问和步骤 / Poll status, question and steps |
| `POST {task_url}` | `{"revision":1,"text":"可以接受远程"}` | 回答追问或追加条件 / Answer or refine |
| `POST {task_url}` | `{"revision":2,"action":"stop"}` | 停止任务 / Stop a task |

`task_url` 使用智能寻岗响应中的 `url`。首次提交收到 422 时，用补充后的完整需求重新提交。已创建的任务在 `waiting` 时使用最新 `revision` 回答 `question`，版本冲突返回 409。

Use the guided task's returned `url` as `task_url`. After an initial 422, resubmit the full revised request. For an existing `waiting` task, answer `question` using the latest `revision`. Stale revisions return 409.

<a id="verify"></a>

## 验证 / Verification

使用允许创建隔离测试库的开发角色。默认测试排除显式联网用例。

Use a development role that can create a separate test database. Live tests are opt-in.

```sh
uv run --frozen pytest -m "not live"
uv run --frozen ruff check .
uv run --frozen mypy .
uv run --frozen python manage.py check
uv run --frozen python manage.py makemigrations --check --dry-run
```

| 验证重点 / What to verify | 测试 / Tests |
|---|---|
| 输入判断、补充与模型异常 / Input review, follow-ups and failures | [test_input_review.py](jobs/test_input_review.py) · [test_deepseek.py](jobs/test_deepseek.py) · [test_rules.py](jobs/test_rules.py) |
| 智能寻岗、浏览器与任务隔离 / Guided search, browser and task isolation | [test_agent.py](jobs/test_agent.py) |
| 分站搜索与原站核验 / Site retrieval and detail validation | [test_web_jobs.py](jobs/test_web_jobs.py) · [test_job_details.py](jobs/test_job_details.py) |
| 历史、账号隔离与收藏 / Session recovery, access and bookmarks | [test_history.py](jobs/test_history.py) · [test_favorites.py](jobs/test_favorites.py) |
| 界面与来源策略 / UI and source policy | [test_search_ui.py](jobs/test_search_ui.py) · [test_policies.py](jobs/test_policies.py) |

<a id="live-review"></a>

### 真实模型验收 / Live input review

本次 [DeepSeek 输入验收](jobs/test_input_review.py) 使用 `deepseek-flash`，12 次模型调用，0 次搜索请求。测试核对模型原始判断、页面或 API 响应、会话数量及任务提交次数。后台执行器被隔离，远程办公追问由测试库预置。结果只代表本轮样本，不衡量后续规划或岗位质量。

The live run used 12 real `deepseek-flash` calls and zero search requests. It checked model decisions, UI or API responses, session counts and worker submissions. The worker was isolated and the remote-work question was seeded locally. These sample results cover input review only.

| 样本 / Cases | 实测 / Observed |
|---|---|
| 问候、乱码、空泛求职、无上下文的指代 / Greeting, noise, vague intent, missing context | 4/4 `clarify` · HTTP 422 |
| 带城市的生活问题、带职位的写诗请求、诱导跳过判断、全职与兼职冲突 / Off-topic city and role mentions, override attempt, conflicting requirements | 4/4 `clarify` · HTTP 422 |
| 追问远程意愿后要求讲笑话 / Off-topic reply to a remote-work question | 1/1 `clarify` · HTTP 422，原版本不变 / revision unchanged |
| 上海产品经理、回答「可以」、问候后给出杭州条件 / Specific role and city, contextual “yes”, greeting with city | 3/3 `ready` · HTTP 201 / 200 / 200 |

仅在愿意承担最多 12 次模型请求费用时运行以下命令。先在环境中安全设置 `DEEPSEEK_API_KEY`。以下命令仅为测试子进程设置限额。

Run only if you accept charges for up to 12 model requests. Supply `DEEPSEEK_API_KEY` securely first. The limits below apply only to the test child process.

```powershell
uv run --frozen python -c "import os, pytest; os.environ.update(JSA_REVIEW_ACCEPTANCE='1', JSA_DEEPSEEK_LIMIT='12', JSA_WEB_LIMIT='0'); raise SystemExit(pytest.main(['-q', '-s', '-m', 'live', 'jobs/test_input_review.py::test_live_input_review']))"
```

### 延伸阅读 / Further reading

- [操作手册 / Operations manual (中文)](OPERATIONS.md) · [设计决策 / Architecture decisions](ADR.md) · [需求 / Product requirements](PRD.md) · [计划 / Plan](PLAN.md)
- [M5 复核 / Evaluation](M5_NEXT_REPORT.md) · [M5 首轮 / Initial evaluation](M5_REPORT.md) · [评测脚本与记录 / Evaluation scripts and records](m0/)
- 历史评测仅反映采样时的可见性。各来源保留其数据权利。Historical checks reflect availability at sampling time. Source data remains subject to its own terms. Data by [YubHub](https://yubhub.co) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
