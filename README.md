# 寻岗 · Job Scout

[中文](#zh) · [English](#en) · [运行截图 / Screenshots](#screenshots) · [本机运行 / Quick start](#run) · [验证 / Verification](#verify) · [操作手册](OPERATIONS.md)

**在本地岗位库中筛选职位，按需查询公开招聘页，随时回到上一次的搜索结果。**

Search a local job catalog, optionally check public listings, and reopen the results you saw earlier.

本项目是单机开发预览，界面以简体中文为主。支持北京、上海、杭州、深圳、广州和独立的远程岗位预览。

Single-process development preview with a Chinese interface, five mainland cities and a separate remote-job view.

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
    V --> P["Input → SearchSpec"]
    P -.-> A["可选别名提取 / Alias model"]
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
| 联网检索 | [web_jobs.py](jobs/web_jobs.py) 负责分站查询、调度和去重。[job_details.py](jobs/job_details.py) 限定可访问的 HTTPS 单岗链接并核验详情。[deepseek.py](jobs/deepseek.py) 只承担别名提取与标题分类。 |
| 个人工作区 | [history.py](jobs/history.py) 保存搜索状态，[favorites.py](jobs/favorites.py) 处理收藏与登录合并，[review.py](jobs/review.py) 对已保存条件运行本地复查。 |

### 搜索编排器

编排逻辑由 [search.py](jobs/search.py) 的显式函数和 [web_jobs.py](jobs/web_jobs.py) 的并发任务组成。Django 根据请求操作选择调用路径。模型无权决定访问哪个网址、写入数据库或放宽筛选条件。

1. **解析。** `views.home` 或 `views.start` 接收请求。新文本可先做别名提取，再由本地规则生成并校验 `SearchSpec`。组合筛选直接提交结构化条件。遇到无法判断的金额或相互矛盾的条件，返回 422 并要求澄清。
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

系统把**长期搜索状态**和**本次模型可见内容**分开。每次模型调用只有一条系统指令和一条数据消息。历史会话的长度不会增加下一次请求的消息条数。代码按字符、候选条数和响应大小限制上下文，没有按模型分词器计算完整输入长度。

| 环节 | 可见内容与上限 | 校验和回退 |
|---|---|---|
| 新查询别名 | 一次最多 500 字符的查询，加固定词表和指令。标准词或疑似个人信息可跳过调用 | 最多 8 个别名。源片段必须唯一、连续、互不重叠，目标须在词表内。保护数字、否定和连接词。无效响应回到原文解析 |
| 分站搜索 | 城市、职位或技能词，加站点和日期限定。每站最多 40 条，最多 8 站 | 独立的 Search 接口，`need_content=false`。保留各站超时、额度不足及过滤原因 |
| 职位语义分类 | 目标职位词及本批编号标题，每批最多 48 条，每条取前 80 字符 | 仅接受本批内不重复的合法编号。无效、超时或额度用尽时，该批仍可依赖关键词 |
| 原站详情 | 核验器读取页面前 256,000 字节，网络操作超时 3 秒 | 正文在本地处理，不送入分类提示。核验标志只表示标题和适用城市有证据，薪资及在招状态须到原站确认 |

[模型客户端](jobs/deepseek.py) 选择 `deepseek-flash`，关闭思考，温度为 0，要求 JSON。**256 tokens 是单次输出上限**。客户端还限制响应体为 32 KiB，网络操作超时 8 秒，失败不自动重试。按最坏情况计算，8 × 40 = 320 个候选需要最多 7 批分类，加上至多 1 次别名调用。分站查询另计最多 8 次。实际调用数取决于筛选和剩余额度。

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

### Search orchestrator

The orchestrator consists of explicit control flow in [search.py](jobs/search.py) and concurrent work in [web_jobs.py](jobs/web_jobs.py). Django selects the path from the requested action. Application code controls network destinations, database writes and changes to hard constraints.

1. **Parse.** `views.home` and `views.start` accept searches. New text may go through alias extraction before local rules construct and validate a `SearchSpec`. The filter form supplies structured fields directly. Ambiguous amounts and contradictory constraints can trigger a 422 clarification.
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

The application separates **durable search state** from **what the model sees in one request**. Each model call has one system instruction and one data message. More sessions do not add messages to the prompt. Input limits use characters and item counts. The client does not tokenize the entire prompt or assume a particular provider context capacity.

| Stage | Data and budget | Validation and fallback |
|---|---|---|
| Alias extraction | Up to 500 characters of new query text plus fixed instructions and vocabulary. Known terms or suspected personal data can skip the call | At most eight aliases. Each source span must occur once, be contiguous and avoid overlapping other spans. Targets must be allowed. Numbers, negation and operators are protected. Invalid suggestions fall back to parsing the original text |
| Site search | City, role or skill terms with site and date restrictions. Up to eight sites and 40 hits per site | Separate Search endpoint with `need_content=false`. Timeouts, quota gaps and filtering reasons are tracked per site |
| Title classification | Target role terms and numbered titles from this batch only. Up to 48 titles, each clipped to 80 characters | Accept only unique in-range indices. If the response is invalid, times out or exceeds the request budget, keyword matches remain eligible |
| Listing verification | Read the first 256,000 bytes of an allowed listing with a three-second network-operation timeout | Page bodies stay out of classifier prompts. Verification concerns title and applicable city. Check compensation and current availability at the source |

The [model client](jobs/deepseek.py) requests `deepseek-flash` with thinking disabled, temperature zero and JSON output. **256 tokens is the output cap per call.** The client also caps response bodies at 32 KiB, uses an eight-second network-operation timeout and does not retry failed calls. In the upper-bound case, 8 × 40 = 320 candidates need at most seven classification batches plus at most one alias call. The eight possible site-search calls use a separate budget. Filtering and remaining quotas reduce actual demand.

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

先创建数据库和角色，再通过当前终端或密钥管理器设置变量。项目直接读取进程环境。

Create the database and role first. Supply variables through the process environment or a secret manager.

| 变量 / Variable | 默认值 / Default | 用途 / Purpose |
|---|---|---|
| `JSA_DB_HOST`, `JSA_DB_PORT` | `127.0.0.1`, `55439` | PostgreSQL 地址。常规安装可改为 5432 / Database endpoint. Set 5432 for a typical installation |
| `JSA_DB_USER`, `JSA_DB_NAME` | `jsa`, `jsa_m1` | 开发角色和数据库 / Development role and database |
| `JSA_DB_PASSWORD` | `.local/pg.pass` if present | 本地密码文件仅为回退 / Local password file is a fallback |
| `JSA_SECRET_KEY` | 每次启动随机 / Random per process | 固定密钥可维持签名一致性，须保密 / Use a private stable key for consistent signing across restarts |
| `DEEPSEEK_API_KEY` | 未设置 / Unset | 两项可选云端功能共用 / Shared by the two optional cloud features |
| `JSA_DEEPSEEK_LIMIT` | `0` | 别名与标题分类共用的请求次数 / Combined alias and classification request budget |
| `JSA_WEB_LIMIT` | `0` | 按站点请求计数 / Search budget counted per site request |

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

两项额度均按进程统计，失败尝试也计数，重启后重置。50 次分站请求可覆盖 6 轮完整的 8 站查询，余下 2 次。新文本可能发给 DeepSeek，分站搜索发送关键词，语义分类发送目标词和候选标题。调用可能产生费用。不要输入个人信息，也不要提交密钥、数据库、浏览器凭据或本地运行目录。

Each budget counts attempts per process, including failures, and resets on restart. Fifty site requests cover six full eight-site rounds plus two requests. New query text may reach DeepSeek. Site search sends keywords and classification sends role terms and candidate titles. Charges may apply. Avoid personal information. Keep secrets, databases, browser credentials and local runtime directories out of Git.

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
| 输入边界与模型回退 / Input bounds and model fallback | [test_deepseek.py](jobs/test_deepseek.py) · [test_rules.py](jobs/test_rules.py) |
| 分站搜索与原站核验 / Site retrieval and detail validation | [test_web_jobs.py](jobs/test_web_jobs.py) · [test_job_details.py](jobs/test_job_details.py) |
| 历史、账号隔离与收藏 / Session recovery, access and bookmarks | [test_history.py](jobs/test_history.py) · [test_favorites.py](jobs/test_favorites.py) |
| 界面与来源策略 / UI and source policy | [test_search_ui.py](jobs/test_search_ui.py) · [test_policies.py](jobs/test_policies.py) |

### 延伸阅读 / Further reading

- [操作手册 / Operations manual (中文)](OPERATIONS.md) · [设计决策 / Architecture decisions](ADR.md) · [需求 / Product requirements](PRD.md) · [计划 / Plan](PLAN.md)
- [M5 复核 / Evaluation](M5_NEXT_REPORT.md) · [M5 首轮 / Initial evaluation](M5_REPORT.md) · [评测脚本与记录 / Evaluation scripts and records](m0/)
- 历史评测仅反映采样时的可见性。各来源保留其数据权利。Historical checks reflect availability at sampling time. Source data remains subject to its own terms. Data by [YubHub](https://yubhub.co) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
