# Opportunity Radar — 工作指导

本文件规定**怎么在这个仓库里工作**：原则、边界、阶段纪律与文档地图。
产品是什么、有哪些功能，见 `docs/PRD.md`；当前做到哪一步，见 `docs/PROJECT_STATUS.md`。

## 项目一句话

本地优先的商业与产业情报系统：真实来源 → 结构化证据 → 可复核的判断。不是 RSS 阅读器，
不是让模型自动写财经文章的工具。

## 工作原则

1. **证据优先**：任何结论都要能回到原始文本与位置。模型输出是待核验的材料，不是事实。
2. **隔离**：SEC/EIA 有独立数据库与入口，不写入 RSS 业务表、不进入 LLM 与日报；两库共享数据契约，
   不共享文件。
3. **可复现**：确定性规则优先；模型、提示词、规则、数据版本随记录保存；同输入同输出。
4. **失败要可见**：运行失败、覆盖率不足、证据缺失都必须在报告与运行记录里出现，不能被渲染成
   "今天没有信号"。
5. **保守合并**：不确定就保持独立。候选关联写 `candidate`，未知来源写 `unknown`。

## 交付纪律

- 阶段完成的定义是：代码 + 测试 + 真实数据验证 + 文档记录。缺一项就说缺哪一项。
- 每个阶段独立提交；不改写已推送的提交；不把未验证的改动混进提交。
- 真实运行需要本机 FreshRSS 与 `llama-server`；没有就明确写"未验证"，不要用 mock 结果代替。
- 生产库迁移必须有可恢复备份；先在副本演练，再对生产执行。
- 本地 LLM 单端口 **8080**，项目实例 **CPU-only**（`-ngl 0`，64K）。`start-model.ps1`
  检测到端口被占用时等待（`MaxWaitSeconds`），不另开端口、不 kill 别人的进程；
  `run-digest.ps1` 只停止本次启动的实例（`reports\llama-server.pid`）。

## 工程约定

- 运行期只用 Python 标准库；新增依赖需要先证明标准库不够用，并记录理由与版本。
- 数据库迁移只允许附加（`CREATE TABLE` / `ADD COLUMN`），用 `PRAGMA user_version` 记录版本；
  只读路径（如 `--render-only`）不触发迁移。
- 文章、证据、纠正记录都是追加式；不覆盖历史，不改写已发生的验收结论。
- 报告先写临时文件并校验，失败时保留上一份有效报告。
- 密钥只从环境变量读取；日志要脱敏。

## Token 节约约定（Claude 会话纪律）

依据 2026-11-21 对历史会话的用量审计（单会话 728 轮不压缩，上下文 4.3 万涨到 42.6 万，
累计输入 2.08 亿 token，98% 为缓存重读）。后续会话按以下执行：

1. **阶段收尾就交接**：任务到自然节点（一个功能改完+测试过）就总结收尾，建议开新会话继续
   下一任务；不在单会话里无限续跑多个任务。
2. **工具合并**：读文件/搜内容用 Read/Grep 专用工具，不用 bash grep/sed 切片；相互独立的
   检查合并到一次调用（一条命令或并行工具调用），减少往返。
3. **Edit 后不重读**：Edit/Write 成功即生效，不再整读文件验证。
4. **截图批量验证**：UI 改动攒一批再截图确认一次，不逐条改逐条截；交付前仍须完整浏览器验证。
5. **探索外包**：试错性搜索/调研用 fork 或 Explore 子 agent，主线只接收结论。
6. **不省的部分**：测试运行、git status 检查、证据与验证纪律照常执行，不为省 token 打折。
7. 回复用精简话术：结论先行，不写长段过程叙述。

## 硬性禁止

1. 把模型自评或模型抽取的字段当作独立验证。
2. 把多篇转载当作多来源佐证；把同一机构的多个栏目当作多个来源。
3. 在来源谱系未知时声称"独立佐证"。
4. 把咨询报告预测写成已发生事实；把论文、开源项目与商业部署混为一谈。
5. 未经批准修改评分权重、证据门槛或发布门禁。
6. 让 SEC/EIA 数据进入 RSS 业务表、LLM 分析或日报。
7. 绕过登录、付费墙、robots 或访问限制；接入未核验许可的来源。
8. 在没有基准数据时宣称准确率、覆盖率或"已验证"。

## 当前阶段

R0–R6 已进入同一生产管线。每日 `cli` 在分析后自动执行 R1 回填、N0–N5 数值主张、
实体/谱系、事件候选、`verify` 核验、Opportunity 发现、经济数据同步与 R6 质量快照。
生产库已迁移到 schema v9；历史 skeleton Claim 的 `period` 已修正，`source_id` 已回填。
Opportunity 只创建 `signal_detected`，不自动声称 problem/buyer/payment 已验证。
生产分析器使用 V10（`OR_PROMPT_PATH=prompts/analyst_v10.md`，面向 OPC 与跨界认知内参，产出纯正文 `action_title`/`summary_zh`/`so_what`/`why_now`/`kill_criteria` 且过滤空谈预告）；V9/V8 保留为回滚版本。
分析后端全本地化运行（2026-12-12 切换）：`OR_LLM_API_STYLE=openai`，`http://127.0.0.1:8080/v1`，
模型 `Qwen4-35B-A3B`（`D:\AI\models\Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf`，CPU-only 64K + `--lazy-mode on` + `--cache-idle-slots`），内容不出本机；历史 Anthropic 代理配置备份于 `.env.bak-2026-12-12-anthropic`。
日报每日 06:00，周报/月报/年报由 `--period auto` 按周日或逾期 7 天 / 自然月 / 自然年节奏生成；
周报支持跨天综合（`prompts/weekly_synthesis.md` + 低信号熔断），且周期报告异常与日报发布隔离，不阻断每日投递；月/年含回归核验。
日报定位为个人情报站：完整版（本地与管理台 `/report`）保留第一至三节政策/媒体/市场整合、证据方法与附录 D/A/B/C；
邮件版采用三层漏斗（`今日认知主线` + `一、深度信号` + `二、商业与经济速览` + 噪音折叠计数），含前缀清洗、同题近重复合并、14 天旧文降权、单源多样性上限、宏观/政策/产业链跨界坑位平衡与发布日期展示，完整证据链与附录按 `report_hash` 写入 SQLite `report_sections` 并归档。
就绪度（决策级/验证级/观察级）仍确定性计算并门禁附录 D 的关键判断，`existing_purchase` 只算验证级；情报主体未核实不作为投入依据。
可选扩展源：直连精选 RSS（`radar_fetcher.py`，`direct:<source_id>` 独立限额通道，168h 回看、4,500 字符正文上限、不与 FreshRSS 互相挤占；FreshRSS 默认受 `OR_FRESHRSS_MAX_AGE_DAYS=14` 时效护栏约束）、YouTube 访谈字幕（`youtube_source.py`）与公开检索（`web_discovery.py`），
其中 YouTube 与公开检索由 `OR_YOUTUBE_ENABLED` / `OR_DISCOVERY_ENABLED` 控制，默认关闭；只走公开 RSS/API、
robots 允许的页面与人工/自动字幕，不下载整片、不绕过限制，证据按 E1 上限处理。

## 文档地图

| 文档 | 写什么 |
|---|---|
| `README.md` | 产品入口：是什么、怎么装、怎么跑、数据怎么流 |
| `docs/PRD.md` | 产品定义：用户、通道、功能需求、数据模型、质量框架 |
| `docs/REPORT_FORMAT.md` | 报告体例：咨询结构、写作规则、门禁与语言约束 |
| `docs/PROJECT_STATUS.md` | 当前事实：已交付、数据库现状、验收矩阵、缺口 |
| `docs/ARCHITECTURE.md` | 模块职责、数据流、统一生产管线与 R3–R6 |
| `docs/OPERATIONS.md` | 日常运行、排障、任务计划、数据库迁移 |
| `docs/EVIDENCE_AND_LANES.md` | 证据等级与通道评分规则 |
| `docs/CLAIM_PIPELINE.md` | 主张提取流水线：N0–N5 的契约、失败语义、限制 |
| `docs/SOURCE_POLICY.md` | 来源准入与治理字段 |
| `docs/SECURITY_PRIVACY_SOURCE_COMPLIANCE.md` | 安全、隐私与来源合规边界 |
| `docs/E2E_VERIFICATION.md` | 端到端验证方法与边界 |
| `docs/archive/` | 历史与已取代文档（冻结，不再修改） |
