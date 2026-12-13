# Prompt assets

Prompts are versioned assets, not code strings.

| File | Role | Used at runtime |
|---|---|---|
| `analyst_v11.md` | 本地单篇分析，最多 3 条事实、4 条主张、1 条推断和 1 个缺口 | `OR_PROMPT_PATH` 指向它 |
| `analyst_v10.md` / `analyst_v9.md` | 历史版本 | 回滚时显式指定 |
| `analyst_v8.md` | 回滚提示词（v9 之前的生产版本） | 仅当 `OR_PROMPT_PATH=prompts/analyst_v8.md` |
| `analyst_v7.md` / `analyst.md` | 历史回滚版本 | 仅在显式指定时使用 |
| `shared/output_contract.md` | 所有提示词必须遵守的输出与证据规则 | 运行时自动追加 |
| `shared/style_guide_zh.md` | 中文简报的写作规则 | 运行时自动追加 |

- 版本号与提示词哈希随每条分析保存（`meta.prompt_version` / `meta.prompt_hash`），
  并进入 `analysis_input_hash`：默认换提示词会使旧分析失效。仅对已审阅的 v10（95b2bc2166d8）到 v11（c1dd7b1756a0）迁移，原文、标题和链接均未变时沿用原记录和原版本标记，以免风格调整触发整批重算。
- 修改提示词的步骤：递增 `VERSION` → 跑全量单元测试 → 用固定样本重跑对比 → 再切换
  `OR_PROMPT_PATH`。切换与回滚见 `docs/OPERATIONS.md`。
- 当前生产契约是 schema v5（`facts` / `inferences` / `gaps` / `actions`）+ `claims`；v9 的四个执行层字段为可选，旧记录缺省时由渲染器回退；
  N0–N5 的 Claim 契约是 `r2-v4`（见 `docs/CLAIM_PIPELINE.md`）。
- `opportunity_radar/analyzer.py` 中保留了内置回退提示词；只有在没有任何提示词文件时才使用它，
  修改提示词时需保持字段一致，否则缺少文件会静默使用旧契约。
- 证据抽取、商业评估、审阅、编辑改写等分角色提示词尚未接入单次调用管线，本目录不保留未使用的草稿。
