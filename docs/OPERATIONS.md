# Operations

## Services

| Service | Endpoint | Start | Stop |
|---|---|---|---|
| FreshRSS | `http://127.0.0.1:8088` | `docker compose up -d` | `docker compose down` |
| Local model | `http://127.0.0.1:8080/v1` | `.\deploy\windows\start-model.ps1` | stop the pid in `reports\llama-server.pid` |
| Admin UI | `http://127.0.0.1:8090` | `.\deploy\windows\start-admin.ps1` | Ctrl+C |

The production analysis prompt is `prompts/analyst_v10.md` (`OR_PROMPT_PATH`); v9/v8/v7/v6 are retained for rollback.
`start-model.ps1` defaults to `-DeviceMode auto` (64K context, `--lazy-mode on`, `-t 8 -tb 16`, `--cache-idle-slots`):
when ComfyUI (8188/8189) is not listening AND `Vulkan0` reports >= 5500 MiB free VRAM, it runs Vulkan GPU-MoE
(`-ngl 99 --cpu-moe -ot per_layer_token_embd=CPU -ctk q8_0 -ctv q8_0`, ~15.3 tok/s); otherwise it falls back to
CPU-only (`-ngl 0`, ~8.8 tok/s, 0 VRAM) so ComfyUI never OOMs. Do not raise the timeout to hide a throughput problem.

Only one llama-server may use 8080. `start-model.ps1` waits for a foreign listener, never
opens a second port and never kills another process. `run-digest.ps1` stops only the server
it started (pid file + command line carrying `--api-key`).

The port wait is capped at **1800 s (30 min)** and then exits 75, recorded as
`port 8080 stayed busy for 1800s; this run is deferred`. The old 28800 s default could never
complete inside the task's 180-minute limit: it only made the run look hung and then be killed
with a start line and no ending.

## Analyzer backend

Analysis is one HTTP client (`analyzer.LocalAnalyzer`) with two transports over the same
contract. Two setups are known to work:

| Backend | `OR_LLM_API_STYLE` | `OR_LLM_BASE_URL` | `OR_LLM_MODEL` | `OR_LLM_MAX_TOKENS` |
|---|---|---|---|---|
| Local llama-server (`Qwen4-35B-A3B`, **production**) | `openai` | `http://127.0.0.1:8080/v1` | `Qwen4-35B-A3B` | `3200` |
| cc-switch proxy, Claude Code route (backup) | `anthropic` | `http://127.0.0.1:15721/v1` | `claude-sonnet-5` | `8000` |

`OR_LLM_API_STYLE` picks the wire protocol: `openai` posts to `{base}/chat/completions`,
`anthropic` posts to `{base}/messages` (top-level `system`, `x-api-key` +
`anthropic-version`, answer in `content` text blocks). The cc-switch proxy serves both, but
only the Anthropic route is the one Claude Code itself uses; the proxy labels the other
`Codex endpoint`, and it is not used here. Everything above the transport — prompt, parser,
retries, failure causes — is shared, so the backend does not change what is asked or how the
answer is checked.

**Prompt caching / token cost (2026-11-21).** On the Anthropic route the stable system prefix is
sent as a cacheable block (`cache_control: ephemeral`), controlled by `OR_LLM_PROMPT_CACHE`
(default on; set `0` to disable). If the proxy rejects the field with HTTP 400 the client disables
caching stickily for the process and retries uncached, so a non-forwarding proxy degrades instead
of failing the run. OpenAI/llama.cpp never receive the field. The prompt summary is trimmed of
boilerplate/repeated lines before sending (quote locating still runs on the full article, so no
evidence is lost); per-call normalized token/cache usage is recorded in run metrics.

`run-digest.ps1` starts `start-model.ps1` only when `OR_LLM_BASE_URL` resolves to
`127.0.0.1:8080`; with any other endpoint it logs `analyzer endpoint is external` and leaves
the local model alone.

**The token budget is not a per-backend preference.** On the proxy, the V7 system prompt
spends ~1400-1800 reasoning tokens before any JSON is emitted, and long articles spend
more. With `OR_LLM_MAX_TOKENS=1400` the completion came back empty and looked like a dead
model; at 4000, 3 of 20 articles on 2026-11-08 still returned no text. Keep it at 8000.
An empty answer is recorded as cause `empty_completion` (not a circuit-breaker cause) and
retried once with double the budget before the article is counted as failed.

Health: `health_ok` accepts both `{"status":"ok"}` (llama.cpp) and
`{"status":"healthy"}` (the cc-switch proxy). Anything else is treated as a dead endpoint.

Rollback to the local instance: restore `.env.bak-2026-11-08-local-qwen` over `.env`
(`OR_MODEL_AUTOSTART=1` restarts the local server from the CLI if it is down).

## Daily task

`OpportunityRadarDaily` runs at 06:00 and calls:

```
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "<project>\deploy\windows\run-digest.ps1"
```

`run-digest.ps1` starts Compose and the model, runs `deploy/windows/run-sources.ps1`
(SEC, EIA, Federal Register, BLS — each into its own database, before the CLI so the
economic engine reads today's observations), then runs
`python -m opportunity_radar.cli --period auto`. `OR_PIPELINE_ENABLED=0` disables the
post-analysis pipeline for isolated tests; `OR_CLAIM_PIPELINE_MAX_ARTICLES` (default 8)
bounds how many new articles go through N0–N5 each run. The task has `StartWhenAvailable`,
battery restrictions off, `MultipleInstances=IgnoreNew` and a **180-minute** execution limit.

Launcher phases and their ceilings (all inside the 180-minute limit, 10200 s in total):

| Phase | Wait | On expiry |
|---|---|---|
| docker | 600 s — starts Docker Desktop if the engine is down (`AutoStart=false` on this machine, so a reboot leaves it closed) | `LAUNCHER ERROR in phase docker` |
| model | 2400 s (1800 s of port wait + 600 s cold load); `start-model` defers on a busy port after 1800 s | exit 75 recorded as deferred |
| sources | 900 s | warning, digest continues |
| cli | 6300 s | exit 124, `TIMEOUT` line |

The CLI gets the largest share because a cold CPU-only run spent 55 minutes on 19 analyses
alone on 2026-11-08, before the post-analysis pipeline; a 3600 s ceiling killed a run that was
still working. Every analysed article now logs `Analyzed n of m article(s)`, and the CLI runs
with `-u`, so a long run shows progress instead of an empty log.

Each child script writes `reports\<phase>.out.log` / `.err.log` and is read back into
`reports/scheduler-run.log` when it exits. Child output must never travel through a
PowerShell pipeline (`| Out-String`): inheritable pipe handles reach grandchildren, and a
`llama-server` holding the write end leaves the launcher waiting for an EOF that never comes.
That was the 2026-11-04..11-07 failure, where every run left a start line, no ending, and an
`launcher-inflight.json` marker that the next day reported.
`--period auto` writes the daily brief, plus a weekly report every 7 days, a monthly report
every 30 days and a yearly report every 365 days (catch-up uses the last report's mtime).
Monthly/yearly include a regression review (confirmed / contradicted / open / insufficient)
over baseline claims; an empty baseline is stated plainly, not fabricated.

Source sync semantics:

- Each source writes only its own database (`data/ingest/...`, `data/pilot/...`); SEC/EIA
  never enter the RSS tables, the prompt or the report body.
- `reports/sources/latest.json` records one status per source: `ok`, `not_configured`
  (exit 2, missing credentials or a rights refusal), `failed`. GDELT is recorded as
  `frozen` (HTTP 429) and is not retried by the scheduler.
- A failing or unconfigured source never blocks the digest, but it is logged in
  `reports/scheduler-run.log` and printed in the digest appendix as
  `外部数据源同步（日期）`, so it cannot look like a quiet day.

Failure semantics:

- Model unavailable at preflight: `runs` row `failed` + HOLD, exit 3, no subscription mail.
- Model dies mid-run: bounded retries, health probe, circuit breaker; remaining articles are
  recorded as `not_attempted`, coverage falls, HOLD below 0.5.
- Unified pipeline blocking failure: HOLD with the failing step named in the report.
- No new content: `no_new_content`, no mail.
- Duplicate: report-hash idempotency per recipient, no second send.
- HOLD sends neither subscription nor alert mail; the local report and `runs` row are kept.
- A launcher killed from outside leaves `reports/launcher-inflight.json`; the next run
  reports it, including whether the recorded launcher pid was still alive (a hang) or gone
  (a kill).

## Commands

```
py -3 -m opportunity_radar.cli --dry-run                 # real fetch + model + full pipeline, no mail
py -3 -m opportunity_radar.cli --render-only             # re-render latest, read-only
py -3 -m opportunity_radar.cli --period weekly|monthly|yearly   # rebuild a period report
py -3 -m opportunity_radar.unified_main audit --db <db>  # read-only end-to-end audit
py -3 -m opportunity_radar.unified_main db-migrate --db <db>                 # preview
py -3 -m opportunity_radar.unified_main db-migrate --db <db> --apply --backup <file>
py -3 -m opportunity_radar.unified_main economic
py -3 -m opportunity_radar.unified_main opportunities
py -3 -m opportunity_radar.unified_main quality
py -3 -m opportunity_radar.unified_main backtest
py -3 -m opportunity_radar.source_audit
py -3 -m opportunity_radar.acceptance                     # real environment checks
```

Tests: `.\.venv\Scripts\python.exe -m unittest discover -s tests -v`.
Offline sample: `python -m opportunity_radar.cli --dry-run --sample`.
End-to-end fault injection: `py -3 tools/e2e_verify.py --limit 3`.

## 新来源接入（个人情报站，2026-11-21）

日报重定位为政策/媒体/市场情报站。来源启用必须通过 `is_approved`（enabled + approved +
rss/atom/official_api + https feed_url + 有 `freshrss_feed_id`），因此**无 RSS/无 feed 的来源
无法仅靠改配置启用**，必须先在 FreshRSS 里存在一个能抓的 feed。

**已启用（许可明确）**：BBC/NYT 商业与科技栏目（feed 24–27）、BEA/ONS/Fed/BLS/Census 官方统计。
它们覆盖宏观/政策/媒体/市场反响，作为同类情报的合规主力。

**economist-finance：已放弃（2026-11-21 所有者决定）**。条款页 403 不可核验；robots 通用段虽放行
RSS，但对命名 LLM/bot 全站 Disallow，浏览器 UA 过 WAF 属反爬 ToS 灰区。已退订 FreshRSS feed 38、
回退全局 UA 覆盖、登记改回 `enabled=false / review_required`，改用上面的替代源。

**国家统计局 cn-nbs：已启用（2026-11-21，所有者批准）**。静态列表、无 RSS，用 FreshRSS
「HTML + XPath」检索（feed 39，`kind=10`）：
- 订阅 URL：`https://www.stats.gov.cn/sj/zxfb/`
- items XPath：`//div[contains(@class,'list-content')]//li/a`
- title：`string(.)`；uri：`./@href`；content：`string(.)`；timestamp：留空
- 实测 23 条、标题与 https 链接正常；登记 `access_method=html_xpath`、`freshrss_feed_id=39`、
  approved + enabled。`is_approved` 的合法访问方式已含 `html_xpath`（政府公开信息、robots 放行、
  仅标题/摘要层）。注意：列表容器是 `div.list-content`，不是页面上另一处 `icon-list` 图标块。

**国务院 cn-state-council / 联合早报 sg-zaobao（FreshRSS 抓不了，改公开检索覆盖）**：列表为 JS
渲染，静态 HTML 无条目链接，FreshRSS 无 JS 引擎，XPath 也无效；登记行保持禁用。**2026-11-21
所有者批准公开检索**，新增 Google News 标题发现层查询 `gnews-gov-cn-policy`（`site:gov.cn 政策`）
与 `gnews-zaobao-china`（`site:zaobao.com.sg`），实测各出条目；仅标题+链接、不抓全文。

**YouTube 财经频道（Bloomberg/Yahoo/CNBC）：已启用（2026-11-21 所有者批准）**。
`config/youtube_sources.json` 三频道 approved + enabled，全局 enabled=true，`OR_YOUTUBE_ENABLED=1`；
仅公开 RSS/人工·自动字幕节选，E1 上限，不下载整片。本机字幕请求若 429 会自动跳过并记录来源问题。

**公开检索（web_discovery）：已启用**。`OR_DISCOVERY_ENABLED=1`，5 个 approved 查询
（3 个 AI 基础设施区域查询 + 早报/国务院标题查询）；Google News RSS 仅标题发现层，
`fetch_pages=false` 不抓页面正文。

Reuters 因 robots 明确禁止未授权自动采集保持禁用。付费墙来源一律只作标题/摘要发现层，
不抓全文、不绕登录/robots。

## Database

Production: `data/opportunity_radar.sqlite3`, schema **v9**. Business commands open with
`migrate=False`; an existing lower schema raises `SchemaVersionError` and points to
`db-migrate`. A database that does not exist yet is created with the current schema by the
first CLI run (fresh install, isolated E2E); the guard only stops an older existing file.
`audit`, `report`, `--render-only` stay read-only. `db-migrate --apply` requires a different,
integrity-checked backup file. A migration rehearsal and the production backup are in
`data/archive/final-migration-2026-11-03/`.

Isolated stores:

- SEC/EIA: `data/ingest/opportunity_radar_ingest.sqlite3`
- Source Pilot: `data/pilot/source_pilot.sqlite3`
- Claim node runs: `data/claim-pipeline/node_runs.sqlite3`
- Economic: `data/economic/economic.sqlite3`
- Quality: `data/quality/quality.sqlite3`

## Reports and logs

- `reports/latest-digest.{txt,html}` is the complete report (with appendices);
  `reports/latest-digest-email.{txt,html}` is the exact edition mailed. Admin resend reads the
  email edition, never the full one.
- Archive `reports/archive/YYYY/MM/DD/` keeps text, HTML, `*.email.txt`, `*.email.html`,
  `items.json` and `manifest.json`.
- Appendix sections are also stored in SQLite `report_sections` keyed by report hash;
  `GET /api/report/sections` returns the latest stored brief and appendices.
- Weekly/monthly: `reports/weekly-*.txt|json`, `reports/monthly-*.txt|json`, archived under
  `reports/archive/`.
- Quality: `reports/quality/latest.{json,md}`.
- Logs: `reports/scheduler-run.log`, `cli-run.log`, `cli-run.err.log`,
  `opportunity-radar.log`, `llama-server.log`, `llama-server.err.log`, `model-defer.log`.
- `reports/llama-server.pid` exists only while a project model instance is running.

## SMTP check

`py -3 -m opportunity_radar.mail_test` sends one test message. 465/994 use implicit TLS;
163 mail requires an authorization code, not the account password. Real daily mail is sent
only after the publication gate passes and the report is not a duplicate.

## Prompt version and rollback

Production uses `prompts/analyst_v9.md` through `OR_PROMPT_PATH`. V9 adds `action_title`,
`so_what`, `why_now` and `kill_criteria` to the v5 contract; they are optional, so v8/v7/v6
records keep rendering. `prompts/analyst_v8.md` is the rollback prompt. The analysis input
hash includes the model, prompt version and prompt hash, so changing the prompt invalidates
the old analysis instead of silently reusing it.

Rollback: set `OR_PROMPT_PATH=prompts/analyst_v8.md`, restart the CLI. The v7-switch database
backup remains only for the historical V7 run; V9 adds no required field, so existing
analyses and rows remain valid. The live task keeps using `--period auto` and the same pipeline.

## Optional source expansion (YouTube and public search)

Both channels are opt-in and additive. They never change scoring, the evidence gate or the
publication gate; a failure is recorded as a source issue and the run continues.

| Channel | Local config | Environment flag | Probe |
|---|---|---|---|
| YouTube interviews | `config/youtube_sources.json` | `OR_YOUTUBE_ENABLED=1` | `python -m opportunity_radar.cli --youtube-check "<URL>"` |
| Public news search | `config/discovery_sources.json` | `OR_DISCOVERY_ENABLED=1` | `python -m opportunity_radar.cli --search-check "<query>" --search-provider google_news` |

- YouTube uses `OR_YTDLP` (default `E:/YouTube-B/.venv/Scripts/yt-dlp.exe`), public metadata
  and creator/auto subtitles only. No video download, no cookies, no Chinese auto-translation.
  The full subtitle file stays under `data/youtube/<video_id>/`; the article carries a bounded
  keyword-selected excerpt and is graded at E1.
- Search providers: Google News RSS (no key), GDELT (no key, one request per 5 s), NewsAPI,
  Brave and Guardian (keys via `OR_NEWSAPI_KEY`, `OR_BRAVE_API_KEY`, `OR_GUARDIAN_API_KEY`).
  Google News RSS is headline/publisher/date/link only; snippets require one of the keyed
  providers. GDELT currently answers HTTP 429 from this network and is disabled locally.
- Optional page fetching goes through `FullTextFetcher`: robots.txt first, same-host redirects
  only, 401/403/429 and paywall pages stop, text is bounded. A fetched page is still E1 until a
  reviewer declares the source `content_access_level=full_text`.
- The local JSON registries are ignored by Git; the tracked `.example.json` files are disabled.
  Both require `permission_status=approved` and the environment flag before they run.

## Validation log (append-only)

Record an interview, pricing check, buyer conversation or decision against a candidate:

```text
python -m opportunity_radar.cli --validation-record   --candidate "<article URL or exact title>"   --validation-kind interview --validation-result supports   --validation-note "buyer confirmed a budget and a 2-week evaluation window"   --validation-evidence "<URL or file reference>"
```

Rows go to SQLite `validation_log` and are never rewritten. The next report shows them on the
matching judgment and in the validation ledger. `supports` / `contradicts` / `unknown` describe
what the observation says, not a probability.
