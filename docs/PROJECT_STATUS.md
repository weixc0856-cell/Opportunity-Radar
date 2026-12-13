# 项目状态（2026-11-03）

**结论：R0–R6 已接通同一条每日生产管线；生产库已迁移到 schema v9；每日任务 06:00
运行日报并自动生成到期的周报/月报。** 本文件只写当前事实；历史批次过程见 Git 与
`docs/archive/`。

## 1. 生产事实

| 项 | 值 |
|---|---|
| 生产库 | `data/opportunity_radar.sqlite3` |
| schema | **v9**（31 张表，含 Opportunity 四表） |
| SHA-256（run 19 结束后） | `c6f19cf2…cad16` |
| 迁移备份 | `data/archive/final-migration-2026-11-03/pre-v9-backup.sqlite3`（v5，SHA-256 `30a55fef…e3f`） |
| 迁移演练 | `data/archive/final-migration-2026-11-03/migration-rehearsal.sqlite3`（v9，行数/外键/完整性通过） |

当前主要记录：

| 表 | 行数 | 说明 |
|---|---:|---|
| `articles` | 153 | 已绑定 `source_id` 153/153 |
| `analyses` | 135 | v5 结构化分析（V7 提示词） |
| `events` / `event_articles` | 135 / 135 | 一文章一事件；无多文章事件 |
| `evidences` | 338 | 全部有来源、引文与定位 |
| `claims` | 323 | `skeleton` 321（全部 `unverifiable`）+ `n5` 2（`verified`） |
| `claim_evidence` | 346 | 每条 Claim 至少一条证据 |
| `entities` / `entity_mentions` | 27 / 87 | 组织、政府、地点；定位 87/87 |
| `event_links` | 5 | 全部 `candidate`，不合并 |
| `opportunities` | 66 | 全部 `signal_detected`，来自 evidence-backed B 种子 |
| `opportunity_links` | 684 | article/event/evidence/claim/entity 追溯 |
| `runs` | 19 | 含 V7 全管线 dry-run（run 19） |
| `deliveries` | 29 | 27 sent + 2 skipped |

独立库：

| 库 | 内容 |
|---|---|
| `data/ingest/opportunity_radar_ingest.sqlite3` | SEC 2,719 facts / EIA 34 observations / 2,753 evidences+claims |
| `data/pilot/source_pilot.sqlite3` | BLS 971 observations / Federal Register 17 documents；GDELT 0 |
| `data/claim-pipeline/node_runs.sqlite3` | N0–N5 追加式留存 |
| `data/economic/economic.sqlite3` | 11 datasets / 1,005 observations / 1,804 derived metrics |
| `data/quality/quality.sqlite3` | R6 指标快照 |

## 2. 统一生产管线

`cli` 在分析完成后自动调用 `pipeline.py`，顺序固定，每步写入 `stats.pipeline`：

| 步骤 | 模块 | 写入 | 状态 |
|---|---|---|---|
| R1 回填 | `unified_main.backfill_rss` | events/evidences/claims | 已接通；阻断失败触发 HOLD |
| N0–N5 数值主张 | `pipeline.run_claim_pipeline` | claims/evidences/claim_evidence | 已接通；默认每轮 8 篇，模型每篇 2 次调用 |
| 实体与提及 | `unified_main.seed_entities_and_mentions` | entities/entity_mentions | 已接通，单一 extract 路径 |
| 来源谱系 | `unified_main.apply_lineage` | evidences.source_family/independence | 已接通 |
| 事件候选 | `unified_main.build_event_candidates` | event_links(candidate) | 已接通，不合并 |
| 核验 | `verify.verify` | claim_verifications + claims.state | 已接通 |
| Opportunity 发现 | `opportunity_discovery.discover` | opportunities/links/revisions | 已接通，只建 `signal_detected` |
| 经济数据 | `economic.refresh` | economic.sqlite3 | 已接通，BLS/EIA → 观测/修订/派生 |
| 质量快照 | `quality.record` | quality.sqlite3 + reports/quality | 已接通 |

每日任务在 CLI 之前先运行 `deploy/windows/run-sources.ps1`：SEC、EIA、Federal Register、BLS
各自写入独立库（`data/ingest/`、`data/pilot/`），不写 RSS 业务表、不进入 LLM 与日报正文；
GDELT 记录为 `frozen`（HTTP 429），不自动重试。每个源的状态写入
`reports/sources/latest.json`，失败或未配置会打印在日报附录的“外部数据源同步”一行，并写入
`scheduler-run.log`。SEC 目前缺少 `OR_INGEST_SEC_USER_AGENT`，状态是 `not_configured`。

N0–N5 只处理本轮成功分析、且 N1 找到数字候选的文章；上限、跳过数与每篇状态写入
`stats.pipeline.claim_pipeline`。未通过的 Claim 不写生产表，原因保留在管线结果。

## 3. R0–R6 验收矩阵

| 需求 | 实现 | 证据 | 状态 |
|---|---|---|---|
| R0 重试/熔断/覆盖率/HOLD | `analyzer.py`、`publication.py`、`cli.py` | 单元测试 + `tools/e2e_verify.py` 基线 + 生产 run 15/16 | **PASS_VERIFIED（历史真实运行）** |
| R1 Event/Evidence/Claim | `unified.py`、`linking.py`、`unified_main.py` | 生产库 117 events / 253 evidences / 253 claims；审计 PARTIAL（0 ERROR） | **PASS_VERIFIED** |
| R2 主张核验 | `verify.py`、`claim_contract.py`、N0–N5 | 全量 1043 测试；真实 BEA 文章 N5 8 条 Claim 全部 `verified` | **PASS_VERIFIED** |
| R2 v7 提示词 | `prompts/analyst_v7.md` | 生产分析器；V6 保留回滚；run 19 以 V7 完成全管线 dry-run | **PASS_VERIFIED** |
| R3 编辑优先级 | `scoring.py` P0–P3/REJECT | 单元测试 + run 19 日报按 P0/P1 排序并打印优先级依据 | **PASS_VERIFIED（排序）** |
| R4 周报/月报 | `period_report.py`、`cli --period` | 生成 weekly/monthly 文本+JSON；按文章发布时间取数 | **PASS_VERIFIED（生成）** |
| R5 经济数据引擎 | `economic.py` | 11 datasets / 1,005 observations / 1,804 derived；修订追加测试 | **PASS_VERIFIED（同步/派生）** |
| R6 质量与回测 | `quality.py` | 指标快照 + 30/90 天回测（18 runs，77.78% success）；版本对比；聚类/阅读指标 `NOT_MEASURED` | **PARTIAL（可测项 PASS）** |
| Opportunity 数据库 | `opportunity.py`、`opportunity_discovery.py` | 48 行 `signal_detected`，489 links，48 revisions | **PASS_VERIFIED（signal 层）** |
| Source Pilot | `pilot/` | FR 17 / BLS 971；GDELT 429 | **PARTIAL（GDELT 阻断）** |
| 每日自动化 | `run-digest.ps1 --period auto` | 计划任务 06:00；180 分钟上限 | **PASS_VERIFIED（配置）；真实 dry-run 见 §4** |

## 4. 真实验证

- **迁移演练**：v5 副本 → v9；行数、`PRAGMA integrity_check`、`foreign_key_check` 全部通过。
- **生产迁移**：v5 → v9，备份完整性通过；138/138 `source_id`；220 条旧 skeleton
  `period` 置空（新增 33 条 skeleton 共 253）；24 实体 / 69 mention / 4 candidate links。
- **审计**：`unified_main audit` 对生产库返回 **PARTIAL**，0 个 ERROR；WARN 为
  15 条谱系仅 `declared`、38 个事件无证据（均为 v4 分析跳过）。
- **N0–N5 真实验证**：BEA Personal Income 文章经真实 CPU-only 模型完成 N0–N5，
  8 条 Claim / 7 条 Evidence 写入隔离副本，`verify` 后 **8/8 verified**，0 rejected。
- **模型吞吐**：CPU-only（`-ngl 0`，64K）实测 **10–13 tok/s**（run 19 全程 10.5–13.2）；
  GPU/MoE 分层实测 0.8 tok/s，已改回 CPU-only。run 19 总时长 54 分钟（20 篇分析 + N0–N5 8 篇），
  在计划任务 180 分钟上限内。
- **依赖**：`acceptance` 8/8（config、sources、FreshRSS 27 feeds、model、sqlite、
  report、mail_config、scheduler）。
- **测试**：全量 **1043 项通过**（1 项环境跳过，2026-11-03）。
- **端到端（2026-11-03）**：`tools/e2e_verify.py --limit 3` → `pass`。happy 运行：3 篇分析、
  覆盖率 1.0、PASS、文本/HTML/归档/哈希/计数全部一致；fault 运行（非法 category）：3 条失败
  入库、覆盖率 0、HOLD、0 投递、报告明确写出失败、退出码 1。E2E 同时验证了“缺失数据库按当前
  schema 创建”的路径。
- **真实每日 dry-run**：运行 18（16:29–16:56）完成；取 20 / 分析 11 / 失败 0 / 覆盖率 1.0 / PASS。
- **V7 全管线 dry-run（run 19，18:01–18:55）**：V7 生产提示词；取 20 / 分析 20 / 失败 0 /
  覆盖率 1.0 / PASS；9 个管线步骤全部 ok，0 警告、0 阻断；R1 回填 35 Evidence / 22 Claim；
  N0–N5 处理 8 篇（1 篇已处理、1 篇无数字候选、0 失败），本批 8 篇均为非经济数字段落，
  未产出 r2-v4 Claim；实体 70 条 mention；Opportunity 新建 8、已有 51；经济库同步成功；
  质量快照 `PASS_MEASURED`；未发送邮件（dry-run），退出码 0。

### 邮件版与完整版（2026-11-12）

- 邮件只发送第一至七节与附录说明。用生产库 `--render-only` 实测：邮件版 9.3 KB，完整版 93.6 KB，
  邮件正文不含附录 A/B/C。
- 附录按 `report_hash` 写入 SQLite `report_sections`（首次保存时自建表，不改 schema 版本），
  归档同时保存 `*.email.txt` / `*.email.html`；管理台 `GET /api/report/sections` 可读。
- 测试：全量 1105 项通过（1 项环境跳过，2026-11-12）。

### 可选扩展源（2026-11-12）

- YouTube 访谈：`youtube_source.py`，公开元数据与人工/自动字幕，节选分析，E1 上限；
  `--youtube-check` 可单独试跑。本机 YouTube 字幕请求当前返回 429，通道自动跳过并记录来源问题。
- 公开检索：`web_discovery.py`，Google News RSS（无 key，标题/出版方/日期/链接）、GDELT
  （5 秒限速，本机 429）、NewsAPI/Brave/Guardian（需 key）。页面抓取走 `FullTextFetcher`，
  先读 robots.txt，遇 401/403/429/付费墙停止。Google News 本机实测 3 个区域查询返回 18 条。
- 两通道由 `OR_YOUTUBE_ENABLED` / `OR_DISCOVERY_ENABLED` 控制，默认关闭；本地 JSON 配置
  已在 `.gitignore`，示例配置随仓库、全部 disabled。
- 验证闭环：`--validation-record` 追加写入 `validation_log`，报告在 KJ 与台账显示访谈/定价/买方/决策记录；不覆盖历史。
- 测试：全量 1105 项通过（1 项环境跳过）。

### 决策级报告层（2026-11-12）

- 新增确定性 `readiness_of`：决策级 / 验证级 / 观察级。只有前两级进入关键判断；
  `existing_purchase` 只算验证级，不能单独支撑投入决策。
- 报告新增决策请求、A/B/C 选项、验证台账、风险登记表、停止条件与外部对标局限；
  章节仍保留原有编号，邮件版约 10 KB。
- Prompt v9 新增可选 `action_title` / `so_what` / `why_now` / `kill_criteria`；已在
  真实 FreshRSS 文章上通过 Anthropic 路由 smoke test（schema 0 deviation），v8 保留回滚。
- 现有生产分析仍是 v8，因此本期报告使用回退措辞；下一次真实运行后由 v9 字段替换。
- 未覆盖：市场规模/收入/ROI 测算、竞品对标、一手访谈、财务模型。报告明确标为外部数据缺口，
  不用模型猜测填充。测试：全量 1105 项通过（1 项环境跳过）。

### 发现层与展示层分离

`display.py` 为 Claim / Opportunity / 关联计算 `L0–L3` 展示等级与原因；日报在“数据概览”之后
固定输出“待观察信号（弱信号 / 未确认）”：低置信 Opportunity、有数字候选但无 r2-v4 Claim 的
文章、未确认的事件候选关联，以及 N0–N5 上限外的文章数。发现层不删除任何条目；该区块不改变
评分、发布门禁或存储。质量快照新增 `display` 计数（signal_detected、候选事件关联、有定位但
未核验的 Claim），用于检查“有用信息在哪一层被降级”。

### 邮件可读性修复（2026-11-21）

- **根因**：邮件版 HTML 直接复用完整版的咨询报告版式（`<style>` 块 + CSS grid/flex + SVG
  图表）。163/QQ、Outlook、Gmail 等邮箱客户端会剥离或忽略这三者，收件箱里漏斗、通道分布、
  情报主线等图表退化成没有标签、挤成一行的文字（如“本轮获取42新增27…”），固定分类名也被
  硬截断（“客户痛点与商业机”“技术观察与工程信”“(undeclare”）。
- **修复**：`render_html.py` 的邮件版（`include_appendix=False`）改用纯内联样式的 `<table>`
  重建同一份内容，不用 `<style>`/grid/flex/SVG；完整版本地/管理台版式不变。两版内容、节序、
  门禁与 `_validate_report` 完全一致。已用无头浏览器对邮件版与完整版分别截图核对排版。
- **措辞与截断**：KJ“就绪度”不再复述“依据”已有的证据等级与事实数；B 通道“业务含义”改为
  完整句（“…面临「…」的问题；付费证据：…；可能的交付形态：…（尚未验证）”）；监测清单
  “触发条件”改用未确认缺口（“一旦确认：…”）而非“如何补齐”动作；表格/列表标题截断上限放宽，
  SVG 图表标签按可用宽度截断而非固定字符数，固定分类名整词显示。
- 测试：新增 9 项（`test_html.py::EmailClientCompatibilityTests` 6 项、
  `test_digest.py::ReadabilityTests` 3 项）；全量 1114 项，1111 通过、1 项环境跳过、
  3 项为既有日期敏感失败（`test_web_discovery`/`test_youtube_source`，与本次改动无关）。
- 真实数据验证：对生产库 `--render-only`（只读、不调模型、不发信）重生成报告，邮件版
  HTML 52.8 KB、文本版 15.8 KB，确认无 `<svg`/`<style`、通道名整词显示；并用无头浏览器
  截图核对邮件版与完整版排版。历史“9.3 KB”记录对应更早一次运行，未改写。

### 重定位为个人情报站 + 周期回归 + 模型成本（2026-11-21）

- **产品重定位**：日报主体改为政策/媒体/市场整合与"长线关注"（服务长线投资与个人低成本
  创业）；原机会/买方/就绪度/验证层降为**附录 D** 保留（经核实后才用于下游投资/创业）。
  新增确定性渲染层 `intelligence_headline/intelligence_note/long_term_themes/integration_lines`
  （按情报主线+事件分组，标官方/媒体/市场角度与核实状态，不新调模型）。邮件版=第一至三节+
  附录说明；`report_sections` 新增 `appendix_d`。标题改"个人情报简报"。
- **来源整合与合规取舍**：登记国家统计局/国务院/联合早报/经济学人并核验 feed/robots。
  economist 曾订阅（feed 38）并经所有者批准用浏览器 UA 过 WAF 后抓取成功，但条款页 403 不可
  核验、robots 对命名 LLM/bot 全站 Disallow，属反爬 ToS 灰区；**所有者决定放弃**，已退订 feed 38、
  回退全局 UA 覆盖、改回 `enabled=false/review_required`，改用许可明确的替代源（BBC/NYT 商业/
  科技 + BEA/ONS/Fed/BLS/Census）。统计局为静态列表可 XPath（步骤见 OPERATIONS，待人工订阅）；
  国务院/联合早报为 JS 渲染、FreshRSS 无 JS 引擎抓不了，保持禁用（可改公开检索发现层，需批准）。
  Reuters 因 robots 禁止保持禁用。**YouTube 财经频道与公开检索已获所有者批准启用**
  （2026-11-21）：3 频道 approved+enabled、`OR_YOUTUBE_ENABLED=1`（字幕 429 自动跳过）；
  `OR_DISCOVERY_ENABLED=1`、5 个 approved 查询，含 `gnews-gov-cn-policy`/`gnews-zaobao-china`
  以标题发现层覆盖 JS 渲染的国务院/联合早报（登记行保持禁用），实测各出条目。
  **统计局已启用**：FreshRSS HTML+XPath feed 39（`div.list-content//li/a`），实测 23 条；
  `is_approved` 合法访问方式新增 `html_xpath`（含测试）。
- **周期回归**：月报=上一自然月、年报=上一自然年（参考期口径，下月初/次年初总结），周报 trailing
  7 天；auto 在月初/年初补跑。月/年含回归核验（已确认/被反证/仍开放/数据不足 + 主线/角度聚合 +
  缺口/版本）。基线为空时明说；生产库实测年报 436 事件/1449 主张、回归基线 0（跨期基线需时间积累）。
- **模型成本**：Anthropic 路由稳定 system 前缀加 `cache_control`（`OR_LLM_PROMPT_CACHE` 守卫 +
  HTTP400 粘性回退）；OpenAI/llama.cpp 不受影响；prompt 摘要裁剪 boilerplate（引文定位仍用全文）；
  记录归一化 token/cache usage。不改分析语义/schema/门禁。
- 测试：全量 **1130 项通过、1 环境跳过**；既有 3 个日期敏感测试改为相对日期后不再随时间变红。
  新增 `test_period_report.py`（含自然月/年报）、`test_analyzer.py` 缓存/裁剪/usage、digest/html 重定位语义。
- 真实数据验证：`--render-only` 重生成日报（长线关注 9 主题、机会入附录 D、邮件无附录 D），
  `--period yearly` 生成年报；无头浏览器截图核对新版式。
- 未做/待观察：月/年回归基线随时间积累才有跨期确认/反证；YouTube 本机字幕若 429 该通道自动跳过
  （已记录来源问题，不影响其余源）。

### 项目全量 Review、管线稳定性修复与输出质量升级（2026-12-11）

- **P0 生产缺陷修复**：
  - **周报回退参数崩溃（导致 Run 52–60 连续失败）**：`cli._weekly_llm_caller` 将字符串 `llm_retry_backoff` 直接传入 `LocalAnalyzer` 触发 `ValueError: could not convert string to float: ','`，且未隔离异常导致整轮日报被置为 HOLD。已改为 `parse_backoff()` 并在 `LocalAnalyzer.__init__` 兼容字符串参数；`_maybe_period_reports` 与日报发布隔离，失败记录到 `stats['period_report_error']` 并在完整版方法节明示。
  - **直连 RSS 源被截断（此前 0 篇入库）**：`radar_fetcher.py` 的 13 个精选直连 RSS 源此前拼在 FreshRSS 列表末尾被 `[:max_articles]` 全部切掉。现改为独立限额通道（72h 回看、单源最多 2 篇、单轮最多 15 篇、URL 去重），正文优先取更完整的 `content:encoded`；`admin_server.validate_source_rows` 放行 `direct:<source_id>`。
  - **Opportunity 重复入库与审计误报**：`opportunity_discovery.discover` 创建前检查同 `article_key` 的既有 `seed_signal` 链接，防止重分析产生重复记录；`audit._load_sources` 加载 `.env` 并纳入已配置 YouTube/公开检索源，消除 202 条 `search:*` 误报 ERROR；`build_watchlist` 先检查表存在性；`cli.main` 避免重复挂载 `FileHandler` 泄漏。
- **输出质量升级（不改动评分权重/证据门槛/发布门禁）**：
  - **提示词 v10 + 邮件三层漏斗**：启用 `prompts/analyst_v10.md`，禁止字段值重复输出 `【核心事实】`/`【商业与认知启示】` 前缀；`digest.strip_field_prefix` 在渲染层同步清洗历史记录。邮件版增加同题近重复故事合并（`另见 …`）、单源多样性上限（默认 2 篇）、发布日期显示与沿用结果明示；`store.list_analyses` 与 `cli._stored_items` 补传 `published` 字段。
  - **周报综合与回归修复**：`period_report.weekly_high_signal_items` 改为读取嵌套 `scoring.status`/`evidence_rank`，修复此前未过滤 `filtered` 且全量降为 `T2/E0` 的问题，并加入去重与单源上限；`synthesize_weekly` 自动剥离外层 Markdown 代码围栏；`_synthesis_html` 支持渲染 Markdown 表格与行内加粗/代码/斜体；回归核验不再把通用 `assertion` 谓词跨文章误判为重述并按实质优先级排序；修复 `覆盖率 None`/`发布门禁 None`、机会列表去重、经济指标数值格式化与原子写盘（另输出 `latest-{period}.{txt,html}`）。
- **验证证据**：
  - 全量单元测试：**1152 项通过**（2 项环境跳过，新增 `test_radar_fetcher.py` 及分析器/邮件/周报/管理台回归测试），无 `ResourceWarning`。
  - 合规与只读审计：`source_audit` 63 行 / 37 启用 / **0 errors / 0 warnings**；`unified_main audit` 返回 **`PARTIAL`（0 ERROR）**。
  - 真实库只读渲染：基于 `data/opportunity_radar.sqlite3` 执行 `--render-only` 与周报重建，确认邮件 HTML 无 `<style>/<svg>/grid/flex`、无重复前缀、同题已合并、周报恢复 `T1/E2` 与真实开放回归项（由 1,029 误报降至 6 条）。
- **未验证项（显式说明）**：当前本机分析代理 `127.0.0.1:15721` 未运行，因此**真实调模型分析、直连 RSS 在线抓取与周报 LLM 综合调用**尚未在本次会话实测，待代理启动后运行一次 `--dry-run` / `--period weekly` 验证。

### 2026-12-12 生产首跑复盘、四支柱信源换血与跨界邮件优化

- **2026-12-12 06:00 生产实跑验收（Run 62）**：
  - `run_id=62` 全链路成功结束（`status=success`、`publication_status=PASS`、`coverage=100%`、`analyzed=54/54`、`errors=0`、`9/9` 管线步骤全部成功），修复并验证了昨日的周报综合（`reports/latest-weekly.txt` 产出 3 条跨信源趋势 + Hype Alert + 下周行动矩阵）、直连 RSS 独立通道（`Lenny's Newsletter` 首日入选邮件）与日报邮件投递（3 收件人）。
- **基于近 30 天数据库审计发现的 5 项结构性瓶颈与修复**：
  1. **旧文劫持与直连正文过短**：`config.py`/`cli.py` 新增 `OR_FRESHRSS_MAX_AGE_DAYS`（常规日跑默认 14 天，带 `OR_SAMPLE_SINCE`/`OR_SAMPLE_UNTIL` 确定性采样窗口时自动禁用），避免 FreshRSS 多月前的旧归档改 1 字节就挤占当日 Top 3；`radar_fetcher.py` 将直连 RSS 正文保留上限由 1,200 字符提升至 **4,500 字符**、回看窗口由 72h 扩至 **168h（7 天）**、单轮上限由 15 篇提至 **20 篇**（单源仍限 2 篇）。
  2. **邮件 AI 单一化与时效降权**（仅呈现层，不改评分权重/证据门槛/发布门禁）：`digest.email_funnel` 与 `render_html._render_html_email` 新增 14 天旧文排序降权、地方空标题公告过滤，并为高相关宏观/政策/产业供应链信号保留最多 2 个速览跨界坑位；同批 54 篇只读重渲染确认 25 天前的 `Ignite 2026` 自动退出深度 Top 3，替换为当日 `AWS Bedrock`，速览区补齐 `FRED Blog` 与 `BEA News` 宏观硬数据。
  3. **信源四支柱换血（`config/sources.local.csv` 与模板 `config/sources.csv` 同步，共 76 行，本机启用 42 个）**：
     - 停用 10 个 30 天产出 0 priority / 88%–100% 过滤噪音源（`huggingface-blog`、`us-fed`、`cn-nbs`、`amd-ir`、`hn-show`、`hn-ask`、`openai-community`、`arxiv-cs-ai`、`arxiv-cs-lg`、`us-bls`）；停用 404 的 `latepost-podcast` 与条款灰区的 `economist-finance`。
     - 修复 2 个 404 直连源：`a16z`（切至 `https://a16z.substack.com/feed`）与 `collab-fund`（切至 `https://feeds.feedburner.com/collabfund`）。
     - 激活 4 个高信噪比既有源：`openai-news`、`google-ai-blog`、`github-blog`、`ieee-spectrum`；新增 13 个实测 HTTP 200 直连源覆盖四大支柱——**AI/基建/工程**（`cloudflare-blog`、`pragmatic-engineer`、`interconnects`、`thezvi`）、**宏观/资本/产业产能**（`construction-physics`、`noahpinion`、`klement-investing`、`marginal-revolution`、`net-interest`）、**中国与亚洲政策/商业/科技**（`chinatalk`、`pekingnology`、`ruanyifeng`、`scmp-business`）。严格按实测付费墙情况标注 `full_text` 或 `excerpt`。
  4. **公开检索与 YouTube 通道升级**：`config/discovery_sources.json` 停用冗余的 UK/SG 重复查询，新增 `gnews-ai-commercial`（AI 定价/ARR/企业支出），将 `gnews-gov-cn-policy` 收紧为 `site:www.gov.cn (国务院 OR 发改委 OR 工信部 OR 央行 OR 财政部)` 彻底过滤区县空洞通稿；`config/youtube_sources.json` 停用 `yt-cnbc-makeit`，扩充财经频道关键词修复 `title_keywords` 0/9 命中问题，并新增实测 HTTP 200 的 `yt-yc`、`yt-a16z`、`yt-dwarkesh`。
  5. **历史停用扩展源审计兼容**：`web_discovery.source_objects` / `youtube_source.source_objects` 支持 `include_disabled=True`，供 `audit._load_sources` 识别已停用但仍留存在历史数据库中的 `search:*` / `yt-*` 来源，保持 `unified_main audit` 0 ERROR。
- **验证证据（2026-12-12）**：
  - 全量单元测试：**1155 项通过**（2 项环境跳过，0 失败）。
  - 注册表与库审计：`source_audit` 76 行 / 42 启用 / **0 errors / 0 warnings**（模板 `config/sources.csv` 76 行 / 0 启用 / 0 errors / 0 warnings）；`unified_main audit` 返回 **`PARTIAL`（0 ERROR）**。
  - 在线直连 RSS 实测：`radar_fetcher.collect_direct_sources(..., hours_lookback=168)` 实测返回 **169 篇 / 21 个活跃源 / 均长 2,058 字符 / 0 警告 0 404**。
  - 只读渲染验证：`--render-only` 生成的邮件 HTML（8.2 KB）无 `<style>/<svg>/grid/flex`，已含 `FRED Blog` / `BEA News` / `AWS` 且旧月度 `Ignite` 已退出。
  - **未验证项（显式说明）**：新增 13 个直连源与调整后的公开检索/YouTube 通道尚未经过真实 LLM 端到端 `--dry-run` 评分测试，待下一次 06:00 计划任务或手动开启代理跑 `--dry-run` 后确认实跑转化率。

## 5. 当前限制（不掩盖）

1. **事件聚合**：135 events / 135 articles，0 个多文章事件；独立来源佐证 0；转载
   `syndication_group` 仍为空。这是来源覆盖与正文相似度问题，不是模型问题。
2. **N2/N3 语义参考**：只有 10 篇人工参考；不能外推到全部语料。Google/Intel title-only
   与 Personal Income 0.2% DPI 仍有已知缺口。
3. **提示词**：生产为 v9（v8 + `action_title`/`so_what`/`why_now`/`kill_criteria`，均为可选字段）；
   v8 保留回滚，v7 与 v6 也保留。N0–N5 使用 r2-v4 契约。
4. **Opportunity**：只有 `signal_detected`；problem/buyer 是模型提示，不是确认事实；
   66 行没有经过人工 `problem_supported`/`buyer_identified`/`payment_verified` 提升。
5. **来源覆盖**：29 个启用源（2026-11-08 经合规核验新增 14 个：BLS、Census、Google×3、
   Hugging Face、Microsoft×2、AWS、TechCrunch、MIT Technology Review、AMD IR、arXiv×2），
   每轮取数 40；SEC/EIA 独立；GDELT 仍被 429 阻断；Federal Register 与 BLS 每日同步到独立
   Pilot 库，但数据不进入日报正文。SEC 缺少 `OR_INGEST_SEC_USER_AGENT`，状态 `not_configured`。
   核验记录见 `docs/SOURCE_COMPLIANCE_REVIEW_2026-11-08.md`。
6. **政策线为空（已知缺口）**：注册表内唯一政策源为中国人民银行，只有 HTML 栏目页且
   `robots.txt` 为 `Disallow: /`，不可抓取。候选已核验但**未启用**：欧盟委员会新闻稿 RSS
   （CC BY 4.0）、UK GOV.UK 公告 Atom（OGL v3.0）可直接批准；中国政府网 RSS 条款限制较严，
   需人工确认。在新增并批准之前，日报的政策监管内容会一直为 0，报告不以此掩盖。
7. **R6**：事件聚类 precision/recall 无可信标注基准，标 `NOT_MEASURED`；N1 benchmark
   是冻结静态结果，不是每日重跑。
8. **全文抓取**：所有来源 `full_text_fetch=none`；E2 只来自已声明 `full_text` 的来源。
9. **邮件**：HOLD 不发订阅/告警邮件；失败无自动重试。
10. **主张结构**：323 条 Claim 中 321 条是 R1 `skeleton`（无 period、无数值，全部
   `unverifiable`），只有 2 条是 N0–N5 的 `n5` Claim。run 19 的 8 篇 N0–N5 输入都是
   非经济数字段落（HN/论坛/版本号），未产出 r2-v4 Claim。数值主张依赖 RSS 摘要本身包含
   数字；全文抓取仍全部关闭。

## 6. 运行方式

- 计划任务：`OpportunityRadarDaily`，每天 06:00，180 分钟上限，`--period auto`。
- 服务：FreshRSS `127.0.0.1:8088`（Docker Compose）；模型 `127.0.0.1:8080/v1`
  CPU-only、64K、单 slot；SMTP 163:465 SSL。
- 生产迁移：`unified_main db-migrate --apply --backup <file>`；业务 CLI `migrate=False`，
  schema 低于 v9 直接报错。
- 日报：`reports/latest-digest.{txt,html}` + `reports/archive/YYYY/MM/DD/`。
- 周报/月报：`reports/weekly-*` / `reports/monthly-*`；经济库与质量库见 §1。

## 7. 文档

权威文档只剩：`README.md`、`docs/PRD.md`、`docs/ARCHITECTURE.md`、`docs/PROJECT_STATUS.md`、
`docs/OPERATIONS.md`、`docs/CLAIM_PIPELINE.md`、`docs/EVIDENCE_AND_LANES.md`、
`docs/SOURCE_POLICY.md`、`docs/SECURITY_PRIVACY_SOURCE_COMPLIANCE.md`、
`docs/E2E_VERIFICATION.md`。已取代的开发路线、Batch 说明、Pilot 研究与旧模块文档移到
`docs/archive/superseded-2026-11-03/`。
