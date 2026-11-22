"""HTML editions of the brief.

The full/local edition (`include_appendix=True`) is a printed consulting document, not a web
page: a fixed max-width sheet with a cover, a numbering system, restrained typography, SVG
charts and a print stylesheet, so it reads the same on screen and on paper.

The emailed edition (`include_appendix=False`, see `_render_html_email`) rebuilds the same
content with inline styles and real tables only — no `<style>` block, no CSS grid/flex, no
SVG — because most mail clients strip or ignore all three, which turned the consulting sheet
into unlabeled, run-together text in the inbox. All text is escaped in both editions; the only
links are https URLs from source metadata.
"""
from collections import Counter
from datetime import datetime
from html import escape
from urllib.parse import urlparse

from .analytics import funnel, source_breakdown, evidence_breakdown, denominator_note, lane_breakdown
from .digest import (REASON_LABEL, SOURCE_LABEL, MARKET_LABEL, WEIGHT_LABEL,
                     appendix_note, empty_reason, _pay_strong, _judgment,
                     _why, _evidence_text, _market, _commercial_line, _lane, _state, _shown, _deferred,
                     STATUS_LABEL, group_by_event, event_summary_lines, event_status_note, _v5_sections,
                     _one_line, _action_title, _evidence_basis, _implication, _confidence,
                     _next_actions, _hypotheses, _risks, _watch_rows, _judgment_pool, _order_key,
                     _pool_key, READINESS_LABEL, readiness_of, readiness_reason,
                     _clock, _transcript_label, decision_implication, _decision_label, _capability_fit, _stop_condition,
                     _next_step, _risk_rows, _verification_rows, _readiness_counts, _validation_rows,
                     VALIDATION_KIND_LABEL, VALIDATION_RESULT_LABEL,
                     intelligence_headline, intelligence_note, long_term_themes, INTEL_LEAD_LINES)
from .evidence import STATE_LABEL, STATE_MEANING, EVIDENCE_STATES
from .intelligence_lines import INTELLIGENCE_LINE_LABEL, summarize
from .lanes import LANE_LABEL, LANE_PROMISE
from .publication import disclosure, headline_notice
from . import display

INK = '#111827'; INK2 = '#374151'; MUTED = '#6b7280'; RULE = '#e5e7eb'
ACCENT = '#b45309'; BRAND = '#d9730d'; WASH = '#fbf7f2'; PANEL = '#f9fafb'
FONT = ("-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,'Helvetica Neue',Arial,"
        "'PingFang SC','Microsoft YaHei',sans-serif")
MONO = "ui-monospace,SFMono-Regular,Menlo,Consolas,'Liberation Mono',monospace"

STYLE = f"""
:root{{--ink:{INK};--ink2:{INK2};--muted:{MUTED};--rule:{RULE};--accent:{ACCENT};--wash:{WASH};--panel:{PANEL}}}
*{{box-sizing:border-box}}
html{{-webkit-text-size-adjust:100%}}
body{{margin:0;background:#eef0f3;color:var(--ink);font-family:{FONT};
 font-size:14px;line-height:1.7;-webkit-font-smoothing:antialiased}}
a{{color:var(--accent);text-decoration:none;border-bottom:1px solid rgba(180,83,9,.35)}}
.sheet{{max-width:880px;margin:0 auto;background:#fff;padding:0 0 64px}}
.cover{{background:var(--ink);color:#fff;padding:56px 56px 40px;margin-bottom:8px}}
.cover .brand{{font-size:10.5px;letter-spacing:.34em;color:#f0b27a;font-weight:700}}
.cover h1{{margin:16px 0 6px;font-size:38px;line-height:1.15;font-weight:800;letter-spacing:-.02em}}
.cover .sub{{color:#c7ccd4;font-size:13.5px;margin-bottom:34px}}
.cover .rule{{height:3px;background:{BRAND};width:64px;margin:26px 0 22px}}
.meta{{display:grid;grid-template-columns:repeat(4,1fr);gap:18px 24px;margin-top:6px}}
.meta .k{{font-size:9.5px;letter-spacing:.14em;color:#98a0ab;text-transform:uppercase}}
.meta .v{{font-size:13px;color:#fff;margin-top:3px;font-weight:600}}
.kpi{{display:grid;grid-template-columns:repeat(4,1fr);gap:0;background:var(--ink);color:#fff;
 border-top:1px solid #2a303a;padding:22px 56px 26px}}
.kpi .cell{{padding-right:18px;border-right:1px solid #2a303a}}
.kpi .cell:last-child{{border-right:0}}
.kpi .n{{font-size:30px;font-weight:800;line-height:1.05;letter-spacing:-.02em}}
.kpi .l{{font-size:10px;letter-spacing:.12em;color:#98a0ab;text-transform:uppercase;margin-top:6px}}
.wrap{{padding:0 56px}}
section{{margin-top:38px;page-break-inside:auto}}
h2{{display:flex;align-items:baseline;gap:12px;font-size:18px;font-weight:800;letter-spacing:-.01em;
 margin:0 0 14px;padding-bottom:8px;border-bottom:1px solid var(--rule)}}
h2 .num{{font-family:{MONO};font-size:11px;font-weight:700;color:var(--accent);letter-spacing:.08em}}
h2 .en{{margin-left:auto;font-size:10.5px;font-weight:600;color:var(--muted);letter-spacing:.12em;
 text-transform:uppercase}}
.governing{{font-size:21px;line-height:1.5;font-weight:700;margin:0 0 16px;
 border-left:3px solid {BRAND};padding-left:18px}}
.note{{background:var(--wash);border:1px solid #f0e3d3;padding:14px 16px;font-size:13px;
 line-height:1.8;color:#4a3b2a;margin:0}}
.kj{{border-top:1px solid var(--rule)}}
.kj .item{{padding:16px 0;border-bottom:1px solid var(--rule);page-break-inside:avoid}}
.kj .tag{{font-family:{MONO};font-size:10.5px;font-weight:700;color:var(--accent);letter-spacing:.1em}}
.kj h3{{font-size:15.5px;line-height:1.55;margin:5px 0 10px;font-weight:700}}
.kv{{display:grid;grid-template-columns:64px 1fr;gap:4px 14px;font-size:12.5px;line-height:1.65}}
.kv dt{{color:var(--muted);font-weight:600}}
.kv dd{{margin:0;color:var(--ink2)}}
.ol{{list-style:none;margin:0;padding:0;counter-reset:a}}
.ol li{{counter-increment:a;display:grid;grid-template-columns:26px 1fr;gap:10px;
 padding:12px 0;border-bottom:1px solid var(--rule);page-break-inside:avoid}}
.ol li:before{{content:counter(a);font-family:{MONO};font-size:12px;font-weight:700;color:var(--accent)}}
.ol .step{{font-size:13.5px;line-height:1.6}}
.ol .done{{font-size:12px;color:var(--muted);line-height:1.65;margin-top:4px}}
.hy{{background:var(--panel);border:1px solid var(--rule);padding:6px 16px;margin:0}}
.hy .item{{padding:10px 0;border-bottom:1px solid var(--rule)}}
.hy .item:last-child{{border-bottom:0}}
.hy .tag{{font-family:{MONO};font-size:11px;font-weight:700;color:var(--accent)}}
.hy .t{{font-size:13px;line-height:1.65}}
.hy .m{{font-size:11.5px;color:var(--muted);margin-top:3px}}
ul.risk{{margin:0;padding-left:18px}}
ul.risk li{{font-size:13px;color:var(--ink2);line-height:1.75;margin:5px 0}}
table{{width:100%;border-collapse:collapse}}
th{{text-align:left;font-size:9.5px;letter-spacing:.12em;text-transform:uppercase;color:var(--muted);
 font-weight:700;padding:0 10px 8px 0;border-bottom:1px solid var(--rule)}}
td{{font-size:12.5px;line-height:1.6;color:var(--ink2);padding:9px 10px 9px 0;
 border-bottom:1px solid var(--rule);vertical-align:top}}
td.mono{{font-family:{MONO};white-space:nowrap;color:var(--ink)}}
.card{{border:1px solid var(--rule);padding:16px 18px;margin-bottom:14px;page-break-inside:avoid}}
.card h4{{margin:0 0 2px;font-size:14px;line-height:1.55;font-weight:700}}
.card .meta-line{{font-size:11px;color:var(--muted);margin-bottom:10px}}
.card .score{{font-family:{MONO};color:var(--accent);font-weight:700;margin-right:6px}}
.chart{{margin:18px 0 0;page-break-inside:avoid}}
.chart .t{{font-size:10.5px;letter-spacing:.12em;text-transform:uppercase;color:var(--muted);
 font-weight:700;margin-bottom:8px}}
.muted{{color:var(--muted);font-size:12px;line-height:1.7}}
.panel{{background:var(--panel);border:1px solid var(--rule);padding:14px 16px;font-size:12.5px;
 line-height:1.75;color:var(--ink2)}}
.warn{{background:#fff7ed;border:1px solid #fdba74;color:#7c2d12;padding:12px 14px;font-size:12.5px;line-height:1.75}}
.foot{{margin-top:36px;padding-top:14px;border-top:1px solid var(--rule);font-size:11px;color:var(--muted);line-height:1.7}}
@media (max-width:720px){{
 .sheet{{padding-bottom:40px}} .cover{{padding:34px 20px 26px}} .cover h1{{font-size:28px}}
 .meta{{grid-template-columns:repeat(2,1fr)}} .kpi{{grid-template-columns:repeat(2,1fr);gap:16px;padding:18px 20px}}
 .kpi .cell{{border-right:0}} .wrap{{padding:0 20px}} .governing{{font-size:18px}}
 .kv{{grid-template-columns:56px 1fr}}
}}
@media print{{
 @page{{size:A4;margin:14mm}}
 body{{background:#fff;font-size:10.5pt}}
 .sheet{{max-width:none;padding-bottom:0}}
 .cover{{page-break-after:always;margin-bottom:0}}
 .kpi{{padding:16px 0 0;background:#fff;color:var(--ink);border-top:2px solid var(--ink)}}
 .kpi .l{{color:var(--muted)}} .kpi .cell{{border-right:1px solid var(--rule)}}
 .meta .v,.cover h1,.cover .sub{{color:var(--ink)}} .cover{{background:#fff;color:var(--ink);padding:0 0 24px}}
 .cover .brand{{color:var(--accent)}}
 section{{margin-top:22px}} h2{{page-break-after:avoid}} .card,.kj .item,.ol li{{page-break-inside:avoid}}
}}
"""


def _e(value):
    return escape(str(value if value is not None else ''), quote=True)


def _safe_href(value):
    """Only render secure web links from untrusted source metadata."""
    raw = str(value or '').strip()
    try:
        parsed = urlparse(raw)
        if parsed.scheme.lower() != 'https' or not parsed.hostname or parsed.username or parsed.password:
            return ''
        return _e(raw)
    except ValueError:
        return ''


def _section(n, title, en=''):
    return (f'<section><h2><span class="num">{n:02d}</span><span>{_e(title)}</span>'
            + (f'<span class="en">{_e(en)}</span>' if en else '')
            + '</h2>')


def _kv(k, v):
    return f'<dt>{_e(k)}</dt><dd>{v}</dd>'


def _chart_block(title, rows, color_note=''):
    if not rows:
        return ''
    bars = _svg_bars(rows)
    note = f'<div class="muted" style="margin-top:4px;">{_e(color_note)}</div>' if color_note else ''
    return f'<div class="chart"><div class="t">{_e(title)}</div>{bars}{note}</div>'


def _label_width(text, font_size=11):
    """Rough rendered width: CJK glyphs are ~1em wide, Latin/digits roughly half that."""
    return sum(font_size if ord(ch) > 0x2e7f else font_size * 0.56 for ch in text)


def _fit_label(text, max_width=140, font_size=11):
    """Only truncate when the label genuinely cannot fit the column before the bar starts.

    A fixed character count cut known category labels mid-word ("客户痛点与商业机" instead of
    "客户痛点与商业机会") even though they fit; measure width instead so short labels survive whole.
    """
    if _label_width(text, font_size) <= max_width:
        return text
    out = ''
    for ch in text:
        if _label_width(out + ch + '…', font_size) > max_width:
            break
        out += ch
    return out + '…'


def _svg_bars(rows):
    """Horizontal bars, sized to the largest value, labelled with their count."""
    rows = [(str(r[0]), int(r[1]), str(r[2]) if len(r) > 2 else '') for r in rows]
    top = max([value for _, value, _ in rows] or [1]) or 1
    height = 26 * len(rows) + 8
    out = [f'<svg role="img" viewBox="0 0 640 {height}" width="100%" height="{height}" '
           f'style="display:block;max-width:640px;">']
    for i, (label, value, note) in enumerate(rows):
        y = 8 + i * 26
        width = max(2.0, 420.0 * value / top)
        out.append(f'<text x="0" y="{y + 13}" font-size="11" fill="{INK2}" font-family="{FONT}">{_e(_fit_label(label))}</text>')
        out.append(f'<rect x="150" y="{y + 3}" width="{width:.1f}" height="14" rx="2" fill="{BRAND}" opacity="0.85"/>')
        suffix = f'  {note}' if note else ''
        out.append(f'<text x="{150 + width + 8:.1f}" y="{y + 14}" font-size="11" fill="{MUTED}" '
                   f'font-family="{MONO}">{value}{_e(suffix)}</text>')
    out.append('</svg>')
    return ''.join(out)


def _quote_rows(ev):
    """Unlocated quotations get their own row and their own label, never 事实."""
    verified = [e for e in ev if e.get('field') != 'unlocated']
    unverified = [e for e in ev if e.get('field') == 'unlocated']
    fmt = lambda e: _e(f"[{e.get('id')}] {e.get('quote', '')}" if e.get('id') else e.get('quote', ''))
    rows = _kv('事实（可在原文定位）', ('；'.join(fmt(e) for e in verified) if verified else '无可定位引文'))
    if unverified:
        rows += _kv('未核实引文', _e('；'.join(fmt(e) for e in unverified)) + '（原文中未找到，不作为事实）')
    return rows


def _estimate_row(x):
    if x.get('content_basis_estimate') == 'full_text' and x.get('evidence_basis') != 'full_text':
        return _kv('内容完整性估计',
                   '这段文本看起来是全文；只有把该来源复核为 content_access_level=full_text，才能按 E2 计。')
    return ''


def _finding(x):
    """Appendix card: everything needed to trace the judgment back to the source."""
    a = x.get('analysis', {}); cls = x.get('classification', {}); lane = _lane(x)
    ev = x.get('evidence') or []
    href = _safe_href(x.get('url', ''))
    link = (f'<a href="{href}" rel="noopener noreferrer">打开原文 ↗</a>' if href else '原文链接不可用')
    rows = (_kv('通道', f'{_e(lane)} · {_e(LANE_LABEL[lane])}')
            + _kv('证据', f'{_e(_evidence_text(x))} · 来源质量 {_e(SOURCE_LABEL.get(cls.get("source_quality"), cls.get("source_quality", "")))}'))
    if a.get('schema_version') == 5:
        body = '<div style="white-space:pre-wrap;font-size:12px;line-height:1.7;">' + \
               '<br>'.join(_e(line.strip()) for line in _v5_sections(x, (x.get('event') or {}).get('evidence_status'))) + '</div>'
        rows += (_kv('事实与推断', body)
                 + _kv('商业评估' if lane != 'C' else '技术评估', _e(_commercial_line(x).strip()))
                 + _kv('来源', f'{_e(x.get("source_name", "Unknown"))} · {link}'))
    else:
        rows += (_kv('初判', _e(_judgment(a)))
                 + _quote_rows(ev) + _estimate_row(x)
                 + _kv('商业评估' if lane != 'C' else '技术评估', _e(_commercial_line(x).strip()))
                 + _kv('关键未知', _e('；'.join(a.get('uncertainties', [])) or '未填写'))
                 + _kv('下一步观察', _e(a.get('suggested_next_step', '人工复核')))
                 + _kv('来源', f'{_e(x.get("source_name", "Unknown"))} · {link}'))
    yt = x.get('youtube') or {}
    if yt:
        rows += _kv('YouTube', f"{_e(yt.get('channel', ''))} · 字幕 {_e(_transcript_label(yt.get('transcript_kind')))}"
                               f" · 节选 {_e(_clock(yt.get('excerpt_start')))}–{_e(_clock(yt.get('excerpt_end')))}"
                               ' · 全文字幕已存档')
    disc = x.get('discovery') or {}
    if disc:
        rows += _kv('公开检索', f"{_e(disc.get('provider', ''))} · {_e(disc.get('query_id', ''))}"
                               f" · 出版方 {_e(disc.get('publisher', ''))} · 页面 {_e(disc.get('page_status', 'not_attempted'))}")
    priority = x.get('editorial_priority', '—')
    return (f'<article class="card">'
            f'<h4><span class="score">{_e(x.get("score", 0))}</span>{_e(x.get("title", ""))}</h4>'
            f'<div class="meta-line">初筛 {_e(x.get("score", 0))}/100 · 优先级 {_e(priority)} · '
            f'信号 {_e(x.get("signal_score", x.get("score", 0)))}/100 · 证据 {_e(x.get("evidence_score", 0))}/100 · '
            f'{_e(_evidence_text(x))}</div>'
            f'<dl class="kv">{rows}</dl></article>')


def _kj_block(items):
    ranked = _judgment_pool(items)[:4]
    if not ranked:
        visible = sorted(_shown(items), key=_pool_key)
        body = ''.join(f'<div class="item"><div class="t">{_e(_one_line(_action_title(x), 70))}</div>'
                       f'<div class="m">{_e(readiness_reason(x))}</div></div>'
                       for x in visible[:3])
        return ('<p class="panel">本期没有达到验证级的判断：没有一条同时具备商业信号、可定位证据和可执行路径。'
                '以下为观察级线索，仅用于监测，不构成建议。</p>'
                + (f'<div class="hy">{body}</div>' if body else ''))
    out = []
    for i, x in enumerate(ranked, 1):
        summary = _one_line((x.get('analysis') or {}).get('summary_zh') or x.get('title', ''), 160)
        implication = _implication(x)
        step, done = _next_step(x)
        fit = _capability_fit(x)
        rows = (_kv('判断', _e(summary)) + _kv('依据', _e(_evidence_basis(x)))
                + _kv('就绪度', _e(readiness_reason(x)))
                + (_kv('业务含义', _e(implication)) if implication else '')
                + _kv('影响（so what）', _e(decision_implication(x)))
                + _kv('决策建议', _e(_decision_label(x)))
                + (_kv('时效性', _e(str((x.get('analysis') or {}).get('why_now') or '').strip()))
                   if str((x.get('analysis') or {}).get('why_now') or '').strip().lower()
                   not in {'', 'unknown', 'none', 'n/a', '无', '未知'} else '')
                + (_kv('能力匹配', _e(fit)) if fit else '')
                + _kv('停止条件', _e(_stop_condition(x)))
                + (_kv('下一步', _e(step) + (f'（完成标准：{_e(done)}）' if done else '')) if step else '')
                + _kv('置信度', _e(_confidence(x))))
        out.append(f'<div class="item"><div class="tag">KJ{i} · {_e(READINESS_LABEL[readiness_of(x)])}</div>'
                   f'<h3>{_e(_action_title(x))}</h3><dl class="kv">{rows}</dl></div>')
    counts = _readiness_counts(items)
    rest = len(_shown(items)) - len(ranked)
    extra = max(0, counts['validation'] - len(ranked))
    if rest > 0 and extra:
        tail_text = (f'另有 {rest} 条未进入判断层（验证级 {extra} 条受条数上限、'
                     f'观察级 {counts["monitor"]} 条），保留在附录 A 供追溯。')
    elif rest > 0:
        tail_text = f'另有 {counts["monitor"]} 条观察级条目未进入判断层，保留在附录 A 供追溯。'
    else:
        tail_text = ''
    tail = f'<p class="muted" style="margin-top:12px;">{_e(tail_text)}</p>' if tail_text else ''
    return f'<div class="kj">{"".join(out)}</div>{tail}'


def _actions_block(items):
    rows = _next_actions(items)
    counts = _readiness_counts(items)
    if counts['decision']:
        options = ('<li><strong>A. 进入决策（建议）：</strong>对决策级信号作投入/不投入判断，并确认预算归属与采购时点。</li>'
                   '<li><strong>B. 仅验证：</strong>先补齐独立来源与验收标准。</li>'
                   '<li><strong>C. 维持监测：</strong>不投入。</li>')
    elif counts['validation']:
        label = (f'{counts["validation"]} 条验证级候选进入限时验证（2 周）'
                 if counts['validation'] == 1 else f'{counts["validation"]} 条验证级候选各限时 2 周')
        options = (f'<li><strong>A. 批准验证（建议）：</strong>{_e(label)}，先确认付费意愿与独立来源。</li>'
                   '<li><strong>B. 仅监测：</strong>不投入，等待下一期。</li>'
                   '<li><strong>C. 放弃本期候选。</strong></li>')
    else:
        options = ('<li><strong>A. 维持监测（建议）：</strong>本期没有验证级候选。</li>'
                   '<li><strong>B. 扩大来源或提高抓取量，等待下一期。</strong></li>')
    out = ['<div class="panel" style="margin-bottom:16px;"><strong>决策选项</strong><ul class="risk" style="margin-top:6px;">'
           + options + '</ul></div>']
    if rows:
        out.append('<ol class="ol">')
        for step, done, basis, when, owner in rows:
            out.append(f'<li><div><div class="step">{_e(step)}</div>'
                       f'<div class="done">完成标准：{_e(done)} · 建议时限：{_e(when)} · '
                       f'负责人：{_e(owner)} · 依据：{_e(basis)}</div></div></li>')
        out.append('</ol>')
    else:
        out.append('<p class="panel">本期没有达到可执行程度的条目；维持监测，不启动新动作。</p>')
    ledger = _verification_rows(items)
    if ledger:
        body = ''.join('<tr>' + ''.join(f'<td>{_e(cell)}</td>' for cell in row) + '</tr>' for row in ledger)
        out.append('<p class="muted" style="margin:20px 0 8px;"><strong>验证台账</strong>'
                   '（就绪度 / 已量化 / 关键缺口 / 关闭方式 / 停止条件）</p>'
                   '<table><thead><tr><th>候选</th><th>就绪度</th><th>已量化</th><th>关键缺口</th>'
                   '<th>关闭方式</th><th>停止条件</th></tr></thead>'
                   f'<tbody>{body}</tbody></table>'
                   '<p class="muted" style="margin-top:8px;">注：已量化指文中出现的数字（技术/运营事实），'
                   '不是市场规模或收入预测；商业量化缺口见“关键缺口”。</p>')
    validation = _validation_rows(items)
    if validation:
        body = ''.join('<tr>' + ''.join(f'<td>{_e(cell)}</td>' for cell in row) + '</tr>' for row in validation)
        out.append('<p class="muted" style="margin:20px 0 8px;"><strong>验证记录</strong>'
                   '（最近；访谈/定价/买方/决策）</p>'
                   '<table><thead><tr><th>候选</th><th>类型</th><th>结果</th><th>说明</th>'
                   f'<th>记录时间</th></tr></thead><tbody>{body}</tbody></table>')
    return ''.join(out)


def _hypotheses_block(items):
    rows = _hypotheses(items)
    note = ('<p class="muted" style="margin:0 0 10px;">以下是分析给出、但尚未被证据支持的推断。'
            '不作为结论使用。</p>')
    if not rows:
        return note + '<p class="panel">无。</p>'
    body = ''.join(
        f'<div class="item"><span class="tag">H{i}</span> <span class="t">{_e(text)}</span>'
        f'<div class="m">依据 {_e(basis)} · 置信度 {_e(conf)} · 出自《{_e(title)}》</div></div>'
        for i, (text, basis, conf, title) in enumerate(rows, 1))
    return note + f'<div class="hy">{body}</div>'


def _risks_block(items):
    rows = _risk_rows(items)
    body = ''.join(f'<tr><td>{_e(risk)}</td><td>{_e(trigger)}</td><td>{_e(impact)}</td><td>{_e(response)}</td></tr>'
                   for risk, trigger, impact, response in rows)
    return ('<table><thead><tr><th>风险</th><th>触发条件</th><th>影响</th><th>应对</th></tr></thead>'
            f'<tbody>{body}</tbody></table>')


def _watchlist_block(items):
    rows = _watch_rows(items)
    if not rows:
        return '<p class="panel">本期没有需要单独设触发条件的观察项。</p>'
    body = ''.join(f'<tr><td>{_e(topic)}</td><td>{_e(trigger)}</td><td class="mono">{_e(score)}</td></tr>'
                   for topic, trigger, score in rows)
    return ('<table><thead><tr><th>主题</th><th>触发条件</th><th>当前评分</th></tr></thead>'
            f'<tbody>{body}</tbody></table>')


def _rules_html(stats):
    weights = stats.get('lane_weights') or {}
    if not weights:
        thresholds = stats.get('thresholds') or {}
        return (f'阈值 优先 {_e(thresholds.get("priority", "—"))} / 观察 {_e(thresholds.get("watch", "—"))}。'
                '初筛分数只表示相对优先级。')
    parts = []
    for lane in sorted(weights):
        items = ' · '.join(f'{_e(WEIGHT_LABEL.get(k, k))} {_e(v)}' for k, v in weights[lane].items())
        thresholds = (stats.get('lane_thresholds') or {}).get(lane) or {}
        gate = (f'（优先 {_e(thresholds.get("priority", "—"))} / 观察 {_e(thresholds.get("watch", "—"))}）'
                if thresholds else '')
        parts.append(f'{_e(lane)} 通道 {items}{gate}')
    return '；'.join(parts) + '。初筛分数只表示相对优先级，不同通道之间不可直接比较。'


def _audit_html(stats):
    issues = stats.get('source_issues') or []
    if not issues:
        return '本轮没有登记层面的阻塞问题。'
    rows = [f"[{i.get('severity', 'info')}] {i.get('source_id', '')} · {i.get('code', '')}：{i.get('message', '')}"
            for i in issues[:12]]
    return '<br>'.join(_e(r) for r in rows)


def _watch_block(watch):
    """Weak signals: kept in the library, never in the reading area."""
    limit = int(watch.get('limit') or 8)
    total = (int((watch.get('opportunities') or {}).get('count') or 0)
             + int((watch.get('numeric_without_claims') or {}).get('count') or 0)
             + int((watch.get('candidate_links') or {}).get('count') or 0))
    if total == 0 and not watch.get('cap_unprocessed'):
        return '<p class="muted">本轮没有降级信号。</p>'
    out = ['<p class="muted" style="margin:0 0 10px;">口径：这些条目保留在库中并参与追溯，'
           '不进入主阅读区；弱信号不等于事实，也不计入发布门禁。</p>']

    def group(title, count, items, line):
        shown = items[:limit]
        rows = ''.join(line(i) for i in shown) or '<div>无。</div>'
        more = (f'<div class="muted" style="margin-top:4px;">另有 {count - len(shown)} 条，见归档 JSON。</div>'
                if count > len(shown) else '')
        return (f'<div style="margin-top:12px;"><div style="font-size:12.5px;font-weight:700;">'
                f'{_e(title)}：{count}</div><div class="muted">{rows}</div>{more}</div>')

    opps = watch.get('opportunities') or {}
    records = int(opps.get('records') or opps.get('count') or 0)
    titles = int(opps.get('count') or 0)
    note = f'（原始 {records} 条记录，同一文章重分析会生成多条）' if records > titles else ''
    out.append(group('低置信 Opportunity' + note + '（仅 signal_detected，未经问题/买方/付费验证）',
                     titles, opps.get('items') or [],
                     lambda i: f'<div>[{_e(display.label(i.get("tier"), i.get("reason")))}] {_e(i.get("title"))}'
                               f' · confidence {float(i.get("confidence") or 0):.2f} · 追溯链接 {i.get("links")}'
                               + (f' · 同标题 {(i.get("duplicates") or 0) + 1} 条' if i.get("duplicates") else '')
                               + '</div>'))
    nums = watch.get('numeric_without_claims') or {}
    out.append(group('有数字但未形成可核验主张', int(nums.get('count') or 0), nums.get('items') or [],
                     lambda i: f'<div>[{_e(display.label(i.get("tier"), i.get("reason")))}] {_e(i.get("title"))}'
                               f'（数字候选 {i.get("candidates")} 个）</div>'))
    links = watch.get('candidate_links') or {}
    out.append(group('可能相关事件（未确认合并，不作为同一事件）', int(links.get('count') or 0),
                     links.get('items') or [],
                     lambda i: f'<div>[{_e(display.label(i.get("tier"), i.get("reason")))}] {_e(i.get("left"))} ↔ {_e(i.get("right"))}'
                               f'（依据 {_e(i.get("basis"))} · {float(i.get("confidence") or 0):.2f}）</div>'))
    cap = int(watch.get('cap_unprocessed') or 0)
    if cap:
        out.append(f'<div class="muted" style="margin-top:12px;">N0–N5 本轮上限外：{cap} 篇已分析文章未进入'
                   '主张提取，下一轮继续（不是丢弃）。</div>')
    return ''.join(out)


EMAIL_FONT = "Arial,'Helvetica Neue',Helvetica,'PingFang SC','Microsoft YaHei',sans-serif"

# Plain-language wording for the mailed edition only. The full/local edition keeps the technical
# consulting vocabulary (E1/E2 codes, 就绪度, 口径) locked by the text-version tests; the email
# describes the same grades in everyday words. Same semantics, presentation layer only.
_EM_STATE = {
    'none': 'E0 · 无引文',
    'title_only': 'E0 · 仅标题',
    'unlocated_quotes': 'E0 · 引文未定位',
    'rss_excerpt_only': 'E1 · 摘要已定位出处',
    'full_text_verified': 'E2 · 正文引文已定位',
    'primary_source_located': 'E2 · 一手原文已核对',
    'multi_source_coverage': 'E2 · 多来源覆盖',
}
_EM_EVIDENCE_BY_LABEL = {STATE_LABEL[k]: v for k, v in _EM_STATE.items()}
_EM_LINE = dict(INTELLIGENCE_LINE_LABEL)
_EM_LINE['(undeclared)'] = '未分类'
# Consulting-edition palette: institutional navy + gold rule, deep-blue accent.
EM_NAVY = '#13233f'; EM_GOLD = '#c8a24a'; EM_ACCENT = '#1f4e79'; EM_WASH = '#f6f8fb'


def _em_line_label(key):
    return _EM_LINE.get(str(key), str(key))


def _em_small(lines):
    """A block of secondary small print: methodology that supports, not leads, the brief."""
    body = '<br>'.join(_e(l) for l in lines if l)
    return (f'<div style="font-size:12px;color:{MUTED};line-height:1.9;margin-top:8px;">{body}</div>')


def _em_table(rows, headers=None):
    """A plain table with inline styles only — the one layout primitive every mail client trusts.

    Cells wrap naturally, so nothing here needs the character-count truncation the SVG charts
    and the fixed-width text digest rely on.
    """
    out = ['<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="border-collapse:collapse;">']
    if headers:
        out.append('<tr>' + ''.join(
            f'<th align="left" style="text-align:left;font-size:11px;color:{MUTED};font-weight:700;'
            f'padding:0 10px 6px 0;border-bottom:1px solid {RULE};">{_e(h)}</th>' for h in headers) + '</tr>')
    for row in rows:
        out.append('<tr>' + ''.join(
            f'<td valign="top" style="font-size:13px;line-height:1.6;color:{INK2};padding:8px 10px 8px 0;'
            f'border-bottom:1px solid {RULE};">{_e(cell)}</td>' for cell in row) + '</tr>')
    out.append('</table>')
    return ''.join(out)


def _em_chart(title, rows, note=''):
    if not rows:
        return ''
    body = _em_table([(str(r[0]), str(r[1]), str(r[2]) if len(r) > 2 else '') for r in rows])
    note_html = f'<div style="font-size:12px;color:{MUTED};margin-top:4px;">{_e(note)}</div>' if note else ''
    return (f'<div style="margin:16px 0 0;">'
            f'<div style="font-size:11px;font-weight:700;color:{MUTED};letter-spacing:.06em;margin-bottom:6px;">{_e(title)}</div>'
            f'{body}{note_html}</div>')


def _em_panel(text_html, background=PANEL, border=RULE, color=INK2):
    return (f'<div style="background:{background};border:1px solid {border};padding:12px 14px;'
            f'font-size:13px;line-height:1.75;color:{color};">{text_html}</div>')


def _render_html_email(items, stats, date_label):
    """The mailed edition: inline styles and real tables only, no CSS grid/flex and no SVG.

    Most mail clients (163/QQ webmail, Outlook, Gmail) strip `<style>` blocks, ignore CSS
    grid/flex, and drop `<svg>` entirely — the consulting-sheet layout above renders as
    unlabeled, run-together text there. This edition keeps the same content and section order
    but rebuilds every layout primitive as a table with inline styles so it survives delivery.
    """
    counts = stats.get('counts', {})
    strong = sum(1 for x in items if _pay_strong(x))
    shown = _shown(items)
    fetched = stats.get('fetched', stats.get('article_count', 0))
    analyzed = stats.get('analyzed', stats.get('analyzed_count', 0))
    skipped = stats.get('skipped', 0)
    coverage = stats.get('coverage')

    def section(n, title, en=''):
        en_html = f'<span style="font-size:11px;color:{MUTED};font-weight:400;">　{_e(en)}</span>' if en else ''
        return (f'<div style="margin:34px 0 14px;padding-bottom:8px;border-bottom:2px solid {EM_NAVY};">'
                f'<span style="font-family:Consolas,monospace;font-size:12px;font-weight:700;color:{EM_ACCENT};margin-right:10px;">{n:02d}</span>'
                f'<span style="font-size:18px;font-weight:800;color:{INK};">{_e(title)}</span>{en_html}</div>')

    parts = [
        f'<div style="background:{EM_NAVY};padding:34px 30px 24px;">'
        f'<div style="font-size:11px;letter-spacing:.32em;color:{EM_GOLD};font-weight:700;">OPPORTUNITY RADAR · INTELLIGENCE BRIEF</div>'
        f'<div style="font-size:30px;font-weight:800;color:#ffffff;margin:12px 0 6px;letter-spacing:-.01em;">个人情报简报</div>'
        f'<div style="font-size:13px;color:#aeb9cc;">政策 · 媒体 · 市场 · 长线关注 ｜ {_e(date_label)}</div>'
        f'<div style="height:3px;width:64px;background:{EM_GOLD};margin:20px 0 18px;"></div>'
        f'</div>',
    ]
    meta_rows = [('报告编号', f'OR-{date_label.replace("-", "")}'),
                 ('数据基础', f'获取 {fetched} · 分析 {analyzed}'),
                 ('分析覆盖率', '—' if coverage is None else f'{coverage:.0%}'),
                 ('模型 / 规则', f'{stats.get("model") or "未记录"} · v{stats.get("prompt_version") or "?"} / {stats.get("rules_version", "v2")}')]
    meta_td = [f'<td width="50%" style="padding:0 30px 12px 30px;">'
               f'<div style="font-size:10px;color:#8593a8;letter-spacing:.1em;">{_e(k)}</div>'
               f'<div style="font-size:12.5px;color:#ffffff;margin-top:3px;font-weight:600;">{_e(v)}</div></td>'
               for k, v in meta_rows]
    parts.append('<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background:#1f2430;">'
                 + ''.join('<tr>' + ''.join(meta_td[i:i + 2]) + '</tr>' for i in (0, 2)) + '</table>')
    parts.append('<div style="padding:0 30px;">')

    if stats.get('sample_mode'):
        parts.append(f'<div style="background:#fff7ed;border:1px solid #fdba74;color:#7c2d12;padding:12px 14px;'
                     f'font-size:13px;line-height:1.75;margin-top:20px;"><strong>离线演示数据：</strong>'
                     '以下内容仅用于展示报告结构，不代表真实来源、用户需求或商业机会。</div>')

    parts.append(section(1, '执行摘要', 'EXECUTIVE SUMMARY'))
    parts.append(_intel_lead_block(items, stats))

    parts.append(section(2, '情报整合与长线关注', 'INTEGRATION & LONG-TERM WATCH'))
    parts.append(f'<div style="font-size:12px;color:{MUTED};margin:0 0 6px;">按情报主线分组。每条为"断言 → 意味着什么 → '
                 '为什么现在 → 证据与边界 → 建议动作 → 停止条件"的完整判断；未核实不作为投入依据。</div>')
    parts.append(_integration_block(items))

    parts.append(section(3, '证据与方法', 'BASIS OF PREPARATION'))
    disclosed = disclosure(stats)
    if disclosed:
        parts.append(f'<div style="background:#fff7ed;border:1px solid #fdba74;color:#7c2d12;padding:12px 14px;'
                     f'font-size:12.5px;line-height:1.75;margin-top:14px;"><strong>运行完整性：</strong>{_e(disclosed)}</div>')
    coverage_txt = '—' if coverage is None else f'{coverage:.0%}'
    readiness = _readiness_counts(items)
    markets = Counter(_market(x) for x in shown)
    small = [f'数据基础：获取 {fetched} 篇 · 新增分析 {analyzed} 篇'
             + (f' · 已有结果跳过 {skipped} 篇' if skipped else '')
             + f' · 入选 {len(shown)} 条 · 明确付费证据 {strong} 条 · 分析覆盖率 {coverage_txt}。',
             '证据分层：E0 仅标题/无引文 · E1 摘要已定位出处 · E2 正文或一手原文已核对；引文可定位不等于事实已独立证实。',
             f'就绪度门：决策级 {readiness["decision"]} · 验证级 {readiness["validation"]} · 观察级 {readiness["monitor"]}。'
             '决策级须明确预算＋E2＋可定位事实＋买方确认或多来源；观察级不进入判断层。',
             '来源独立性：' + (' · '.join(f'{MARKET_LABEL.get(k, k)} {v}' for k, v in markets.items()) or '无')
             + '；单一来源不等于独立佐证，官方口径须与独立媒体/市场反应对照。']
    line_rows = summarize(items)
    if line_rows:
        small.append('主题分类：' + ' · '.join(f'{_em_line_label(k)} {v}' for k, v in line_rows) + '。')
    lanes = lane_breakdown(items)
    if lanes:
        small.append('通道分布：' + ' · '.join(f'{LANE_LABEL[r["lane"]]} {r["items"]}（入选 {r["shown"]}）' for r in lanes) + '。')
    small.append('局限：本期未做竞品/替代方案对标、市场规模与财务测算；这些是投入决策前必须补齐的外部数据。')
    small.append(f'版本：模型 {_e(stats.get("model") or "未记录")} · 提示词 v{_e(stats.get("prompt_version") or "未记录")}'
                 f'（{_e(stats.get("prompt_hash") or "hash未记录")}）· 规则 {_e(stats.get("rules_version", "v2"))}。同输入同输出，记录可追溯。')
    yt_stats = stats.get('youtube') or {}
    if yt_stats:
        small.append(f'YouTube 字幕：候选 {yt_stats.get("candidates", 0)} · 选取 {yt_stats.get("selected", 0)}'
                     f' · 抓取 {yt_stats.get("fetched", 0)} · 分析 {yt_stats.get("analyzed", 0)}；未核对讲话人，按 E1 上限处理。')
    disc_stats = stats.get('discovery') or {}
    if disc_stats:
        providers = '，'.join(f'{k} {v}' for k, v in (disc_stats.get('providers') or {}).items()) or '无'
        small.append(f'公开检索：查询 {disc_stats.get("queries", 0)} · 候选 {disc_stats.get("candidates", 0)}'
                     f' · 入选 {disc_stats.get("selected", 0)} · 来源 {providers}；只用公开 RSS/API 与 robots 允许的页面。')
    parts.append(_em_small(small))

    parts.append(section(4, '附录 · 本地存档', 'Appendix archived'))
    parts.append(_em_panel(_e(appendix_note(items, stats))))

    parts.append(f'<div style="margin-top:32px;padding-top:14px;border-top:1px solid {RULE};font-size:11px;'
                 f'color:{MUTED};line-height:1.7;">免责声明：本报告为自动化初筛，不构成商业、法律或投资结论。'
                 '营收、利润、市场规模和法律许可等主张必须核对原始来源及独立证据。</div>')
    parts.append('</div>')

    body_html = ''.join(parts)
    return ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{_e("Opportunity Radar · 个人情报简报 · " + date_label)}</title></head>'
            f'<body style="margin:0;padding:0;background:#eef0f3;font-family:{EMAIL_FONT};">'
            '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background:#eef0f3;">'
            '<tr><td align="center" style="padding:16px 8px;">'
            '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="width:100%;max-width:640px;background:#ffffff;">'
            f'<tr><td>{body_html}</td></tr>'
            '</table></td></tr></table></body></html>')


def _em_themes(items):
    """Long-term themes for the email, each event listed once (under its first mainline)."""
    seen = set()
    out = []
    for t in long_term_themes(items):
        key = t['url'] or t['title']
        if key in seen:
            continue
        seen.add(key)
        out.append(t)
    return out


def _em_numbered(items):
    """Deduped themes in card order, each tagged with a stable KJ number shared by summary and cards."""
    byline = {}
    for t in _em_themes(items):
        byline.setdefault(t['line'], []).append(t)
    ordered = []
    for line in INTEL_LEAD_LINES:
        ordered.extend(byline.get(line) or [])
    for i, t in enumerate(ordered, 1):
        t['kj'] = i
    return ordered


def _intel_lead_block(items, stats):
    """Consulting executive summary: decision-first governing message, key judgments, decision request."""
    readiness = _readiness_counts(items)
    shown = _shown(items)
    if stats.get('sample_mode'):
        gov = '本页仅展示报告结构与评分流程，不形成真实情报判断。'
        request = '样例不请求任何投入决策。'
    elif readiness['decision']:
        gov = (headline_notice(stats) + f'本期有 {readiness["decision"]} 条决策级机会、{readiness["validation"]} 条限时验证、'
               f'{readiness["monitor"]} 条观察；投入须先补齐独立来源与付费证据。')
        request = '决策级条目按"建议动作"核实后决策；验证级限时核实，观察级仅监测。'
    else:
        gov = (headline_notice(stats) + f'本期无决策级机会：{len(shown)} 条入选线索中 {readiness["validation"]} 条进入限时验证、'
               f'{readiness["monitor"]} 条维持观察；多为单一来源或厂商自述，未独立佐证。默认不投入，先核实再决策。')
        request = '本期不请求投入决策。验证级条目按"建议动作"限时核实，观察级仅监测；任何投入须先补齐独立来源、付费证据与外部对标。'
    out = [f'<div style="font-size:16px;line-height:1.6;font-weight:700;color:{INK};border-left:3px solid {EM_GOLD};'
           f'padding-left:14px;margin:0 0 14px;">{_e(gov)}</div>']
    kj = sorted((x for x in shown if readiness_of(x) in ('decision', 'validation')),
                key=lambda x: -x.get('score', 0))[:4]
    if kj:
        out.append(f'<div style="font-size:12px;font-weight:700;color:{MUTED};letter-spacing:.06em;margin:16px 0 8px;">本期关键判断</div>')
        for i, x in enumerate(kj, 1):
            out.append(f'<div style="padding:8px 0;border-bottom:1px solid {RULE};font-size:13.5px;line-height:1.6;color:{INK2};">'
                       f'<span style="font-family:Consolas,monospace;color:{EM_ACCENT};font-weight:700;margin-right:8px;">KJ{i}</span>'
                       f'{_e(_action_title(x))} <span style="color:{MUTED};font-size:11.5px;">[{READINESS_LABEL[readiness_of(x)]}]</span></div>')
    out.append(f'<div style="background:{EM_WASH};border:1px solid {RULE};padding:12px 14px;font-size:12.5px;line-height:1.75;'
               f'color:{INK2};margin-top:14px;"><strong>决策请求：</strong>{_e(request)}</div>')
    return ''.join(out)


def _integration_block(items):
    """Per-mainline consulting cards: assertion -> so what -> why now -> evidence -> action -> stop condition.

    Each event appears once (under its first mainline); KJ numbers match the executive summary.
    """
    ordered = _em_numbered(items)
    if not ordered:
        return _em_panel('本期没有形成可跟踪的政策/产业/市场主题；维持观察。')
    byline = {}
    for t in ordered:
        byline.setdefault(t['line'], []).append(t)
    out = []
    for line in INTEL_LEAD_LINES:
        group = byline.get(line) or []
        if not group:
            continue
        out.append(f'<div style="font-size:13px;font-weight:800;color:{EM_NAVY};margin:20px 0 4px;">'
                   f'【{_e(_em_line_label(line))}】</div>')
        for t in group:
            cross = '多来源对照' if len(t['angles']) >= 2 else '单一来源，待独立对照'
            evidence = _EM_EVIDENCE_BY_LABEL.get(t['evidence'], t['evidence'])
            evline = f'{evidence} · {MARKET_LABEL.get(t.get("market"), t.get("market", ""))}（{cross}） · {t["verified"]}'
            rows = [('意味着什么', t.get('so_what')), ('为什么现在', t.get('why_now')),
                    ('证据与边界', evline), ('建议动作', t.get('action')), ('停止条件', t.get('stop'))]
            kv = ''.join(f'<tr><td valign="top" width="86" style="font-size:12px;color:{MUTED};font-weight:700;'
                         f'padding:5px 12px 5px 0;white-space:nowrap;">{_e(k)}</td>'
                         f'<td valign="top" style="font-size:13px;color:{INK2};line-height:1.65;padding:5px 0;">{_e(v)}</td></tr>'
                         for k, v in rows if v)
            href = _safe_href(t['url'])
            link = (f' · <a href="{href}" style="color:{EM_ACCENT};text-decoration:none;font-weight:600;">打开原文</a>'
                    if href else '')
            summary = t.get('summary') or ''
            sum_html = (f'<div style="font-size:13px;color:{INK2};line-height:1.7;margin-bottom:8px;">{_e(summary)}</div>'
                        if summary else '')
            out.append(
                f'<div style="border:1px solid {RULE};border-top:3px solid {EM_ACCENT};padding:14px 16px;margin:12px 0;">'
                f'<div style="font-size:10.5px;font-family:Consolas,monospace;letter-spacing:.08em;color:{EM_ACCENT};font-weight:700;">'
                f'KJ{t["kj"]:02d} · {READINESS_LABEL[t["readiness"]]} · {_e(_em_line_label(line))}</div>'
                f'<div style="font-size:15px;font-weight:800;color:{INK};line-height:1.5;margin:6px 0;">{_e(t["title"])}</div>'
                f'{sum_html}'
                f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="border-collapse:collapse;">{kv}</table>'
                f'<div style="font-size:11.5px;color:{MUTED};margin-top:8px;">来源：{_e(t["source"])}{link}</div>'
                f'</div>')
    return ''.join(out)


def render_html(items, stats, date_label=None, include_appendix=True):
    date_label = date_label or datetime.now().astimezone().strftime('%Y-%m-%d')
    if not include_appendix:
        return _render_html_email(items, stats, date_label)
    counts = stats.get('counts', {})
    strong = sum(1 for x in items if _pay_strong(x))
    shown = _shown(items)
    deferred = _deferred(items)
    filtered = [x for x in items if x.get('status') == 'filtered']
    reason = stats.get('empty_reason') or empty_reason(stats)
    fetched = stats.get('fetched', stats.get('article_count', 0))
    analyzed = stats.get('analyzed', stats.get('analyzed_count', 0))
    skipped = stats.get('skipped', 0)
    coverage = stats.get('coverage')

    parts = ['<header class="cover">',
             '<div class="brand">OPPORTUNITY RADAR</div>',
             '<h1>个人情报简报</h1>',
             f'<div class="sub">政策 · 媒体 · 市场 · 长线关注 · {_e(date_label)}</div>',
             '<div class="rule"></div>',
             '<div class="meta">',
             f'<div><div class="k">报告编号</div><div class="v">OR-{_e(date_label.replace("-", ""))}</div></div>',
             f'<div><div class="k">生成时间</div><div class="v">{_e(datetime.now().astimezone().strftime("%Y-%m-%d %H:%M"))}</div></div>',
             f'<div><div class="k">本轮获取</div><div class="v">{_e(fetched)} 篇 · 新增分析 {_e(analyzed)} 篇</div></div>',
             '<div><div class="k">用途</div><div class="v">个人非商业 · 内部参考</div></div>',
             '</div></header>',
             '<div class="kpi">',
             f'<div class="cell"><div class="n">{len(shown)}</div><div class="l">入选条目</div></div>',
             f'<div class="cell"><div class="n">{counts.get("priority", 0)}</div><div class="l">优先验证</div></div>',
             f'<div class="cell"><div class="n">{counts.get("watch", 0)}</div><div class="l">持续观察</div></div>',
             f'<div class="cell"><div class="n">{("—" if coverage is None else f"{coverage:.0%}")}</div><div class="l">分析覆盖率</div></div>',
             '</div>',
             '<div class="wrap">']

    if stats.get('sample_mode'):
        parts.append('<div class="warn" style="margin-top:24px;"><strong>离线演示数据：</strong>'
                     '以下内容仅用于展示报告结构，不代表真实来源、用户需求或商业机会。</div>')

    parts.append(_section(1, '执行摘要（情报主线）', 'Executive summary'))
    parts.append(_intel_lead_block(items, stats))
    parts.append('</section>')

    parts.append(_section(2, '情报整合与长线关注', 'Intelligence & long-term watch'))
    parts.append('<p class="muted" style="margin:-4px 0 10px;">按情报主线与事件整合；同一主题给出'
                 '官方/媒体/市场角度与对照情况，并给长线触发条件。未核实不作为投入依据。</p>')
    parts.append(_integration_block(items) + '</section>')

    parts.append(_section(3, '证据与方法', 'Basis of preparation'))
    parts.append(_chart_block('处理漏斗（条目数）', funnel(stats)))
    disclosed = disclosure(stats)
    if disclosed:
        parts.append(f'<div class="warn" style="margin-top:14px;"><strong>运行完整性：</strong>{_e(disclosed)}</div>')
    parts.append(_chart_block('通道分布（分析条目）',
                              [(LANE_LABEL[r['lane']], r['items'], f"入选 {r['shown']}") for r in lane_breakdown(items)]))
    line_rows = [(INTELLIGENCE_LINE_LABEL.get(str(k), str(k)), v, '来源声明') for k, v in summarize(items)]
    if line_rows:
        parts.append(_chart_block('情报主线（分析条目）', line_rows))
    parts.append(_chart_block('证据强度（条目数）',
                              [(STATE_LABEL.get(e['state'], e['state']), e['count']) for e in evidence_breakdown(items)]))
    readiness = _readiness_counts(items)
    parts.append(_chart_block('决策就绪度（入选条目）',
                              [(READINESS_LABEL[k], readiness[k]) for k in ('decision', 'validation', 'monitor')],
                              '口径：本轮入选条目；观察级不进入判断层。'))
    markets = Counter(_market(x) for x in shown)
    parts.append(_chart_block('证据独立性（入选条目）',
                              [(MARKET_LABEL.get(k, k), v) for k, v in markets.items()],
                              '口径：按来源声明与已分析条目统计；单一来源不等于独立佐证。'))
    parts.append(f'<p class="muted" style="margin-top:10px;">{_e(denominator_note(stats))}</p>')
    present = {_state(x) for x in items}
    meanings = [STATE_MEANING[st] for st in EVIDENCE_STATES if st in present and st in STATE_MEANING]
    if meanings:
        parts.append(f'<p class="muted" style="margin-top:4px;"><strong>证据口径：</strong>{_e(" ".join(meanings))}</p>')
    parts.append('<div class="panel" style="margin-top:14px;">'
                 f'<div>模型 {_e(stats.get("model") or "未记录")} · 提示词 v{_e(stats.get("prompt_version") or "未记录")}'
                 f'（{_e(stats.get("prompt_hash") or "hash未记录")}）· 规则 {_e(stats.get("rules_version", "v2"))}</div>'
                 f'<div style="margin-top:4px;">本轮获取 {_e(fetched)} 篇 · 新增分析 {_e(analyzed)} 篇'
                 + (f' · 已有结果跳过 {_e(skipped)} 篇' if skipped else '')
                 + f' · 入选 {len(shown)} 条 · 明确付费证据 {strong} 条</div>'
                 '<div style="margin-top:4px;">外部对标：本期未做竞品/替代方案对照、市场规模测算与'
                 '财务测算；这些是投入决策前必须补齐的外部数据。</div>')
    yt_stats = stats.get('youtube') or {}
    if yt_stats:
        parts.append(f'<div style="margin-top:4px;">YouTube 字幕：候选 {_e(yt_stats.get("candidates", 0))}'
                     f' · 选取 {_e(yt_stats.get("selected", 0))} · 抓取 {_e(yt_stats.get("fetched", 0))}'
                     f' · 分析 {_e(yt_stats.get("analyzed", 0))}。字幕为人工/自动字幕节选，未核对讲话人，按 E1 上限处理。</div>')
    disc_stats = stats.get('discovery') or {}
    if disc_stats:
        providers = '，'.join(f'{k} {v}' for k, v in (disc_stats.get('providers') or {}).items()) or '无'
        parts.append(f'<div style="margin-top:4px;">公开检索：查询 {_e(disc_stats.get("queries", 0))}'
                     f' · 候选 {_e(disc_stats.get("candidates", 0))} · 入选 {_e(disc_stats.get("selected", 0))}'
                     f' · 页面抓取 {_e(disc_stats.get("page_fetched", 0))}'
                     f'（跳过 {_e(disc_stats.get("page_skipped", 0))}）· 来源 {_e(providers)}。'
                     '只使用公开 RSS/API 与 robots 允许的页面；标题/摘要可能不完整。</div>')
    parts.append('</div></section>')

    parts.append(_section(4, '附录 D · 机会与验证（下游：投资/创业）', 'Downstream opportunity'))
    parts.append('<p class="muted" style="margin:-4px 0 10px;">本附录为下游机会层，只有经核实'
                 '（买方/付费/独立来源）后才用于投资或低成本创业建议；当前不作为投入依据。</p>')
    parts.append(_kj_block(items))
    parts.append(_actions_block(items))
    parts.append(_hypotheses_block(items))
    parts.append(_risks_block(items))
    parts.append(_watchlist_block(items))
    parts.append('</section>')

    parts.append(_section(5, '附录 A · 条目明细', 'Evidence appendix'))
    representatives, _siblings = group_by_event(shown)
    if representatives:
        for x in sorted(representatives, key=_order_key):
            parts.append(_finding(x))
            note = event_summary_lines(x)
            if note:
                parts.append('<div class="muted" style="margin:-8px 0 14px;">'
                             + '<br>'.join(_e(line.strip()) for line in note) + '</div>')
    else:
        parts.append(f'<p class="panel">{_e(reason)}</p>')
    parts.append('</section>')

    parts.append(_section(6, '附录 B · 未纳入与失败', 'Excluded'))
    if deferred:
        rows = ''.join(
            f'<tr><td>[{_e(STATUS_LABEL.get(x.get("status"), x.get("status")))} · {_e(x.get("score", 0))}/100] '
            f'{_e(x.get("title", ""))}</td><td class="mono">{_e(x.get("source_name", "Unknown"))}</td></tr>'
            for x in sorted(deferred, key=lambda v: (-v.get('score', 0), v.get('title', ''))))
        parts.append(f'<p class="muted" style="margin:0 0 8px;">本期未纳入分发（来源单期配额）：'
                     f'{len(deferred)} 条，原始判断保留如下，不代表价值较低。</p>'
                     f'<table><thead><tr><th>条目</th><th>来源</th></tr></thead><tbody>{rows}</tbody></table>')
    if filtered:
        for key, label in REASON_LABEL.items():
            group = [x for x in filtered if x.get('filter_reason') == key]
            if not group:
                continue
            rows = ''.join(f'<tr><td>[{x.get("score", 0)}/100] {_e(x.get("title", ""))}</td></tr>'
                           for x in group[:10])
            parts.append(f'<p class="muted" style="margin:14px 0 8px;"><strong>{_e(label)}：{len(group)} 篇</strong></p>'
                         f'<table><tbody>{rows}</tbody></table>')
    if not deferred and not filtered:
        parts.append('<p class="panel">无。</p>')
    watch_list = stats.get('watchlist')
    if watch_list:
        parts.append('<div style="margin-top:22px;"><div class="muted" style="font-weight:700;color:var(--ink);">'
                     '弱信号（保留在库中，不进入主阅读区）</div></div>')
        parts.append(_watch_block(watch_list))
    parts.append('</section>')

    parts.append(_section(7, '附录 C · 来源与数据源', 'Sources'))
    src_rows = [(r['source'], r['items'], f"引文 {r['located']}/{r['evidence']}" if r['evidence'] else '无引文')
                for r in source_breakdown(items)]
    parts.append(_chart_block('来源贡献（分析条目）', src_rows))
    sources = ', '.join(f'{k} {v}' for k, v in Counter(x.get('source_name', 'Unknown') for x in items).most_common()) or '无'
    parts.append(f'<p class="muted" style="margin-top:10px;"><strong>来源分布：</strong>{_e(sources)}</p>')
    quality = Counter(_evidence_text(x) for x in items)
    q = ', '.join(f'{k} {v}' for k, v in quality.most_common()) or '无'
    parts.append(f'<p class="muted" style="margin-top:4px;"><strong>数据质量：</strong>证据等级分布 {_e(q)}。'
                 '仅标题或无法在原文中定位的摘录不能作为已验证需求。</p>')
    conflict_lines = stats.get('conflicts') or []
    if conflict_lines:
        body = '<br>'.join(_e(line.strip()) for line in conflict_lines)
        parts.append(f'<div class="warn" style="margin-top:12px;"><strong>数据冲突（记录，不判定对错）：</strong>'
                     f'<br>{body}</div>')
    parts.append(f'<p class="muted" style="margin-top:10px;"><strong>来源审计：</strong>{_audit_html(stats)}</p>')
    parts.append(f'<p class="muted" style="margin-top:4px;"><strong>评分规则：</strong>'
                 f'版本 {_e(stats.get("rules_version", "v2"))}。{_rules_html(stats)}</p>')
    parts.append('</section>')

    parts.append('<div class="foot">免责声明：本报告为自动化初筛，不构成商业、法律或投资结论。'
                 '营收、利润、市场规模和法律许可等主张必须核对原始来源及独立证据。</div>')
    parts.append('</div>')

    return ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{_e("Opportunity Radar · 个人情报简报 · " + date_label)}</title>'
            f'<style>{STYLE}</style></head><body><div class="sheet">'
            + ''.join(parts) + '</div></body></html>')
