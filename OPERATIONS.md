# 寻岗 · Job Scout

当前为 M5 单机开发预览。最新数据见 [M5 第二轮验证报告](M5_NEXT_REPORT.md)。[M5 首轮报告](M5_REPORT.md)记录来源准入、字段核验、更新和公开盲测。[M4 报告](M4_REPORT.md)包含保存与复查、数据质量、更新能力及上线限制。[M3 实施和准入验证](M3_REPORT.md)记录固定查询对照、五城数据和雇主申请页抽查。上一阶段见 [M2 报告](M2_REPORT.md)。设计依据为 [PLAN](PLAN.md)、[PRD](PRD.md) 和 [ADR](ADR.md)。历史基线见 [M0 原报告](M0_REPORT.md) 与 [M1 时的准入补查](M0_FOLLOWUP.md)。

## 先试这三条路径

1. 打开[首页](http://127.0.0.1:8107/)，搜索“上海主厨”。启用下方 DeepSeek 联网搜索后，可在本地岗位上方查看单个职位的原站链接。原站可能随时撤岗，请打开链接确认。选择组合筛选仅查本地。
2. 打开[远程预览](http://127.0.0.1:8107/live/)。已启用且缓存有效时，页面展示来自 [Himalayas](https://himalayas.app/) 的中国大陆 UTC+8 定向样本。选择“组合筛选”可按英文职位标题检索。点申请按钮会离开本机，进入来源提供的地址。实际资格和是否继续接受申请均由雇主决定。
3. 打开[大陆岗位](http://127.0.0.1:8107/china/)，点“上海”，或在组合筛选中输入 `Engineer`。支持北京、上海、杭州、深圳、广州。选城市只核对城市，办公方式未知会在详情中标注。需要现场或混合办公时，可通过结构化接口传入 `remote:false`。另有[来源目录](http://127.0.0.1:8107/mainland/)供跳转原站，未加入岗位库。

首页和大陆岗位使用同一个真实岗位库。远程预览独立。演示来源已退出运行环境，虚构样本仅供隔离测试。网页侧栏可切换历史会话。重启后会恢复搜索条件，并按当前权限重建本地结果。

## M5 第二轮复核和重放

[本轮报告](M5_NEXT_REPORT.md)包含连续两期同步、隔离后统计、实时链路与公开盲测。已归档的证据可在项目根目录离线核对。以下命令只读本轮封存文件，不连数据库或外网。

```powershell
python -m uv run --frozen python -m m0.next.verify
```

新增 [OpenJobData · Scholarweave](https://huggingface.co/datasets/scholarweave/Jobs-Dataset-v2) 的五城预览。仅接受已复核版本，保留来源和 [Apache 2.0](https://www.apache.org/licenses/LICENSE-2.0) 署名。采集命令首次需下载约 10.7 GB 的两个完整在招版本，逐片在内存处理，断点和结构化投影写入本机 `.local/m5-ojd-full/`。该目录不进入发布包或数据库备份，复核完毕应清除。命令不随服务启动。

```powershell
python -m uv run --frozen --with pyarrow==23.0.1 python -m m0.next.collect
python -m uv run --frozen python manage.py import_openjobdata
python -m uv run --frozen python -m m0.next.audit
```

在独立数据库、复核仍有效且输出文件不存在的副本中重测。初次导入在两个事务中顺序提交，重跑仅重查隔离名单并返回 `already current`。审计独占新建 `m0/next/post_review.json`。投影、完整成员集合、来源许可或时效检查失败会中止。首批复核最晚到 2026-12-25 16:25 UTC，单岗可能更早失效。新日期要先核验许可、清单、时间、源站、字段、投影和成员摘要，再按时间顺序追加版本。历史归档仅供审计，不可用于恢复过期展示。

公开盲测在保留 `freeze.json`、两个排除表、原 M5 样本摘要及本轮入口核验记录的副本里执行。需要预先生成第二版投影。仅在副本中留空 `m0/next/scores.json` 和 `m0/next/pairs.json` 的输出路径。两个命令读取指定公开版本并验证摘要，无需重新封存。再次运行只能验证可复现性。

```powershell
python -m uv run --frozen --with pyarrow==23.0.1 python -m m0.next.benchmark
python -m uv run --frozen --with pyarrow==23.0.1 python -m m0.next.pairs
```

海外两页可用 `python manage.py sync_jobs --source himalayas --pages 2` 复测。超龄列表只供定位详情，每页至多复核三个标识。新鲜详情至多保留 15 分钟，另扣除响应年龄。列表、详情都不可用时，该页报错且不会延长旧数据期限。

本机另保留了实施前的最小离线校验副本。首轮校验器对当前工作树会报规则变动，这是封存保护。以下命令只校验历史汇总，不运行旧服务。

```powershell
Push-Location .local/m5-first-audit
try { ..\..\.venv\Scripts\python -m m0.blind.verify } finally { Pop-Location }
```

## M5 第一轮大陆预览与公开留出测试

打开[本机大陆预览](http://127.0.0.1:8107/china/)。本轮新增 [JobSweep](https://jobsweep.works/terms) 的限时 API 样本、[CleanFeeds](https://huggingface.co/datasets/cleanfeeds/tech-jobs-daily) 和 [StoreSignal fresh jobs sample](https://huggingface.co/datasets/storesignalhq/fresh-jobs-sample) 的 CC BY 4.0 固定版本。另对 Stapply 增加 Google、Eightfold 域名白名单。新渠道不默认启动。先核实来源条款与快照，再在下方本机环境里按需运行。

```powershell
python manage.py sync_jobs --source jobsweep-cn
python manage.py sync_jobs --source cleanfeeds-cn
python manage.py sync_jobs --source storesignal-cn
python -m uv run --frozen --with pyarrow==23.0.1 python manage.py import_stapply --source google --source eightfold
```

前三个来源逐条绑定入口和内容指纹，同源两次尝试至少间隔 12 小时。到 2026-12-25 16:25 UTC（北京时间 12 月 26 日 00:25）本轮名单失效。届时需要重新比对原站标题、城市、申请入口、薪资和文件摘要，更新 [approvals.py](jobs/approvals.py) 及相应版本。续期来源策略不会延长旧记录或自动放行新版本。本轮影石年报关联及新增专项年限也受核对期限限制。自动化仅访问许可 API 和数据文件，不采集 JobSweep 网站 HTML。

需要复现实验时，在单独副本中运行以下命令，保证对应输出文件不存在。历史记录采用独占新建，保留原项目的报告、封存文件及基线。联网实验需要对应版本仍可下载，跨源对照还需相同的本机排除集合，版本或样本变化会中止。公开留出集只读，不重新生成冻结清单。

```powershell
python -m m0.versions_m5
python -m m0.quality_m5
python -m m0.blind.verify --replay
python -m uv run --frozen --with pyarrow==23.0.1 python -m m0.blind.pairs
```

四条命令分别新建 `m0/versions_m5.json`、`m0/quality_verified_m5.json`、`m0/blind/scores.json` 和 `m0/blind/confirm.json`。仅在首轮封存时的代码副本中运行 `python -m m0.blind.verify` 可离线校验两份查询表、规则、汇总分数和重复对拆分。重复对复测依赖 `m0/blind/pairs.json`。现有结果与未满足的上线条件见 [M5 报告](M5_REPORT.md)。

## M4 我的求职

升级前妥善保管已有数据。先执行 `python -m uv run --frozen python manage.py migrate`。首次使用请从本机终端运行 `python -m uv run --frozen python manage.py createsuperuser` 自行设置本机凭据。也可由管理员在后台创建无管理权限的普通账户。没有默认账号。只在回环地址运行。

1. 进入[我的求职](http://127.0.0.1:8107/library/)，登录后返回搜索页。登录前的网页搜索会自动合并到账号。查“杭州”，选择“保存这组条件”。第一次成功复查只建基线。
2. 从工作区打开搜索，调整条件后选择“替换已有搜索并重建基线”。原版本的提示与进度会清空。按新增、重新开放或新符合筛选通知，可逐条标为已读。手动复查只读取当前本地有效数据。
3. 在详情中收藏或反馈岗位，在工作区取消、撤回或删除。反馈进入审核后台，单条反馈不会直接下架岗位。只有已放行的 Stapply 记录可跟踪，均受来源有效期约束。仅可浏览的来源可保存条件，通过“打开搜索”手动重查。
4. 定时复查和采集分别运行。默认保存的搜索按 24 小时到期，可用下列命令处理。没有安装常驻服务。数据需按来源政策单独同步，策略无变更且仍有效时可在人工复核后执行 `renew`，再按间隔同步。逾期必须重新准入。

```powershell
python -m uv run --frozen python manage.py review_saved --dry-run
python -m uv run --frozen python manage.py review_saved
# 可选前台进程，每 5 分钟处理已到期搜索，Ctrl+C 停止
python -m uv run --frozen python manage.py review_saved --watch
python -m uv run --frozen python manage.py source_health --fail-on-alert
```

JSON 请求使用登录会话和 CSRF 令牌。以下操作的根路径为 `/api/v1/`。按所有者读取列表或单项，匿名请求返回 401，跨账户对象返回 404，未获跟踪许可返回 403，修订冲突返回 409。

| 资源 | 操作 |
|---|---|
| `saved-searches` | POST `{"search":"会话搜索 UUID","revision":1}`，条件取自本人确认的搜索。GET 列表 |
| `saved-searches/{id}` | GET 详情。POST 带当前保存版本 `revision` 和 `action`，可用 `open`、`review`、`read` 或 `edit`。已读另带 `event`，修改另带新搜索 `search` 和 `search_revision`。DELETE 删除 |
| `favorites`、`feedback` | POST 带 `search` 与卡片的 `job` 标识。反馈另带 `kind`，支持 `expired`、`field`、`duplicate`、`irrelevant`。GET 列表，DELETE `{资源}/{id}` 撤销 |

**恢复注意事项**　删除日志在 `.local/deletions.sqlite3`，与 Postgres 分开保管。日志只存资源类型、内部标识或来源键及版本。只备份有明确许可的内容，排除会话、进程缓存及临时结果。本次只演练合成库。恢复时停服务和复查进程，在隔离库装载备份，核对最新独立日志的完整性和时间范围，指向该隔离库后运行 `python -m uv run --frozen python manage.py replay_deletions --offline-restore`。该命令会清除恢复库的会话、删除已撤销资源并清理到期数据。日志缺失、回退或权限未重新核清时禁止开放。不要在运行中的库执行。演练和性能命令见 [M4 报告](M4_REPORT.md)。

## M3 快速体验

- 大陆页可搜“上海后端开发”“北京或上海的产品经理”，再输入“只看上海”。条件旁的减号只做试算，点“确认移除”才改变本轮条件。撤销会生成新的修订号。
- 支持中英文词典、规则和结构化表单。遇到金额单位、否定和硬条件不明时先核对提示。本地规则的识别范围和缺口见 [M3 报告](M3_REPORT.md)。可按下文启用 DeepSeek 辅助解析。
- 每页最多 10 个岗位。已失效的项会移除，刷新前保留原页位置。“在线补查”用于本地缓存，只检查固定的一页远程岗位或一个已注册的城市列表，返回部分状态。当前页面不会自动插入新岗位，点击“刷新结果”开启新快照。文件来源另行导入。
- 页面只供本机开发，审查后台没有默认账户。M2 升级到 M3 先运行 `python -m uv run --frozen python manage.py migrate`。迁移需要 PostgreSQL 提供 `pg_trgm`，数据库用户需要有安装该扩展的权限，或由数据库维护者预先安装。

### 大陆文件预览与复查

[Stapply 的公开数据集条款](https://www.stapply.ai/terms)说明其持有的数据权利采用 CC0。在内存中读取必要字段和描述，保留规范化事实与证据路径，不存广告原文、标志或联系人。除 M5 两个新增文件外，常规预览可使用下列六个文件。北森及 SmartRecruiters 仅放行本轮单独核验的固定文件和链接，到期或版本变化须重新核查。同一分发渠道下的文件分开暂停、过期和撤权。PyArrow 是这两条命令的可选读取器，使用 uv 临时加载。Web 与常规测试无此依赖。

```powershell
python -m uv run --frozen --with pyarrow==23.0.1 python manage.py import_stapply --source pingan --source feishu_hire --source bytedance --source lever --source apple --source ashby
# 独立诊断文件，写入新文件名。下载量为数百 MB，--compare-local 用于对比当前库的标识集合
python -m uv run --frozen --with pyarrow==23.0.1 python -m m0.stapply_probe --out m0/review-stapply-next.json
# 单独核对当前数据库中仍有效的预览，离线运行
python -m uv run --frozen python -m m0.evaluate_m3 --out m0/review-preview-next.json
```

文件导入每系统每城最多 300 条，成功后 12 小时内跳过。来源策略 24 小时复核一次，同时受上游采集后 72 小时、岗位截止时间限制。控制命令使用 `stapply-` 加系统名，名称中的下划线换为连字符，例如 `stapply-feishu-hire`。超过期限须先重新核对许可与入口，再按下文的 `store` 流程续核。到期记录不展示，读取、同步或 `sync_jobs --prune` 时清理。没有配置后台定时刷新。

## 本机运行

使用 Python 3.12、uv、PostgreSQL 17、Django 5.2 LTS、psycopg 3 和 Pydantic 2。版本见 [uv.lock](uv.lock)。下面命令从项目根目录运行，系统仅提供 Python 模块时用 `python -m uv`。在安装了 uv 命令的环境也可直接使用 `uv`。

### 已初始化的 Windows 工作区

已启动的实例不需要再次启动。若系统重启，先在 PowerShell 中恢复本项目的环境变量和独立数据库。此处的路径指本次工作区，不会配置系统服务。

```powershell
$env:UV_CACHE_DIR = "$PWD\.local\uv-cache"
$env:UV_PYTHON_INSTALL_DIR = "$PWD\.local\python"
$env:PATH = "$env:USERPROFILE\miniconda3\envs\pg17\Library\bin;$env:PATH"
pg_ctl -D .local\pgdata status
if ($LASTEXITCODE -eq 3) {
  pg_ctl -D .local\pgdata -l "$PWD\.local\postgres.log" -o "-h 127.0.0.1 -p 55439 -c max_connections=24 -c shared_buffers=32MB" -w start
}
```

本机数据目录、随机数据库密码及解释器位于 `.local/`，仅供隔离开发使用，切勿发布或复制给他人。需要停止本次隐藏预览时，在本机按端口核对进程命令行和项目路径，确认是此项目的 runserver 后再结束该进程。自行前台启动时用 Ctrl+C。停止该独立数据库用 `pg_ctl -D .local\pgdata -m fast -w stop`。

### 新工作区

准备可访问的独立 PostgreSQL 17 数据库。环境变量为 `JSA_DB_HOST`、`JSA_DB_PORT`、`JSA_DB_USER`、`JSA_DB_NAME`、`JSA_DB_PASSWORD`，默认分别为 127.0.0.1、55439、jsa、jsa_m1 和本机 `.local/pg.pass` 中的密码。新环境可使用已有的专用开发角色，测试时需要允许创建隔离的测试库。避免连接生产库。密钥从环境传入，未提供 `JSA_SECRET_KEY` 时进程使用随机密钥。

### 初始化和启动

```powershell
python -m uv sync --locked --python 3.12
python -m uv run --frozen python manage.py migrate
python -m uv run --frozen python manage.py runserver 127.0.0.1:8107 --noreload
```

新库需按来源授权单独同步。无参数的 sync_jobs 只显示使用说明。上述 runserver 仅供本机开发，不要暴露到公网。默认关闭外部模型，未启用第三方导出、任务计划、注册或自动投递。

### 在本机启用 DeepSeek 官方 API

已有环境变量 `DEEPSEEK_API_KEY` 时，可用以下命令替代上面的 runserver。先关闭同一端口上的旧进程。密钥只从环境读取，请勿写入项目文件。

```powershell
$env:JSA_DEEPSEEK_LIMIT = "50"
$env:JSA_WEB_LIMIT = "50"
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8107 --noreload
```

网页新搜索和 `/api/v1/intents`、`/api/v1/searches` 的新查询文本可能发送至 DeepSeek 官方云端并产生费用，请勿输入个人信息。模型 `deepseek-flash` 会识别候选职位的语义，也会提取城市、职位、技能和办公方式的别称。例如搜索“想在魔都做数据分析师”，可核对条件是否包含上海和数据分析师。服务端核对原文片段和标准词，再用本地规则生成条件。请检查识别结果，特别是含歧义的简称。组合筛选和结构化搜索仅查本地。

`JSA_DEEPSEEK_LIMIT` 是别称解析和候选标题语义识别共用的请求上限。每轮别称解析最多一次，查询输入不超过 500 个字符。候选识别每批最多 48 个编号标题，每轮最多 7 批，仅发送目标职位词和标题，不发原站详情正文。每次输出上限 256 个 token，网络操作超时 8 秒，不重试。模型只返回匹配编号。编号不合法、超时或达到上限时，该批仅用本地关键词匹配，不影响其他批次或详情核验。

`JSA_WEB_LIMIT` 单独限制 [DeepSeek Search](https://api-docs.deepseek.com/guides/search/) 分站请求次数。每轮最多消耗 8 次搜索额度，每站一次。50 次够完整检索 6 轮，第 7 轮最多请求两个平台，剩余站点标为额度不足。两项按次或用量计费，以上设置为每个进程分别最多 50 次尝试，重启重新计数。未设置或设为 0 时关闭对应功能，密钥缺失时均关闭。接口故障或额度用尽仍可使用本地岗位。环境变量变更后需重启。

首页和大陆页的自然语言新搜索、默认或 `china` 范围的 `POST /api/v1/searches` 文本查询会用解析出的城市、职位或技能关键词检索，修改硬条件和刷新该搜索时可能再次调用。不会将本地岗位、历史搜索和账户信息提交给搜索接口。请勿在搜索中输入个人信息。意图预览、结构化搜索、远程预览、收藏及定时复查不调用联网搜索。

每轮并行检索猎聘、智联招聘、前程无忧、BOSS 直聘、最佳东方、万豪、文华东方和洲际。每站独立检索近 30 天的最多 40 条网页，搜索阶段整体等待最多 7 秒。根据网址、日期、关闭提示和职级等初筛，去除重复链接后，全部候选交错排队核验详情，同时分批识别职位。详情核验最多 8 个并发，每个链接尝试一次，网络操作超时 3 秒。等待全部候选处理完再排序展示，候选多或原站响应慢时耗时会增加。实际网页读取仅限白名单 HTTPS 单岗链接，只取开头 256 KB，不带账号或密钥，不跟随跳转。

“已核对”指原站标题和所选城市有一致证据，工作城市优先于标题和搜索摘要。已关闭、职位变化或地点冲突的结果会排除。页面受限或信息不足时，仍有标题和地点证据的条目标为待核实。索引日期不能证明岗位发布日期或在招状态，薪资、经验、申请资格须到原站核对。已核对且公司、单一城市和规范化职位相同的记录合并展示，保留其他入口。缺少可靠雇主信息时不跨站合并。最多展示 10 个职位，优先展示已核对结果。

网页历史会话保存联网结果，翻页和查看不会重发请求。直接通过 API 创建的搜索仍只使用临时缓存。接口的 `web.items` 提供标题、来源、链接、地点及页面日期，`verified` 表示详情核验结果，`alternatives` 保留合并入口。`web.semantic` 表示是否有批次成功使用语义识别。`web.platforms` 逐站返回状态、原始条数、核验尝试数 `attempted`（含访问失败和后续被过滤的候选）、展示数、已核对数和过滤原因。每站返回条数等于展示数加各项过滤计数。`web.status` 为 `ready`、`empty`、`failed`、`limited` 或 `disabled`。不涉及联网的查询返回 `web: null`。原有 `total`、`matches` 和 `uncertain` 仅统计本地岗位，联网链接可单独收藏，不参与跟踪或本地岗位入库。

### 同步、暂停和撤权

在核对 [API 条款第 113 条](https://himalayas.app/terms)并确认只在本机预览后，显式运行以下同步。默认请求固定第一页，超龄时按前述上限核对单岗。该同步不发送用户输入。首轮最多缓存 1 小时，扣除响应 Age，并受岗位截止与来源复核期限约束。全部查询、详情和跳转都检查当前权限。到期数据不可见，下一次读取、同步或 `--prune` 会物理清理。长期部署需要另配定时清理。

```powershell
python -m uv run --frozen python manage.py sync_jobs --source himalayas
```

大陆的在线列表使用 [YubHub 声明可复用的结构化数据](https://yubhub.co/api/)，按城市、办公方式及申请链接筛选，规范字段并去重。Data by YubHub (https://yubhub.co) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。招聘原文属于雇主，不缓存正文。每城本机开发缓存上限 2 小时，成功同步后 1 小时内跳过该城。五城共享一个上游，无法代表全市场。

```powershell
# 选择五城批量，或仅指定单城
python -m uv run --frozen python manage.py sync_jobs --mainland
python -m uv run --frozen python manage.py sync_jobs --source yubhub-shanghai
# 远程最多两页，失败后同一范围可追加 --resume
python -m uv run --frozen python manage.py sync_jobs --source himalayas --pages 2
```

单个远程岗位可用 `python -m uv run --frozen python manage.py check_posting <本机岗位UUID>` 核对。参数取结果里的 `id`。只接受当前有效且允许采集的 Himalayas 记录，不接受任意外部 URL。核验成功不延长有效期。404 先隔离，410 关闭，限流不改变状态。

[审核后台](http://127.0.0.1:8107/admin/)使用 Django 管理员登录。未创建默认账号。如需本地管理，运行 `python -m uv run --frozen python manage.py createsuperuser` 交互设置凭据。岗位页可筛选来源和状态、查看字段证据、隔离和撤销合并。来源页可暂停、恢复或撤权。撤权会清除该源缓存，重新核准仍需显式使用命令。

策略命令为 `python -m uv run --frozen python manage.py source_policy <来源> <动作>`。可选来源包括 `himalayas` 和 `yubhub-` 加城市拼音（beijing、shanghai、hangzhou、shenzhen、guangzhou）。先同步一次注册来源。以下动作按需单独使用。

| 动作 | 行为 |
|---|---|
| `pause` 或 `resume` | 暂停或恢复采集，已有授权且有效的缓存仍可查。不能恢复过期或撤销的许可 |
| `revoked` | 阻止获取和展示，删除该源缓存，拒绝旧版本任务。再跑同步不会自动恢复 |
| `renew` | 仅在原授权未过期且人工确认用途未变时续核。保留版本和历史，不延长已有岗位的有效期 |
| `store` | 仅在重新核准用途后执行。增加策略版本，清空旧缓存，更新本机复核期限，之后重新同步 |

本机复核期限是本项目选用的限制，真实预览 24 小时。超过期限先复核再执行 `store`。清理过期缓存使用 `python -m uv run --frozen python manage.py sync_jobs --prune`。同步失败不推断关岗，任务表记录来源范围、版本、进度、快照、数量、时间和错误类别，不记录招聘原文。

## 接口和边界

- [查询模型](jobs/contracts.py)支持 SearchSpec v1 的 M3 子集，新增同地薪资、岗位及个人分项经验、公司人数、技能任选组与远程适用地条件。未知结构化字段、空条件、含糊金额和类型错误返回 422。未指定工资、人数等不会自动补值。技能未核实的结果单列。
- 自有前端可向 `POST /api/v1/intents` 或 `POST /api/v1/searches` 发送 `{"text":"杭州"}`，也可传 `{"scope":"live","spec":{"must":{"role_any":["Interpreter"]}}}`。同源 POST 需要有效的 CSRF 令牌。成功创建后按响应中的 url、detail、entry 分别复查结果、详情与申请入口。
- 独立 JSON 搜索的临时标识仍绑定浏览器会话与用户，有效期 15 分钟。数据库登录会话不存查询原文。
- 网页提交的搜索在 PostgreSQL 的 SearchSession 中保留标题、规范化条件、修订和最多十次撤销记录。启动新版前执行 `python manage.py migrate`。登录后按账号隔离，匿名历史依赖当前浏览器的 HttpOnly 随机凭据（有效期一年），服务端只存其摘要。清除 Cookie 后无法找回匿名历史。共用设备上请主动删除不再需要的会话。改名只影响标题，删除不会修改已保存搜索或收藏。
- 登录成功后，当前浏览器的访客会话与收藏一起归入账号。每个会话保留原地址、名称、创建时间、筛选条件、撤销记录和已保存的联网结果，同名会话分别保留。退出后访客和其他账号无法访问已合并的会话。
- 点击历史会话直接展示当时的联网结果，包括搜索时间、职位链接、核验标记、同岗入口和分站统计。网页缓存（30 分钟）失效或服务重启后仍可查看，不调用外部服务。本地岗位仍按当前许可和来源时效恢复。
- 访客可直接收藏联网职位，沿用历史会话的浏览器凭据并持久化到 PostgreSQL。清除 Cookie 或凭据过期后将无法找回未合并的收藏。登录成功后自动合并当前浏览器的联网收藏，原站链接重复时保留账号已有记录。已合并的收藏不再属于访客，退出登录后不会转入其他账号。本地岗位收藏仍需登录。
- 左侧「收藏的岗位」汇总联网和本地收藏，可按来源筛选、查看原站、取消收藏并在提示消失前撤销。联网收藏按浏览器或账号及原站链接去重，独立保存当时的标题、公司、地点和链接。删除历史会话不影响收藏，原站在招状态需自行确认。收藏与取消立即写入数据库，撤销凭据仅短时保存在当前服务缓存中。
- 联网搜索快照随会话删除，不保存原始响应或详情正文。手动刷新成功后替换该会话的结果，刷新失败或额度不足时保留上次结果。修改硬条件后不沿用旧条件的结果。升级前未保存的联网结果需重新搜索一次。
- [权限](jobs/sources.py)、[同步](jobs/ingestion.py)、[适配器](jobs/himalayas.py)、[查询](jobs/search.py)和[页面](jobs/views.py)分离。真实接口只保留展示必要信息，禁止任意 URL、自动跟随跳转、私网目标和超过 2 MB 的响应。
- 示例 `{"scope":"china","spec":{"must":{"work_options_any":[{"city_any":["CN-Shanghai"],"remote":false}],"role_any":["Engineer"]}}}`。未知条件进入 `uncertain`。完整字段样例见[规则测试](jobs/test_rules.py)。
- M3 使用 PostgreSQL 标题索引、规则判定和内存中的有序快照。岗位证据与授权在每次读取时重新检查。外部列表均属于切片，缺席不推断关闭。M4 的保存搜索只在站内提示，不发送外部消息。

### M3 搜索操作

创建请求仍发至 `POST /api/v1/searches`，例如 `{"scope":"china","text":"上海或杭州的 Python 后端，最好有 FastAPI"}`。结果包含 `url`、`revision`、`snapshot`、`next_cursor`、条件、分组数量、排序依据和来源状态。保持同一会话、CSRF 令牌和返回的版本号，按需向返回的 `url` 发 POST。下表各行均以第一版为例。

| 功能 | JSON 请求体 |
|---|---|
| 追问 | `{"action":"edit","base_revision":1,"text":"只看上海"}` |
| 指定硬条件 | `{"action":"edit","base_revision":1,"field":"employee_min","value":500}` |
| 改为人数偏好 | `{"action":"prefer","base_revision":1,"field":"employee_min"}` |
| 试算移除第一项技能 | `{"action":"preview","base_revision":1,"field":"skills_all.0"}` |
| 确认移除 | `{"action":"remove","base_revision":1,"field":"skills_all.0"}` |
| 时间排序 | `{"action":"edit","base_revision":1,"field":"sort","value":"published"}` |
| 撤销 | `{"action":"undo","base_revision":1}` |
| 固定渠道补查 | `{"action":"supplement","base_revision":1}` |
| 刷新快照 | `{"action":"refresh","base_revision":1}` |

翻页对返回的 `url` 发 GET 并附上 `?cursor=...`。快照刷新后从第一页重查。跨会话或过期返回 404，冲突版本和失效游标返回 409，无法解释或校验的条件返回 422。预解析可向 `POST /api/v1/intents` 提交 `text`，追问预览同时传入 `search`（本轮 ID）及 `base_revision`。确认后仍使用搜索操作提交。

## 验收与重测

```powershell
python -m uv run --frozen pytest -m "not live"
python -m uv run --frozen ruff check .
python -m uv run --frozen mypy .
python -m uv run --frozen python manage.py check
python -m uv run --frozen python manage.py makemigrations --check --dry-run
```

显式联网复核才运行以下命令。live 测试访问一次固定列表，超龄时可额外核对至多三个详情，补查脚本最多取两页和十个详情。控制间隔，遵守来源限额，使用新的文件名。脚本输出汇总，不会覆盖 [归档](m0/admission.json)。

```powershell
python -m uv run --frozen pytest -m live
python -m uv run --frozen python -m m0.admission --out m0/review-next.json
```

**M1 历史记录（2026-12-24）**　PostgreSQL 17.11 已应用 jobs.0001_initial。33 项离线测试、1 项真实接口契约测试通过。覆盖 T01、T14 基础路径以及重复同步、失效、撤权回滚、跨用户、CSRF、地址校验和页面主流程。另用 Chromium 检查 1320×920 与 390×844 页面、组合筛选、模拟原文和真实申请跳转。未向外部提交表单。

六条演示数据、单进程、Django 测试客户端串行交替运行三条 T01，预热 6 次后计时 90 次，P50 为 5.9 ms，P95 为 6.8 ms。仅用作开发回归参考。没有进行 5 万条、10 并发、500 请求的正式发布基准。M2 复测与新增准入脚本见 [M2 报告](M2_REPORT.md)。
