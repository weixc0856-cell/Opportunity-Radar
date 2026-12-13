import json
import re
from collections import Counter
from datetime import datetime
from .analytics import funnel,source_breakdown,evidence_breakdown,denominator_note,lane_breakdown
from .intelligence_lines import (INTELLIGENCE_LINE_LABEL, summarize, lines_of,
                                 POLICY, MACRO, CORP, INDUSTRY, NEWS, TECH)
from .evidence import STATE_LABEL, STATE_MEANING, EVIDENCE_STATES, state_of, rank_of
from .publication import disclosure, headline_notice
from .unified import (EVENT_CONTEXT_AVAILABLE, EVENT_CONTEXT_LABEL)
from .lanes import LANES, LANE_LABEL, LANE_PROMISE, item_lane as _lane
from . import display

STATUS_LABEL={'priority':'优先验证','watch':'持续观察','filtered':'已过滤'}
REASON_LABEL={'hiring':'招聘/企业动态','no_business_signal':'无商业信号','insufficient_evidence':'证据不足，无法进入简报','content_insufficient':'内容不足，无法核实','low_score':'分数未达门槛'}
SIGNAL_LABEL={'payment_demand':'明确付费需求','user_pain':'用户痛点','deployment_blocker':'部署障碍','product_gap':'产品缺口','tech_trend':'技术趋势'}
BUYER_LABEL={'individual_dev':'个人开发者','smb':'中小企业','engineering_team':'工程团队','enterprise_it':'企业 IT','unknown':'未知'}
PAY_LABEL={'explicit_budget':'明确预算','stated_willingness':'表达了付费意愿','existing_purchase':'已有采购','indirect':'间接证据','none':'无证据'}
DELIVERY_LABEL={'service':'服务交付','custom_tool':'定制工具','product':'标准化产品','not_fit':'暂不适合'}
SOURCE_LABEL={'first_party':'一手用户表达','project_record':'项目记录','secondhand_report':'二手报道','vendor_marketing':'官方宣传'}
ADOPTION_LABEL={'production_use':'生产环境使用','none':'未见采用证据'}
SELLER_LABEL={'commercial_service':'商业服务/付费支持','pricing_published':'公开定价','none':'无'}
MARKET_LABEL={'multi_source':'多来源覆盖（未核对独立性）','buyer_confirmed':'买方付费证据','single_source':'单一来源','seller_claim':'仅卖方自述','none':'无'}
WEIGHT_LABEL={
 'demand_clarity':'需求明确度','payment_evidence':'付费证据','actionability':'可执行性','feasibility':'验证可行性','novelty':'新颖性',
 'importance':'重要性','source_reliability':'来源可靠性','evidence_completeness':'证据完整度','relevance':'相关性','timeliness':'时效性',
 'pain_severity':'痛点严重度','buyer_clarity':'买方明确度','corroboration':'独立佐证','solution_gap':'现有方案缺口',
 'technical_maturity':'技术成熟度','reproducibility':'可复现性','impact_scope':'影响范围'}
LANE_WHY={
 'A':'来源记录了公司、行业或宏观层面的变化，值得跟踪其对资本开支与竞争格局的影响。',
 'B':'有用户描述的具体问题，但还缺少付费或采购证据。',
 'C':'技术变化本身可核对，但还不足以得出商业结论。',
}
PAY_STRONG={'explicit_budget','existing_purchase'}

def _pay_strong(x):
    cls=x.get('classification',{})
    return cls.get('buyer_payment_evidence',cls.get('payment_evidence')) in PAY_STRONG

def _top(items):
    return max(items,key=lambda x:x.get('score',0)) if items else None

def _shown(items):
    """What this issue actually prints: worth attention AND within the source quota."""
    return [x for x in items if x.get('status') in {'priority','watch'} and x.get('distribution')!='deferred']

def event_id_of(x):
    return str((x.get('event') or {}).get('event_id') or '')


PRIORITY_RANK={'P0':0,'P1':1,'P2':2,'P3':3,'REJECT':4}


def _order_key(item):
    return (PRIORITY_RANK.get(item.get('editorial_priority') or '', 5),
            -item.get('score', 0), item.get('title', ''))


def group_by_event(items):
    """One card per event. Editorial priority first, score second.

    Grouping happens across lanes on purpose: the same event filed once as economy and once
    as an opportunity is still one thing that happened, and printing it twice is how a
    reading list turns into a duplicate feed.
    """
    ordered = sorted(items, key=_order_key)
    reps, siblings = [], {}
    for item in ordered:
        event_id = event_id_of(item)
        if event_id and event_id in siblings:
            siblings[event_id].append(item)
            continue
        if event_id:
            siblings[event_id] = []
        reps.append(item)
    return reps, siblings


CLAIM_KIND_LABEL={'fact':'事实','source_interpretation':'来源解释','system_inference':'系统推断',
                  'hypothesis':'假设','forecast':'预测','opinion':'观点'}
CLAIM_STATE_LABEL={'unverified':'未核验','verified':'已核验','rejected':'已否决','unverifiable':'无法核验'}
EVIDENCE_STATUS_LABEL={'EVIDENCE_BACKED':'有证据','NO_EVIDENCE':'无证据','INSUFFICIENT_EVIDENCE':'证据不足'}
EVENT_EVIDENCE_NOTE={'EVIDENCE_BACKED':'事件有证据（不等于主张已核验）',
                     'NO_EVIDENCE':'事件无证据（仅线索）',
                     'INSUFFICIENT_EVIDENCE':'事件证据不足'}


def event_evidence_note(event):
    return EVENT_EVIDENCE_NOTE.get((event or {}).get('evidence_status'), '')


def event_context_note(item):
    status = (item.get('event_context') or {}).get('status')
    if status and status != EVENT_CONTEXT_AVAILABLE:
        return EVENT_CONTEXT_LABEL.get(status, status)
    return ''


def event_status_note(item):
    return event_evidence_note(item.get('event') or {}) or event_context_note(item)


def event_context_line(item):
    note = event_context_note(item)
    if not note:
        return ''
    return (f'   事件上下文：{note}；文章证据等级 {_evidence_text(item)} '
            '不是事件级核验结论')


def _clock(seconds):
    total=max(0,int(float(seconds or 0)))
    return f'{total//3600:02d}:{(total%3600)//60:02d}:{total%60:02d}'


def _transcript_label(kind):
    return {'manual':'人工字幕','auto':'自动字幕','whisper':'本地转写'}.get(str(kind or ''),str(kind or '字幕'))


def _locator_text(raw):
    """`summary@0-15` or the filing/series reference, in one short form."""
    try:
        loc=json.loads(raw or '{}')
    except ValueError:
        return ''
    if not isinstance(loc,dict): return ''
    if loc.get('field'):
        start=loc.get('start'); length=loc.get('length')
        return f"{loc['field']}@{start}-{start+length}" if isinstance(start,int) and isinstance(length,int) else str(loc['field'])
    for key in ('accn','series_id','period'):
        if loc.get(key): return f"{key}={loc[key]}"
    return ''


def _claim_lines(event):
    items=event.get('claim_items') or []
    if not items: return []
    states=Counter(i.get('verification_state') or 'unverified' for i in items)
    summary='，'.join(f"{CLAIM_STATE_LABEL.get(k,k)} {v}" for k,v in states.items())
    lines=[f"   事实主张：{len(items)} 条（{summary}）"]
    for item in items[:2]:
        kind=CLAIM_KIND_LABEL.get(item.get('kind'),item.get('kind') or '')
        state=CLAIM_STATE_LABEL.get(item.get('verification_state'),item.get('verification_state') or '')
        text=(item.get('value_text') or item.get('quote') or '').strip()
        if len(text)>48: text=text[:48]+'…'
        pointer=item.get('evidence_id') or '无证据'
        where=_locator_text(item.get('locator_json'))
        source=item.get('evidence_source_id') or ''
        detail='；'.join(part for part in (where, source) if part)
        tier,_reason=display.claim_tier(item)
        lines.append(f"     · [{kind}·{state}·{tier}] 「{text}」 ← 证据 {pointer}"+(f"（{detail}）" if detail else ''))
    if len(items)>2: lines.append(f"     · 另有 {len(items)-2} 条主张，见归档 JSON")
    return lines


def _link_lines(event):
    items=event.get('link_items') or []
    if not items: return []
    by_status=Counter(i.get('status') or 'candidate' for i in items)
    label='，'.join(f"{k} {v}" for k,v in by_status.items())
    lines=[f"   候选关联：{len(items)} 条（{label}）· 未经确认，不作为已发生的事实"]
    for item in items[:2]:
        peer=item.get('right_key') if item.get('left_kind')=='claim' else item.get('left_key')
        pointer=f"{item.get('left_kind')}→{item.get('right_kind')}" if item.get('left_kind') else ''
        lines.append(f"     · {pointer} {peer}（{item.get('basis')}，{item.get('confidence')}，{item.get('status')}）")
    return lines


def event_summary_lines(x):
    """What the R1 tables add: the claims, their evidence, and the corroboration picture."""
    event = x.get('event') or {}
    if not event:
        line = event_context_line(x)
        return [line] if line else []
    members = event.get('members') or []
    families = event.get('source_families') or []
    others = max(0, len(members) - 1)
    claims = event.get('claim_items') or []
    links = event.get('link_items') or []
    evidence_status = event.get('evidence_status')
    if (others == 0 and len(families) <= 1 and not links and not claims
            and evidence_status is None):
        return []
    verdict = '是' if event.get('independent_corroboration') else '否'
    outlets = len(event.get('member_sources') or []) or len(event.get('sources') or [])
    lines = []
    # A single report from a single family says nothing about corroboration; printing the
    # line anyway would train the reader to skip it.
    if (others or len(families) > 1 or links
            or evidence_status in EVIDENCE_STATUS_LABEL):
        units = event.get('independent_source_units', event.get('corroborating_units'))
        unit_text = f" · 独立来源单元 {units} 个" if units is not None else ''
        syndicated = event.get('syndicated_article_count')
        syndicated_text = f" · 已识别转载 {syndicated} 篇" if syndicated else ''
        status = event.get('independence_status')
        status_text = ''
        if status == 'PARTIAL':
            status_text = ' · 独立性部分未知'
        elif status == 'UNKNOWN':
            status_text = ' · 独立性未知'
        evidence_text = (f" · 证据状态：{EVIDENCE_STATUS_LABEL[evidence_status]}"
                         f"（{'仅线索，不作为已核实事实' if evidence_status == 'NO_EVIDENCE' else
                              '不能作为已核实事实' if evidence_status == 'INSUFFICIENT_EVIDENCE' else
                              '不等于主张已核验'}）"
                         if evidence_status in EVIDENCE_STATUS_LABEL else '')
        lines.append(f"   事件结构：同事件报道 {len(members)} 篇 · 报道来源 {outlets} 个 · "
                     f"来源族 {len(families)} 个{unit_text}{syndicated_text}{status_text}"
                     f"{evidence_text} · 独立佐证：{verdict}")
    lines += _claim_lines(event)
    lines += _link_lines(event)
    if others:
        listed = [f"{m.get('source_name','?')}《{str(m.get('title',''))[:36]}》{m.get('url','')}"
                  for m in members if m.get('url') and m['url'] != x.get('url')][:4]
        if listed:
            lines.append('   同事件其他报道：' + '；'.join(listed))
    return lines


def _deferred(items):
    return [x for x in items if x.get('distribution')=='deferred']

def _by_lane(items,lane):
    return [x for x in items if _lane(x)==lane]

def _state(x):
    return x.get('evidence_state') or state_of(x)

def _evidence_text(x):
    return STATE_LABEL.get(_state(x),str(_state(x)))

def _market(x):
    """Corroboration state; archived records predate the field, so derive it the same way."""
    value=x.get('market_validation')
    if value: return value
    cls=x.get('classification',{})
    if cls.get('buyer_payment_evidence') in PAY_STRONG: return 'buyer_confirmed'
    if cls.get('source_quality')=='vendor_marketing': return 'seller_claim'
    return 'single_source' if (x.get('evidence') or []) else 'none'

def decision_headline(items,stats):
    """One line a reader can act on. An incomplete run says so before it says anything else."""
    if stats.get('sample_mode'): return '本页仅展示报告结构与评分流程，不形成真实商业判断。'
    return headline_notice(stats)+_decision_body(items,stats)

def _decision_body(items,stats):
    """The headline is a decision statement, not a reading-list recommendation."""
    visible=_shown(items); counts=_readiness_counts(items)
    deferred=_deferred(items)
    if not stats.get('fetched',stats.get('article_count',0)):
        return '本轮未获取到新内容，无法形成商业判断。'
    if stats.get('analyzed',stats.get('analyzed_count',0))==0 and stats.get('failed',stats.get('error_count',0))>0:
        return '本轮分析未完成，暂不形成商业判断。'
    if stats.get('analyzed',stats.get('analyzed_count',0))==0 and stats.get('skipped',0)>0:
        return '本轮没有新增分析任务，结论沿用已有结果；不代表没有机会。'
    if counts['decision']:
        pick=next((x for x in _judgment_pool(items) if readiness_of(x)=='decision'),None)
        name=f'，首项为《{_one_line(pick.get("title",""),40)}》' if pick else ''
        return f'本期出现 {counts["decision"]} 条决策级信号{name}；建议进入投入/不投入决策。'
    if counts['validation']:
        return (f'本期没有决策级机会；{counts["validation"]} 条达到验证级，建议限时验证，'
                '先补齐付费与独立来源证据，不投入产品开发。')
    if deferred and not visible:
        return f'本期有 {len(deferred)} 条达到观察或验证门槛，但受来源单期配额限制未进入阅读区，详见附录。'
    if visible:
        return (f'本期入选 {len(visible)} 条，但没有达到验证级的信号；'
                '建议维持监测，不投入产品开发。')
    return '本期没有信号通过筛选门槛，建议维持观察。'

def management_note(items):
    selected=_shown(items)
    scope=selected or items
    strong=sum(1 for x in scope if _pay_strong(x))
    parts=[]
    if not selected:
        parts.append(f'本期没有条目进入观察区；全部分析的 {len(items)} 条均未通过证据或分数门槛。')
    elif strong==0:
        parts.append(f'本期入选 {len(selected)} 条，均缺少直接付费证据；当前证据更适合支持问题调查，而非进入产品开发。')
    else:
        parts.append(f'本期入选 {len(selected)} 条，其中 {strong} 条出现明确付费证据，可优先评估其真实性与可持续性。')
    eng=sum(1 for x in scope if x.get('classification',{}).get('buyer_type')=='engineering_team')
    if eng: parts.append(f'在{"入选" if selected else "全部分析"}条目中，有 {eng} 条面向工程团队，与你既有的工程验证背景重叠最高。')
    deferred=len(_deferred(items))
    if deferred:
        parts.append(f'另有 {deferred} 条达到观察或验证门槛，因来源单期配额未进入本次阅读区；它们已保留在附录，不代表价值较低。')
    parts.append('下一阶段的重点应从增加信息量转向验证需求的真实性、发生频率与付费可能性。')
    return ' '.join(parts)

def strategic_note(items):
    selected=[x for x in items if x.get('status') in {'priority','watch'}]
    if not selected: return f'本期没有进入观察区的条目（共分析 {len(items)} 条），无法形成战略判断。'
    counts=Counter(_lane(x) for x in selected)
    parts=[f'本期入选 {len(selected)} 条：'+'，'.join(f'{LANE_LABEL[l]} {counts[l]} 条' for l in LANES if counts[l])+'。']
    if counts.get('A'):
        parts.append('情报通道出现的变化应优先回查一手公告或财报，再判断是否构成结构性影响。')
    if counts.get('B') and not any(_pay_strong(x) for x in selected):
        parts.append('机会通道仍没有出现预算或采购证据，现阶段不建议进入产品开发。')
    if counts.get('C'):
        parts.append('技术观察通道的内容只用于跟踪，不应直接当作商业机会。')
    return ''.join(parts)

def empty_reason(stats):
    fetched=stats.get('fetched',stats.get('article_count',0)); analyzed=stats.get('analyzed',stats.get('analyzed_count',0))
    failed=stats.get('failed',stats.get('error_count',0)); skipped=stats.get('skipped',0)
    if not fetched: return '本轮没有从 FreshRSS 获取到文章。请检查来源状态与运行日志；这不代表没有商业机会。'
    if analyzed==0 and failed>0: return f'本轮分析结果为空：{failed} 篇尝试分析均未通过，请查看运行日志排查原因。'
    if analyzed==0 and skipped>0: return f'本轮没有新的分析任务：{skipped} 篇文章均已有分析结果，无需重新分析。这只说明本轮没有新内容，不代表没有机会。'
    if stats.get('coverage') is not None and stats['coverage']<1:
        return disclosure(stats)
    return f'本轮没有满足条件的机会：{analyzed} 篇进入分析，均未达到观察门槛或未通过硬性过滤。'

def _counts(items):
    return {s:sum(1 for x in items if x.get('status')==s) for s in STATUS_LABEL}

def _judgment(a):
    summary=strip_field_prefix(a.get('summary_zh','')); cs=strip_field_prefix(a.get('commercial_signal',''))
    return f'{summary} {cs}'.strip() if cs.lower() not in {'','none','unknown','n/a','未知','无'} else summary

def _why(x):
    a=x.get('analysis',{})
    cs=str(a.get('commercial_signal','') or '').strip()
    if cs.lower() not in {'','none','unknown','n/a','未知','无'}: return cs
    return LANE_WHY[_lane(x)]

def _quote_lines(ev):
    """Verified and unverified quotations must never share one label.

    The old card printed every quote under 事实, so an item labelled 'E0 · 无法定位'
    could still show fabricated-looking excerpts as established facts.
    """
    verified=[e for e in ev if e.get('field')!='unlocated']
    unverified=[e for e in ev if e.get('field')=='unlocated']
    fmt=lambda e: f"[{e.get('id')}] {e.get('quote','')}" if e.get('id') else e.get('quote','')
    rows=[]
    rows.append('   事实（可在原文定位）：'+('；'.join(fmt(e) for e in verified) if verified else '无可定位引文'))
    if unverified:
        rows.append('   未核实引文（原文中未找到，不作为事实）：'+'；'.join(fmt(e) for e in unverified))
    return rows

def _commercial_line(x):
    cls=x.get('classification',{}); lane=_lane(x)
    if lane=='A':
        return (f"   影响面：{SIGNAL_LABEL.get(cls.get('signal_type'),'-')} · 买方 {BUYER_LABEL.get(cls.get('buyer_type'),'-')}"
                f" · 验证状态 {MARKET_LABEL.get(_market(x),'-')}")
    if lane=='C':
        comp=x.get('scoring',{}).get('components') or x.get('components') or {}
        return (f"   技术评估：成熟度 {comp.get('technical_maturity','-')}/5 · 可复现性 {comp.get('reproducibility','-')}/5"
                f" · 影响范围 {comp.get('impact_scope','-')}/5")
    return (f"   商业评估：需求 {SIGNAL_LABEL.get(cls.get('signal_type'),'-')} · 买方 {BUYER_LABEL.get(cls.get('buyer_type'),'-')}"
            f" · 付费证据 {PAY_LABEL.get(cls.get('buyer_payment_evidence',cls.get('payment_evidence')),'-')}"
            f" · 卖方变现信号 {SELLER_LABEL.get(cls.get('seller_monetization_signal'),'-')}"
            f" · 采用 {ADOPTION_LABEL.get(cls.get('adoption_signal'),'-')}"
            f" · 交付 {DELIVERY_LABEL.get(cls.get('delivery_fit'),'-')}")

def _estimate_hint(x):
    """Show the gap between what the text looks like and what we are allowed to claim."""
    if x.get('content_basis_estimate')=='full_text' and x.get('evidence_basis')!='full_text':
        return ['   内容完整性估计：这段文本看起来是全文；只有把该来源复核为 content_access_level=full_text，才能按 E2 计。']
    return []

def _confidence_label(value):
    return {'low':'低','medium':'中','high':'高'}.get(str(value or '').lower(),'—')

def _basis_label(inference):
    basis=[b for b in (inference or {}).get('basis') or [] if isinstance(b,int)]
    return '、'.join(f'F{b}' for b in basis) if basis else '—'

def _v5_sections(x, event_status=None):
    """Facts, inferences, gaps and actions. Unverified claims never share a label with
    located ones: a quote the locator rejected is not evidence, and an inference with no
    located fact behind it is not a conclusion."""
    a=x.get('analysis',{})
    facts=[f for f in a.get('facts') or [] if isinstance(f,dict)]
    located=[f for f in facts if f.get('status')=='located']
    unlocated=[f for f in facts if f.get('status')!='located']
    inferences=[i for i in a.get('inferences') or [] if isinstance(i,dict)]
    supported=[i for i in inferences if i.get('status')=='supported']
    unsupported=[i for i in inferences if i.get('status')!='supported']
    gaps=[g for g in a.get('gaps') or [] if isinstance(g,dict)]
    actions=[c for c in a.get('actions') or [] if isinstance(c,dict)]
    label=('   文章内可定位文本（不代表事件已核实）'
           if event_status in ('NO_EVIDENCE', 'INSUFFICIENT_EVIDENCE')
           else '   事实（可在原文定位）')
    lines=[label]
    if located:
        for f in located:
            eid=f.get('evidence_id') or ''
            line=f"     {('['+eid+'] ') if eid else ''}{f.get('text','')}"
            quote=str(f.get('quote') or '').strip()
            if quote: line+=f" — “{quote}”"
            lines.append(line)
            actor=str(f.get('actor') or '').strip()
            url=str(f.get('source_url') or x.get('url') or '').strip()
            if actor or url:
                lines.append(f"          来源：{actor}{' · ' if actor and url else ''}{url}".rstrip())
    else:
        lines.append('     无可定位事实')
    if len(supported)==1:
        lines.append(f"   推断（基于 {_basis_label(supported[0])}，置信度 {_confidence_label(supported[0].get('confidence'))}）")
    else:
        lines.append('   推断')
    if supported:
        for inf in supported:
            suffix=''
            if len(supported)>1:
                suffix=f"（基于 {_basis_label(inf)}；置信度 {_confidence_label(inf.get('confidence'))}）"
            assumptions=[str(v).strip() for v in inf.get('assumptions') or [] if str(v).strip()]
            assumption=f"（假设：{'；'.join(assumptions)}）" if assumptions else ''
            lines.append(f"     - {inf.get('text','')}{suffix}{assumption}")
    else:
        lines.append('     无获事实支持的推断')
    lines.append('   证据缺口')
    if gaps:
        for g in gaps:
            detail=[]
            if g.get('why_it_matters'): detail.append(f"为什么重要：{g['why_it_matters']}")
            if g.get('how_to_close'): detail.append(f"如何补齐：{g['how_to_close']}")
            lines.append(f"     - {g.get('missing','')}"+(f"（{'；'.join(detail)}）" if detail else ''))
    else:
        lines.append('     无')
    lines.append('   建议行动')
    if actions:
        for c in actions:
            done=f"（完成标准：{c['done_when']}）" if c.get('done_when') else ''
            lines.append(f"     - {c.get('step','')}{done}")
    else:
        lines.append('     无')
    if unlocated:
        lines.append('   未能定位（不作为事实）')
        for f in unlocated:
            quote=str(f.get('quote') or '').strip()
            line=f"     - {f.get('text','')}"
            if quote: line+=f" — “{quote}”"
            lines.append(line)
    if unsupported:
        lines.append('   未获事实支持的推断')
        for inf in unsupported:
            lines.append(f"     - {inf.get('text','')}")
    return lines

def _card(i,x):
    a=x.get('analysis',{}); cls=x.get('classification',{}); lane=_lane(x)
    v5=a.get('schema_version')==5
    unknown='；'.join(a.get('uncertainties',[])) or '未填写'
    lines=['',f"{i}. [{x.get('score',0)}/100] {x.get('title','')}",
           f"   通道：{lane} · {LANE_LABEL[lane]}",
           f"   证据：{_evidence_text(x)} · 来源质量：{SOURCE_LABEL.get(cls.get('source_quality'),cls.get('source_quality',''))}"]
    priority=x.get('editorial_priority')
    if priority:
        lines.append(f"   编辑优先级：{priority} · 信号 {x.get('signal_score',x.get('score',0))}/100"
                     f" · 证据 {x.get('evidence_score',0)}/100（{x.get('priority_basis','')}）")
    if v5:
        lines.append(f"   排序分：{x.get('score',0)}/100（仅用于本期排序，不是结论）")
        lines+=_v5_sections(x, (x.get('event') or {}).get('evidence_status'))
    else:
        lines+=[f"   初判：{_judgment(a)}"]
        lines+=_quote_lines(x.get('evidence') or [])
        lines+=_estimate_hint(x)
    lines.append(_commercial_line(x))
    if not v5:
        lines+=[f"   关键未知：{unknown}",
                f"   下一步观察：{a.get('suggested_next_step','人工复核')}"]
    yt=x.get('youtube') or {}
    if yt:
        lines.append(f"   YouTube：{yt.get('channel') or x.get('source_name','')} · 字幕 {_transcript_label(yt.get('transcript_kind'))}"
                     f" · 节选 {_clock(yt.get('excerpt_start'))}–{_clock(yt.get('excerpt_end'))} · 全文字幕已存档")
    disc=x.get('discovery') or {}
    if disc:
        lines.append(f"   公开检索：{disc.get('provider','')} · {disc.get('query_id','')}"
                     f" · 出版方 {disc.get('publisher','')} · 页面 {disc.get('page_status','not_attempted')}")
    lines.append(f"   来源：{x.get('source_name','Unknown')} · {x.get('url','')}")
    return lines

KJ_LIMIT=4
ACTION_LIMIT=5

def _one_line(value,limit=60):
    """One clause, cut at a sentence boundary; never left dangling on a comma."""
    text=' '.join(str(value or '').split())
    if len(text)<=limit: return text
    for sep in ('。','；'):
        cut=text.find(sep,12,limit)
        if cut>0: return text[:cut+1]
    for i in range(12,min(limit,len(text))):
        if text[i]=='.' and (i+1==len(text) or text[i+1] in ' \t'):
            return text[:i+1]
    return text[:limit-1]+'…'

def _action_title(x):
    """A complete conclusion sentence, not a topic label cut mid-clause.

    MBB action titles are sentences. The model's summary is already a conclusion; take its
    first sentence and only truncate at a punctuation boundary when it is genuinely long.
    An optional `action_title` field (prompt v9) overrides the summary when present.
    """
    a=x.get('analysis') or {}
    text=_one_line(strip_field_prefix(a.get('action_title')) or strip_field_prefix(a.get('summary_zh')) or x.get('title',''),400)
    if not text: return ''
    for sep in ('。','；'):
        cut=text.find(sep)
        if cut>=8:
            text=text[:cut]; break
    if len(text)>76:
        boundary=max(text.rfind('，',0,76),text.rfind('：',0,76))
        # A clause boundary is a complete title; only a mid-clause cut gets an ellipsis.
        text=(text[:boundary] if boundary>=38 else text[:76]+'…').rstrip('，；：')
    return text.strip('，；： ')

def _evidence_basis(x):
    cls=x.get('classification',{})
    parts=[_evidence_text(x),MARKET_LABEL.get(_market(x),_market(x) or '未评估')]
    quality=SOURCE_LABEL.get(cls.get('source_quality'),cls.get('source_quality'))
    if quality: parts.append('来源 '+str(quality))
    located=sum(1 for f in (x.get('analysis') or {}).get('facts') or []
                if isinstance(f,dict) and f.get('status')=='located')
    parts.append(f'{located} 条可定位事实')
    return ' · '.join(parts)

def _confidence(x):
    """Model confidence, capped by what the evidence can actually carry.

    The cap names the binding constraint, so a reader can see why a high model confidence
    became medium. No single source can carry a high-confidence conclusion.
    """
    raw=_confidence_label((x.get('analysis') or {}).get('confidence'))
    if raw=='—': return '未评估'
    rank=rank_of(_state(x)); market=_market(x); quality=(x.get('classification') or {}).get('source_quality')
    cap,reason='高',''
    if rank=='E0': cap,reason='低','证据只到标题或引文无法定位'
    elif market=='single_source': cap,reason='中','单一来源'
    elif quality in {'secondhand_report','vendor_marketing'}: cap,reason='中','二手报道或卖方自述'
    elif market!='buyer_confirmed': cap,reason='中','未获买方确认'
    order={'低':0,'中':1,'高':2}
    if order.get(raw,0)>order.get(cap,2):
        return f'{cap}（{reason}）'
    return raw

def _implication(x):
    """The 'so what', expressed only with fields the analysis actually produced."""
    a=x.get('analysis',{}); cls=x.get('classification',{}); lane=_lane(x); comp=x.get('components') or {}
    buyer=BUYER_LABEL.get(cls.get('buyer_type'),'未知买方')
    if lane=='B':
        pain=_one_line(a.get('pain_point'),80) or '未描述具体问题'
        pay=PAY_LABEL.get(cls.get('buyer_payment_evidence',cls.get('payment_evidence')),'无证据')
        delivery=DELIVERY_LABEL.get(cls.get('delivery_fit'),'未评估')
        subject='' if buyer in ('未知买方','未知','') else buyer
        who=subject or '有用户'
        return f'{who}面临「{pain}」的问题；付费证据：{pay}；可能的交付形态：{delivery}（尚未验证）。'
    if lane=='C':
        maturity=comp.get('technical_maturity') or cls.get('technical_maturity') or '—'
        repro=comp.get('reproducibility','—'); scope=comp.get('impact_scope','—')
        return (f'技术成熟度 {maturity} · 可复现性 {repro}/5 · 影响范围 {scope}/5；'
                '当前只支持跟踪，不支持产品决策。')
    # Lane A only earns an implication the analysis actually made. A repeated template line
    # four times over is filler, and filler is what makes a brief read as machine output.
    signal=str(a.get('commercial_signal') or '').strip()
    if signal.lower() not in NONE_WORDS:
        return signal
    return ''

NONE_WORDS={'','none','unknown','n/a','无','未知'}
PAY_STRONG_SET={'explicit_budget','existing_purchase'}
COMMERCIAL_SIGNALS={'payment_demand','user_pain','deployment_blocker','product_gap'}

def _has_commercial_edge(x):
    """Would this change an action, or is it background?

    Decided from structured fields only. Reading the free-text `commercial_signal` was
    unreliable: every item that says "无商业机会信号" contains the word 商业, so a keyword
    test promoted game reviews and statistics previews into the key judgments.
    """
    a=x.get('analysis') or {}; cls=x.get('classification') or {}
    pay=cls.get('buyer_payment_evidence') or cls.get('payment_evidence')
    if pay in PAY_STRONG_SET: return True
    if str(cls.get('signal_type') or '') in COMMERCIAL_SIGNALS: return True
    pain=str(a.get('pain_point') or '').strip().lower()
    if pain and pain not in NONE_WORDS: return True
    return False

ACTION_RANK={'act':0,'decide':1,'investigate':2,'monitor':3,'none':4,'':5}
LANE_RANK={'B':0,'A':1,'C':2}

def _pool_key(x):
    """Actionability first, then the opportunity lane, then editorial priority and score.

    A trend piece can carry the highest editorial priority and still be the wrong thing to
    lead with: the brief's job is to say what could change an action.
    """
    actionability=str((x.get('analysis') or {}).get('actionability') or '').lower()
    return (ACTION_RANK.get(actionability,5),LANE_RANK.get(_lane(x),3),_order_key(x))

PAY_DECISION={'explicit_budget'}
PAY_VALIDATION={'explicit_budget','existing_purchase','stated_willingness'}
READINESS_LABEL={'decision':'决策级','validation':'验证级','monitor':'观察级'}
READINESS_ORDER={'decision':0,'validation':1,'monitor':2}
READINESS_MEANING={
 'decision':'有明确预算与可定位证据，可以进入投入/不投入决策。',
 'validation':'有商业信号但缺付费或独立佐证，只适合限时验证，不足以支持投入。',
 'monitor':'信号不足或不改变行动，维持监测。',
}
ACTIONABILITY_LABEL={'none':'无','monitor':'监测','investigate':'调查','decide':'决策','act':'行动',
                     'missing':'未记录','invalid':'无效'}


def _located_facts(x):
    return sum(1 for f in (x.get('analysis') or {}).get('facts') or []
               if isinstance(f,dict) and f.get('status')=='located')


def _pay_evidence(x):
    cls=x.get('classification') or {}
    return str(cls.get('buyer_payment_evidence') or cls.get('payment_evidence') or '')


def _independent_corroboration(x):
    """Independent corroboration means different source families, not different URLs.

    When the event layer is present, it is authoritative: two outlets in one family or a
    recognised syndication group are coverage, not corroboration. Without event context we
    fall back to the stored market label and say so in the readiness reason.
    """
    event=x.get('event') or {}
    if event:
        units=event.get('independent_source_units',event.get('corroborating_units'))
        families=event.get('source_families') or []
        if event.get('independent_corroboration') is not True:
            return False
        if units is not None and int(units or 0)<2:
            return False
        return len(families)>=2
    return _market(x) in {'multi_source','buyer_confirmed'}


def readiness_of(x):
    """How far this item can carry a decision, using structured fields only.

    'existing_purchase' proves a budget exists somewhere, not that it is available to us;
    only 'explicit_budget' can support a decision-grade item. This keeps a user complaint
    about a product they already pay for out of the investment recommendation.
    """
    a=x.get('analysis') or {}; cls=x.get('classification') or {}
    pay=_pay_evidence(x); rank=rank_of(_state(x)); located=_located_facts(x)
    action=str(a.get('actionability') or '').lower()
    pain_ev=str(cls.get('pain_evidence') or '')
    if (pay in PAY_DECISION and rank=='E2' and located>0
            and action in {'act','decide'} and _independent_corroboration(x)):
        return 'decision'
    if (_has_commercial_edge(x) and rank in {'E1','E2'} and located>0
            and (action in {'act','decide','investigate'} or pain_ev=='repeated'
                 or pay in PAY_VALIDATION)):
        return 'validation'
    return 'monitor'


def readiness_reason(x):
    """The binding fact behind the readiness label, not a general caveat."""
    a=x.get('analysis') or {}; cls=x.get('classification') or {}
    pay=_pay_evidence(x); rank=rank_of(_state(x))
    action=str(a.get('actionability') or '').lower()
    pain_ev=str(cls.get('pain_evidence') or '')
    ready=readiness_of(x)
    if ready=='decision':
        event=x.get('event') or {}
        units=event.get('independent_source_units',event.get('corroborating_units'))
        families=len(event.get('source_families') or []) if event else 0
        detail=(f'独立来源单元 {units} 个 · 来源族 {families} 个' if event else
                f'独立佐证 {MARKET_LABEL.get(_market(x),_market(x))}')
        return f'明确预算 · {detail}'
    if ready=='validation':
        if pay=='existing_purchase':
            return '已为其他产品付费（预算存在的弱证据），尚不能证明会为我们的方案付费'
        if pay=='stated_willingness':
            return '表达了付费意愿，但尚无采购或预算证据'
        if action in {'act','decide','investigate'}:
            return f'可执行性：{ACTIONABILITY_LABEL.get(action,action)}'
        if pain_ev=='repeated':
            return '同类痛点重复出现'
        return '有商业信号，但证据不足以支持投入'
    if rank=='E0':
        return '证据只到标题或引文无法定位'
    if not _has_commercial_edge(x):
        return '没有客户、预算、价格或采购迹象'
    if _market(x)=='single_source':
        return '单一来源，未获独立佐证'
    return '缺少可执行动作或验证路径'


def _readiness_counts(items):
    visible=_shown(items)
    return {key:sum(1 for x in visible if readiness_of(x)==key) for key in READINESS_ORDER}


def decision_request(items,stats):
    """What the reader is asked to decide today, stated before any detail."""
    counts=_readiness_counts(items)
    if stats.get('coverage') is not None and stats['coverage']<1:
        return '先完成缺失分析并确认覆盖率，本期不据此作投入决定；已入选条目仅作线索保留。'
    if counts['decision']:
        return (f"建议对 {counts['decision']} 条决策级信号作出投入/不投入决定；"
                f"{counts['validation']} 条验证级候选按台账限时验证。")
    if counts['validation']:
        return (f'建议批准 {counts["validation"]} 条验证级候选进入限时验证（2 周），'
                '先确认付费意愿与独立来源；其余维持监测。若不批准，默认不投入。')
    return '本期没有达到验证级的信号，建议维持监测，不投入产品开发。'


def decision_implication(x):
    """The 'so what for the reader's decision', not a restatement of the article."""
    custom=strip_field_prefix((x.get('analysis') or {}).get('so_what'))
    if custom: return custom
    ready=readiness_of(x)
    if ready=='decision':
        return '已有明确预算与可定位证据，足以进入投入/不投入决策；决策前确认预算归属、采购时点与验收标准。'
    if ready=='validation':
        return '信号支持限时验证，但不足以支持投入；先用一次小规模访谈或试用确认付费意愿、重复频率和决策人。'
    return '仅作监测线索，不改变当前行动。'


def _capability_fit(x):
    cls=x.get('classification') or {}
    buyer=cls.get('buyer_type'); delivery=cls.get('delivery_fit')
    if buyer=='engineering_team' and delivery in {'custom_tool','service'}:
        return '工程团队 + 定制工具，与你既有的工程验证背景重叠最高。'
    if buyer in {'smb','enterprise_it'}:
        return f'{BUYER_LABEL.get(buyer,buyer)}，需要销售/采购路径；与现有工程背景的匹配度中等。'
    return ''


def _stop_condition(x):
    custom=[c for c in (x.get('analysis') or {}).get('kill_criteria') or [] if str(c).strip()]
    if custom: return _one_line(custom[0],80)
    if readiness_of(x)=='decision':
        return '若预算归属、采购时点或验收标准不成立，否决该机会。'
    gaps=[g for g in (x.get('analysis') or {}).get('gaps') or []
          if isinstance(g,dict) and g.get('missing')]
    if gaps:
        return f'若「{_one_line(gaps[0]["missing"],36)}」在验证期内无法确认，停止投入并降级观察。'
    return '若 2 周内没有独立来源或付费证据，停止投入并降级观察。'


def _next_step(x):
    for action in (x.get('analysis') or {}).get('actions') or []:
        if not isinstance(action,dict): continue
        step=_one_line(action.get('step'),64)
        if not step: continue
        done=_one_line(action.get('done_when'),64)
        return step, done
    return '', ''


def _judgment_pool(items):
    """Items that may lead: only decision-grade or validation-grade signals.

    A single forum post, a product launch or a high editorial score with no located
    evidence is not a key judgment. It stays visible in the monitor layer instead.
    """
    return sorted([x for x in _shown(items) if readiness_of(x) in {'decision','validation'}],key=_pool_key)


def _decision_label(x):
    ready=readiness_of(x)
    if ready=='decision': return '进入投入/不投入决策'
    if ready=='validation': return '限时验证（默认 2 周），不做投入'
    return '维持监测'


def _key_judgments(items):
    """Three to five decision-relevant conclusions, each with a stop condition."""
    ranked=_judgment_pool(items)[:KJ_LIMIT]
    lines=[]
    if not ranked:
        visible=sorted(_shown(items),key=_pool_key)
        lines.append('  本期没有达到验证级的判断：没有一条同时具备商业信号、可定位证据和可执行路径。')
        if visible:
            lines.append('  以下为观察级线索，仅用于监测，不构成建议：')
            for x in visible[:3]:
                lines.append(f'    · {_one_line(_action_title(x),48)}（{readiness_reason(x)}）')
        else:
            lines.append('  本期没有入选条目，无法形成判断。')
        return lines
    for i,x in enumerate(ranked,1):
        summary=_one_line(strip_field_prefix((x.get('analysis') or {}).get('summary_zh')) or x.get('title',''),160)
        step,done=_next_step(x)
        lines+=[f'  KJ{i}｜{_action_title(x)}  [{READINESS_LABEL[readiness_of(x)]}]',
                f'       判断：{summary}',
                f'       依据：{_evidence_basis(x)}',
                f'       就绪度：{readiness_reason(x)}']
        implication=_implication(x)
        if implication: lines.append(f'       业务含义：{implication}')
        lines.append(f'       影响（so what）：{decision_implication(x)}')
        lines.append(f'       决策建议：{_decision_label(x)}')
        why_now=str((x.get('analysis') or {}).get('why_now') or '').strip()
        if why_now and why_now.lower() not in {'unknown','none','n/a','无','未知'}:
            lines.append(f'       时效性：{why_now}')
        fit=_capability_fit(x)
        if fit: lines.append(f'       能力匹配：{fit}')
        lines.append(f'       停止条件：{_stop_condition(x)}')
        if step:
            lines.append(f'       下一步：{step}'+(f'（完成标准：{done}）' if done else ''))
        records=x.get('validation') or []
        if records:
            latest=records[0]
            lines.append(f"       验证记录：{VALIDATION_KIND_LABEL.get(latest.get('kind'),latest.get('kind') or '')}"
                         f" / {VALIDATION_RESULT_LABEL.get(latest.get('result'),latest.get('result') or '')}"
                         + (f" · {_one_line(latest.get('note'),48)}" if latest.get('note') else ''))
        lines.append(f'       置信度：{_confidence(x)}')
    counts=_readiness_counts(items)
    rest=len(_shown(items))-len(ranked)
    if rest>0:
        extra=max(0,counts['validation']-len(ranked))
        if extra:
            lines.append(f'  另有 {rest} 条未进入判断层（验证级 {extra} 条受条数上限、'
                         f'观察级 {counts["monitor"]} 条），保留在附录 A 供追溯。')
        else:
            lines.append(f'  另有 {counts["monitor"]} 条观察级条目未进入判断层，保留在附录 A 供追溯。')
    return lines

VALIDATION_KIND_LABEL={'interview':'访谈','pricing':'定价/付费','buyer':'买方','decision':'决策','other':'其他'}
VALIDATION_RESULT_LABEL={'supports':'支持','contradicts':'反证','unknown':'未知'}


def _validation_rows(items):
    rows=[]
    for x in _judgment_pool(items)[:6]:
        for record in (x.get('validation') or [])[:2]:
            rows.append((_one_line(_action_title(x),56),
                         VALIDATION_KIND_LABEL.get(record.get('kind'),record.get('kind') or ''),
                         VALIDATION_RESULT_LABEL.get(record.get('result'),record.get('result') or ''),
                         _one_line(record.get('note'),56) or '—',
                         str(record.get('recorded_at') or '')[:10]))
    return rows


ACTION_WHEN={'verify_fact':'本周','contact_sales':'2 周内','test_product':'2-4 周',
             'make_decision':'本期复盘前','monitor_trend':'持续'}

def _next_actions(items):
    """The actions the analysis already proposed, with a suggested time box.

    Nothing is invented for the table. Each row cites the key judgment it serves (KJ1)
    rather than repeating that judgment's full sentence.
    """
    pool=_judgment_pool(items)
    kj={id(x):i for i,x in enumerate(pool[:KJ_LIMIT],1)}
    rows=[]; seen=set()
    for x in pool:
        basis=f'KJ{kj[id(x)]}' if id(x) in kj else _one_line(x.get('title',''),56)
        for action in (x.get('analysis') or {}).get('actions') or []:
            if not isinstance(action,dict): continue
            step=_one_line(action.get('step'),70)
            if not step or step in seen: continue
            seen.add(step)
            kind=str(action.get('kind') or '')
            rows.append((step,_one_line(action.get('done_when'),50) or '—',basis,
                         ACTION_WHEN.get(kind,'待定'),'待指派'))
            if len(rows)>=ACTION_LIMIT: return rows
    return rows

def _hypotheses(items):
    """Inferences the analysis supports but has not verified. They stay labelled as such."""
    rows=[]
    for x in (_judgment_pool(items) or sorted(_shown(items),key=_order_key))[:KJ_LIMIT]:
        for inf in (x.get('analysis') or {}).get('inferences') or []:
            if not isinstance(inf,dict) or inf.get('status')!='supported': continue
            text=_one_line(inf.get('text'),110)
            if not text: continue
            rows.append((text,_basis_label(inf),_confidence_label(inf.get('confidence')),
                         _one_line(x.get('title',''),56)))
            if len(rows)>=4: return rows
    return rows

def _risk_rows(items,stats=None):
    """A risk register a reader can act on: risk, trigger, impact, response."""
    rows=[]
    visible=_shown(items)
    single=[x for x in visible if _market(x)=='single_source']
    if single:
        rows.append((f'单一来源（{len(single)} 条）','没有第二个独立来源',
                     '不能当作已验证结论，也不能支持投入决策','先找第二来源或买方确认'))
    strong=sum(1 for x in visible if _pay_evidence(x) in PAY_STRONG)
    if visible and strong==0:
        rows.append(('无付费或采购证据','未出现预算、价格或采购记录',
                     '不能证明有人愿意为解决方案付费','限时验证付费意愿与预算归属'))
    unlocated=sum(1 for x in items for f in (x.get('analysis') or {}).get('facts') or []
                  if isinstance(f,dict) and f.get('status')!='located')
    if unlocated:
        rows.append((f'引文未定位（{unlocated} 条事实）','引文在原文中找不到',
                     '已从事实层移出，不能作为依据','回查原文或降到推断层'))
    shown_gaps=0
    for x in sorted(visible,key=_order_key):
        gaps=[g for g in (x.get('analysis') or {}).get('gaps') or []
              if isinstance(g,dict) and g.get('missing')]
        if not gaps: continue
        gaps=gaps[0]
        rows.append((f'证据缺口：{_one_line(x.get("title",""),48)}',
                     _one_line(gaps.get('missing'),44),
                     _one_line(gaps.get('why_it_matters'),44) or '会影响判断是否成立',
                     _one_line(gaps.get('how_to_close'),44) or '补充一手来源或访谈'))
        shown_gaps+=1
        if shown_gaps>=3: break
    if not rows:
        rows.append(('未记录到反证','当前证据没有被检验','不等于证据可靠','继续监测并主动寻找反证'))
    return rows

def _risks(items):
    """Text bullet view of the same risk register."""
    return [f'{risk}：{impact}；触发条件：{trigger}；应对：{response}'
            for risk,trigger,impact,response in _risk_rows(items)]


def _quantified_text(x):
    claims=[c for c in (x.get('analysis') or {}).get('claims') or [] if isinstance(c,dict)]
    numbers=[c for c in claims if c.get('value_num') is not None]
    if not numbers: return '无商业量化（仅定性）'
    first=numbers[0]
    detail=_one_line(first.get('value_text') or first.get('predicate') or '',40)
    return f'{len(numbers)} 条文中数字'+(f'（如 {detail}）' if detail else '')


def _verification_rows(items):
    """The validation ledger: what is ready, what is missing, how it closes, when to stop."""
    rows=[]
    for x in _judgment_pool(items)[:6]:
        gaps=[g for g in (x.get('analysis') or {}).get('gaps') or []
              if isinstance(g,dict) and g.get('missing')]
        gap=gaps[0] if gaps else {}
        rows.append((_one_line(_action_title(x),60),READINESS_LABEL[readiness_of(x)],
                     _quantified_text(x),
                     _one_line(gap.get('missing'),56) or '未记录关键缺口',
                     _one_line(gap.get('how_to_close'),60) or '补充一手来源或访谈',
                     _one_line(_stop_condition(x),64)))
    return rows


def _watch_rows(items):
    """Watch-list rows: subject, the trigger that would change the judgment, current score."""
    rows=[]
    # An executive watch list is a short list; the appendix keeps the rest.
    for x in sorted([i for i in _shown(items) if i.get('status')=='watch'],key=_order_key)[:6]:
        gaps=[g for g in (x.get('analysis') or {}).get('gaps') or []
              if isinstance(g,dict) and g.get('missing')]
        missing=_one_line(gaps[0].get('missing'),56) if gaps else ''
        trigger=f'一旦确认：{missing}' if missing else '出现独立来源或付费证据'
        rows.append((_one_line(x.get('title',''),56),trigger,
                     f"{x.get('score',0)}/100"))
    return rows

REPORT_APPENDICES=(('appendix_d','四、附录 D · 机会与验证（下游：投资/创业，经核实后使用）'),
                  ('appendix_a','五、附录 A · 条目明细（可追溯证据）'),
                  ('appendix_b','六、附录 B · 未纳入与失败'),
                  ('appendix_c','七、附录 C · 来源与数据源'))

# The intelligence lead is organised by mainline, not by opportunity lane: a personal
# intelligence station asks "what deserves long-term attention", not "who will pay".
INTEL_LEAD_LINES=(POLICY,MACRO,INDUSTRY,NEWS,CORP,TECH)


def _angles(x):
    """Which perspective a source brings: official, media, or market. Deterministic."""
    cls=x.get('classification') or {}; q=str(cls.get('source_quality') or '')
    lines=set(lines_of(x))
    tags=[]
    if q in {'first_party','official_primary'} and lines & {POLICY,MACRO,CORP,INDUSTRY}:
        tags.append('官方')
    if q=='secondhand_report' or x.get('discovery'):
        tags.append('媒体')
    if lines & {CORP} or x.get('youtube'):
        tags.append('市场')
    if not tags:
        tags.append('研究/社区')
    return tags


def _verified_label(x):
    records=x.get('validation') or []
    if any(r.get('result')=='contradicts' for r in records): return '被反证'
    if any(r.get('result')=='supports' for r in records): return '已核实'
    return '未核实'


_FIELD_PREFIX_RE = re.compile(
    r'^(?:【(?:核心事实|商业与认知启示|商业启示|认知启示|核心洞察|洞察|一句话结论)】\s*)+'
    r'|^(?:(?:核心事实|商业与认知启示|商业启示|认知启示|核心洞察)\s*[：:]\s*)+'
)


def strip_field_prefix(value):
    """Remove duplicated field labels that an LLM echoed from prompt instructions."""
    text = str(value or '').strip()
    while text:
        cleaned = _FIELD_PREFIX_RE.sub('', text, count=1).strip()
        if cleaned == text:
            break
        text = cleaned
    return text


def _clean_meta(value):
    text=strip_field_prefix(value)
    return '' if text.lower() in {'unknown','none','n/a','无','未知'} else text


def long_term_themes(items):
    """One row per (mainline, event): the long-term attention board, deterministic."""
    themes=[]
    for line in INTEL_LEAD_LINES:
        group=[x for x in _shown(items) if line in set(lines_of(x))]
        reps,_siblings=group_by_event(group)
        for x in sorted(reps,key=_order_key)[:3]:
            a=x.get('analysis') or {}
            gaps=[g for g in a.get('gaps') or []
                  if isinstance(g,dict) and g.get('missing')]
            trigger=_one_line(gaps[0].get('missing'),56) if gaps else '出现独立来源或付费/政策落地证据'
            acts=a.get('actions') or []
            kc=[str(c).strip() for c in (a.get('kill_criteria') or []) if str(c).strip()]
            action=(f"{acts[0].get('step','')}（完成标准：{acts[0].get('done_when','')}）"
                    if acts and isinstance(acts[0],dict) else '维持监测，不启动新动作。')
            stop=kc[0] if kc else (f'一旦确认：{gaps[0].get("missing","")}' if gaps else '')
            themes.append({'line':line,'title':_action_title(x) or _one_line(x.get('title',''),56),
                           'summary':_one_line(strip_field_prefix(a.get('summary_zh')),240),
                           'so_what':_clean_meta(a.get('so_what')),'why_now':_clean_meta(a.get('why_now')),
                           'action':action,'stop':stop,'readiness':readiness_of(x),'market':_market(x),
                           'angles':_angles(x),'evidence':_evidence_text(x),
                           'verified':_verified_label(x),'trigger':trigger,
                           'source':x.get('source_name','Unknown'),'url':x.get('url',''),
                           'score':x.get('score',0)})
    return themes


def intelligence_headline(items,stats):
    """Governing message for a personal intelligence station; failure/coverage first."""
    if stats.get('sample_mode'): return '本页仅展示报告结构与评分流程，不形成真实情报判断。'
    base=headline_notice(stats)
    fetched=stats.get('fetched',stats.get('article_count',0))
    analyzed=stats.get('analyzed',stats.get('analyzed_count',0))
    failed=stats.get('failed',stats.get('error_count',0))
    if not fetched: return base+'本轮未获取到新内容，无法形成情报判断。'
    if analyzed==0 and failed>0: return base+'本轮分析未完成，暂不形成情报判断。'
    if analyzed==0 and stats.get('skipped',0)>0:
        return base+'本轮没有新增分析任务，结论沿用已有结果；不代表没有机会。'
    themes=long_term_themes(items)
    deferred=_deferred(items)
    if not themes and deferred and not _shown(items):
        return base+f'本期有 {len(deferred)} 条达到观察或验证门槛，但受来源单期配额限制未进入阅读区，详见附录。'
    if not themes:
        return base+'本期没有形成可跟踪的政策/产业/市场主题；维持观察，不据此投入。'
    counts=Counter(t['line'] for t in themes)
    top='、'.join(INTELLIGENCE_LINE_LABEL[l] for l,_ in counts.most_common(3))
    return base+f'本期长线关注 {len(themes)} 个主题，集中于{top}；先核实再用于投资/低成本创业决策。'


def intelligence_note(items):
    shown=_shown(items)
    if not shown: return f'本期没有条目进入观察区（共分析 {len(items)} 条）。'
    angles=Counter(a for x in shown for a in _angles(x))
    parts=[f'本期入选 {len(shown)} 条：'+'，'.join(f'{k} {v}' for k,v in angles.items())+'。']
    single=sum(1 for x in shown if _market(x)=='single_source')
    if single: parts.append(f'其中 {single} 条为单一来源，只作线索，不作已核实结论。')
    parts.append('官方口径需与独立媒体/市场反应对照后再采信；未核实不作为投入依据。')
    return ' '.join(parts)


def integration_lines(items,stats):
    """Section 2 body: per-mainline themes with angles, verification and a long-term trigger."""
    themes=long_term_themes(items)
    if not themes:
        return ['  本期没有形成可跟踪的政策/产业/市场主题；维持观察。']
    byline={}
    for t in themes: byline.setdefault(t['line'],[]).append(t)
    lines=[]
    for line in INTEL_LEAD_LINES:
        group=byline.get(line) or []
        if not group: continue
        lines.append(f'  【{INTELLIGENCE_LINE_LABEL[line]}】')
        for t in group:
            cross='多Angle对照' if len(t['angles'])>=2 else '单一Angle，待独立对照'
            lines.append(f'   · {t["title"]}')
            lines.append(f'     角度：{"、".join(t["angles"])}（{cross}） · 证据：{t["evidence"]} · 核实：{t["verified"]}')
            lines.append(f'     长线触发：{t["trigger"]}')
            lines.append(f'     来源：{t["source"]} · {t["url"]}')
    return lines


def appendix_note(items,stats):
    """One compact line replacing the appendices in the email edition.

    The counts stay visible so an excluded item never disappears silently, but the
    traceability detail is stored in SQLite and the archive instead of being mailed.
    """
    shown=_shown(items); deferred=_deferred(items)
    filtered=[x for x in items if x.get('status')=='filtered']
    representatives,_siblings=group_by_event(shown)
    parts=[f'条目明细 {len(representatives)} 条']
    if deferred: parts.append(f'未纳入分发 {len(deferred)} 条')
    if filtered: parts.append(f'已过滤 {len(filtered)} 篇')
    if stats.get('watchlist'): parts.append('弱信号另行保留在库中')
    issues=len(stats.get('source_issues') or [])
    unresolved=int(stats.get('unresolved_sources') or 0)
    if issues or unresolved: parts.append(f'来源审计问题 {issues+unresolved} 项')
    return ('本次邮件只发送结论与证据方法部分；完整附录（'
            + ' · '.join(parts)
            + '）已写入本地数据库与归档报告，可追溯引文与未纳入条目请到管理台“日志与报告”查看完整版。')


def split_report(body):
    """Split a rendered report into its brief and the three appendix sections.

    Email uses the brief; SQLite keeps the appendices keyed by report hash so traceability
    survives archive cleanup. Returns (brief, [(kind,title,text), ...]).
    """
    lines=body.splitlines(); marks=[]
    for kind,title in REPORT_APPENDICES:
        for i,line in enumerate(lines):
            if line.strip()==title:
                marks.append((i,kind,title)); break
    if not marks: return body, []
    brief='\n'.join(lines[:marks[0][0]]).rstrip()
    sections=[]
    for n,(i,kind,title) in enumerate(marks):
        end=marks[n+1][0] if n+1<len(marks) else len(lines)
        sections.append((kind,title,'\n'.join(lines[i:end]).rstrip()))
    return brief,sections


def _opportunity_lines(items,stats):
    """Demoted downstream layer: opportunity / readiness / validation.

    Kept intact for the investment / low-cost-entrepreneurship path, but only usable after
    verification; it no longer leads the brief. Sub-headings carry no section numbers.
    """
    lines=['  说明：本附录为下游机会层，只有经核实（买方/付费/独立来源）后才用于投资或低成本创业建议；当前不作为投入依据。']
    lines+=['','  关键判断',
            '  按可执行性、通道与信号分排序；每条只回答一个问题：这条信息是否改变我们的行动。',
            '  就绪度口径：决策级=明确预算 + E2 + 可定位事实 + 可执行；验证级=商业信号 + E1/E2 +'
            ' 可定位事实 +（可执行或重复痛点）；其余为观察级。']
    lines+=_key_judgments(items)
    actions=_next_actions(items)
    readiness=_readiness_counts(items)
    lines+=['','  建议行动与验证台账','   决策选项：']
    if readiness['decision']:
        lines+=['   A. 进入决策（建议）：对决策级信号作投入/不投入判断，并确认预算归属与采购时点。',
                '   B. 仅验证：先补齐独立来源与验收标准。',
                '   C. 维持监测：不投入。']
    elif readiness['validation']:
        lines+=[f'   A. 批准验证（建议）：{readiness["validation"]} 条验证级候选'
                + ('进入限时验证（2 周）' if readiness['validation']==1 else '各限时 2 周')
                + '，先确认付费意愿与独立来源。',
                '   B. 仅监测：不投入，等待下一期。',
                '   C. 放弃本期候选。']
    else:
        lines+=['   A. 维持监测（建议）：本期没有验证级候选。',
                '   B. 扩大来源或提高抓取量，等待下一期。']
    if actions:
        lines.append('   序号  行动 | 完成标准 | 依据 | 建议时限 | 负责人')
        for i,(step,done,base,when,owner) in enumerate(actions,1):
            lines.append(f'   {i}. {step}')
            lines.append(f'      完成标准：{done} · 建议时限：{when} · 负责人：{owner}')
            lines.append(f'      依据：{base}')
    else:
        lines.append('   本期没有达到可执行程度的条目；维持监测，不启动新动作。')
    ledger=_verification_rows(items)
    lines+=['','   验证台账（候选 / 就绪度 / 已量化 / 关键缺口 / 关闭方式 / 停止条件）']
    if ledger:
        lines.append('   候选 | 就绪度 | 已量化 | 关键缺口 | 关闭方式 | 停止条件')
        for row in ledger:
            lines.append('   '+' | '.join(row))
        lines.append('   注：已量化指文中出现的数字（技术/运营事实），不是市场规模或收入预测；商业量化缺口见“关键缺口”。')
    else:
        lines.append('   本期没有进入验证级的候选。')
    validation=_validation_rows(items)
    if validation:
        lines+=['','   验证记录（最近）：','   候选 | 类型 | 结果 | 说明 | 记录时间']
        for row in validation:
            lines.append('   '+' | '.join(row))
    hypotheses=_hypotheses(items)
    lines+=['','  待验证假设','   以下是分析给出、但尚未被证据支持的推断。不作为结论使用。']
    if hypotheses:
        for i,(text,basis,conf,title) in enumerate(hypotheses,1):
            lines.append(f'   H{i}｜{text}')
            lines.append(f'      依据 {basis} · 置信度 {conf} · 出自《{title}》')
    else:
        lines.append('   无。')
    lines+=['','  风险与反证','   风险 | 触发条件 | 影响 | 应对']
    for row in _risk_rows(items):
        lines.append('   '+' | '.join(row))
    watch=_watch_rows(items)
    lines+=['','  监测清单']
    if watch:
        lines.append('   主题 | 触发条件 | 当前评分')
        for topic,trigger,score in watch:
            lines.append(f'   {topic} | {trigger} | {score}')
    else:
        lines.append('   本期没有需要单独设触发条件的观察项。')
    return lines


def _methods_lines(items,stats):
    """Basis of preparation, shared by the lead and reusable across editions."""
    fetched=stats.get('fetched',stats.get('article_count',0)); new=stats.get('new',0)
    queued=stats.get('queued',stats.get('analyzed_count',0)); analyzed=stats.get('analyzed',stats.get('analyzed_count',0))
    failed=stats.get('failed',stats.get('error_count',0)); skipped=stats.get('skipped',0)
    counts=stats.get('counts') or _counts(items); strong=sum(1 for x in items if _pay_strong(x))
    shown=_shown(items); deferred=_deferred(items)
    lines=[]
    funnel_line=' → '.join(f'{k} {v}' for k,v in funnel(stats))
    lines.append(f'   漏斗：{funnel_line}')
    if stats.get('render_only'):
        lines.append(f'   报告来源：基于数据库已保存的 {len(items)} 条分析重新生成（未重新调用模型）。')
    else:
        lines.append(f"   运行统计：获取 {fetched} | 新增 {new} | 内容更新 {stats.get('updated',0)} | 进入分析 {queued} | 成功 {analyzed} | 失败 {failed} | 已有结果跳过 {skipped} | 重复事件 {stats.get('duplicate_events',0)}")
    disclosed=disclosure(stats)
    if disclosed: lines.append(f'   运行完整性：{disclosed}')
    lanes=lane_breakdown(items)
    if lanes:
        lines.append('   通道分布：'+'，'.join(f"{LANE_LABEL[r['lane']]} 入选 {r['shown']} · 分析 {r['items']}" for r in lanes))
    lines.append(f"   入选分布：优先验证：{counts['priority']} · 持续观察：{counts['watch']}"
                 f" · 未纳入分发：{len(deferred)} · 明确付费证据：{strong}")
    rc=_readiness_counts(items)
    lines.append(f"   决策就绪度：决策级 {rc['decision']} · 验证级 {rc['validation']} · 观察级 {rc['monitor']}")
    markets=Counter(_market(x) for x in shown)
    lines.append('   证据独立性：'+('，'.join(f"{MARKET_LABEL.get(k,k)} {v}" for k,v in markets.items()) or '无'))
    ev=evidence_breakdown(items)
    lines.append('   证据强度：'+('，'.join(f"{STATE_LABEL.get(e['state'],e['state'])} {e['count']}" for e in ev) or '无'))
    present={_state(x) for x in items}
    meanings=[STATE_MEANING[st] for st in EVIDENCE_STATES if st in present and st in STATE_MEANING]
    if meanings: lines.append('   证据口径：'+' '.join(meanings))
    window=stats.get('sample_window')
    if window:
        lines.append(f"   样本窗口：{window.get('since') or '(无下界)'} 至 {window.get('until') or '(无上界)'} UTC"
                     f"（池 {window.get('pool')} → 窗口内 {window.get('in_window')} → 取 {window.get('sampled')}）")
    lines.append('   '+denominator_note(stats))
    evs=[e for x in items for e in (x.get('evidence') or [])]
    unlocated=sum(1 for e in evs if e.get('field')=='unlocated')
    lines.append(f'   引文定位：{len(evs)-unlocated} 条可定位 · {unlocated} 条无法在原文中定位')
    pipeline=stats.get('pipeline')
    if pipeline:
        steps=pipeline.get('steps') or {}
        ok=sum(1 for value in steps.values() if value.get('ok'))
        lines.append(f"   统一管线：{pipeline.get('status','')} · {ok}/{len(steps)} 步成功"
                     + (f" · 阻断：{','.join(pipeline.get('blocking_failures') or [])}" if pipeline.get('blocking_failures') else '')
                     + (f" · 警告：{','.join(pipeline.get('warnings') or [])}" if pipeline.get('warnings') else ''))
    lines.append(f"   分析记录：模型 {stats.get('model') or '未记录'} · 提示词 v{stats.get('prompt_version') or '未记录'}（{stats.get('prompt_hash') or 'hash未记录'}）· 规则 {stats.get('rules_version','v2')}")
    lines.append('   局限：本报告只覆盖已成功分析的条目；单一来源、未定位引文与未验证推断均已逐条标注，不构成对营收、市场规模或法律许可的结论。')
    lines.append('   外部对标：本期未做竞品/替代方案对照、市场规模测算与财务测算；这些是投入决策前必须补齐的外部数据。')
    yt=stats.get('youtube') or {}
    if yt:
        lines.append(f"   YouTube 字幕：候选 {yt.get('candidates',0)} · 选取 {yt.get('selected',0)}"
                     f" · 抓取 {yt.get('fetched',0)} · 分析 {yt.get('analyzed',0)}"
                     f" · 跳过 {sum((yt.get('skipped_reason') or {}).values())} 篇。字幕为人工/自动字幕节选，未核对讲话人，按 E1 上限处理。")
    disc=stats.get('discovery') or {}
    if disc:
        providers='，'.join(f'{k} {v}' for k,v in (disc.get('providers') or {}).items()) or '无'
        lines.append(f"   公开检索：查询 {disc.get('queries',0)} · 候选 {disc.get('candidates',0)}"
                     f" · 入选 {disc.get('selected',0)} · 页面抓取 {disc.get('page_fetched',0)}"
                     f"（跳过 {disc.get('page_skipped',0)}）· 来源 {providers}。只使用公开 RSS/API 与 robots 允许的页面；标题/摘要可能不完整。")
    if stats.get('period_report_error'):
        lines.append(f"   周期报告：生成失败（{stats['period_report_error']}），已保留日报正常发布。")
    return lines


_DOMAIN_LINE_LABEL = {
    POLICY: '政策监管',
    MACRO: '宏观经济',
    CORP: '企业动态',
    INDUSTRY: '行业趋势',
    NEWS: '国际动态',
    TECH: '技术与商业',
}

_CATEGORY_LABEL = {
    'customer_pain': '用户痛点',
    'small_business': '独立商业',
    'market_change': '市场变化',
    'service_opportunity': '服务机会',
    'distribution': '分发渠道',
}


def _email_domain_label(x):
    for line in lines_of(x):
        if line in _DOMAIN_LINE_LABEL:
            return _DOMAIN_LINE_LABEL[line]
    cat = str((x.get('analysis') or {}).get('category') or '').strip()
    return _CATEGORY_LABEL.get(cat, '综合信号')


_NOISE_PHRASES = (
    '纯公告无数据', '纯发布公告', '无实质技术或产业增量', '无实质数据与商业增量',
    '无任何指标数值', '未披露技术细节与金额', '没有具体方案，也没有数据',
    '没有方案、数据或产品变化', '没有任何数据与方案',
    '仅发布解读标题', '未披露任何可量化项目与投入', '纯标题无正文',
)
_PREVIEW_DOMAINS = ('ons.gov.uk', 'census.gov')
_NARROW_FORUM_SOURCES = ('salome forum', 'paraview forum', 'simscale forum', 'precice forum')


def _is_email_noise(x):
    a = x.get('analysis') or {}
    blob = ' '.join(str(a.get(k) or '') for k in ('so_what', 'summary_zh', 'action_title'))
    if any(phrase in blob for phrase in _NOISE_PHRASES):
        return True
    rel = str(a.get('relevance') or '').strip().lower()
    if rel == 'none':
        return True
    url = str(x.get('url') or '').lower()
    if any(dom in url for dom in _PREVIEW_DOMAINS) and not (a.get('claims') or []):
        return True
    return False


_STOP_WORDS = frozenset({
    'the', 'and', 'for', 'with', 'from', 'that', 'this', 'into', 'over', 'are', 'its', 'has',
    'have', 'was', 'were', 'been', 'new', 'how', 'why', 'what', 'who', 'can', 'will', 'not',
    'but', 'after', 'about', 'more', 'says', 'said', 'their', 'they', 'our', 'your', 'out',
    'now', 'first', 'most', 'all', 'one', 'two', 'using', 'via', 'than', 'when', 'where',
    'here', 'there', 'may', 'could', 'would', 'should', 'under', 'amid', 'news', 'blog',
})


def _story_signature(x):
    a = x.get('analysis') or {}
    text = f"{x.get('title') or ''} {a.get('action_title') or ''}"
    en = {w for w in re.findall(r'[a-z][a-z0-9]{2,}', text.lower()) if w not in _STOP_WORDS}
    cjk_chunks = re.findall(r'[\u4e00-\u9fff]{2,}', text)
    cjk = {chunk[i:i + 2] for chunk in cjk_chunks for i in range(len(chunk) - 1)}
    return en, cjk


def _same_story(sig_a, sig_b):
    en_a, cjk_a = sig_a
    en_b, cjk_b = sig_b
    if en_a and en_b:
        inter = len(en_a & en_b)
        union = len(en_a | en_b)
        if inter >= 3 and (inter / union) >= 0.35:
            return True
    if cjk_a and cjk_b:
        inter = len(cjk_a & cjk_b)
        union = len(cjk_a | cjk_b)
        if inter >= 5 and (inter / union) >= 0.35:
            return True
    return False


def _pub_date_label(x):
    raw = str(x.get('published') or '').strip()
    m = re.match(r'^(\d{4}-\d{2}-\d{2})', raw)
    return m.group(1) if m else ''


def _dedupe_email_candidates(ranked):
    """Collapse near-duplicate coverage of the same story so one event does not take two email slots."""
    kept = []
    sigs = []
    extras = []
    merged_count = 0
    for x in ranked:
        sig = _story_signature(x)
        matched = None
        for idx, existing_sig in enumerate(sigs):
            if _same_story(sig, existing_sig):
                matched = idx
                break
        if matched is not None:
            merged_count += 1
            src = str(x.get('source_name') or '').strip()
            rep_src = str(kept[matched].get('source_name') or '').strip()
            if src and src != rep_src and src not in extras[matched]:
                extras[matched].append(src)
        else:
            kept.append(x)
            sigs.append(sig)
            extras.append([])
    return kept, extras, merged_count


def _is_narrow_engineering(x):
    src = str(x.get('source_name') or '').strip().lower()
    return any(s in src for s in _NARROW_FORUM_SOURCES)


def _t1_insight(x):
    a = x.get('analysis') or {}
    so_what = _clean_meta(a.get('so_what'))
    if so_what:
        return so_what
    comm = _clean_meta(a.get('commercial_signal'))
    return comm


# Editorial safeguards for older analyses and occasional verbose model output.
_OVERREACH = re.compile(r'确定性需求|硬截止日|不可协商|行业基准|行业标准已|所有依赖|结构性监管收紧|续命|新咽喉|逼近临界点|大概率将|最应切入|标志性节点|监管推动|需(?:要)?调整.{0,32}监管要求')


def _located_lines(x):
    facts = (x.get('analysis') or {}).get('facts') or []
    return list(dict.fromkeys(line for f in facts if isinstance(f, dict) and f.get('status') == 'located'
                              and (line := _clean_meta(f.get('text')))))


def _email_copy(x, brief=False):
    a = x.get('analysis') or {}
    title = _clean_meta(a.get('action_title')) or str(x.get('title') or '').strip()
    summary = _clean_meta(a.get('summary_zh'))
    facts = _located_lines(x)
    if facts:
        # Prefer the statement that actually shares the headline's figures and terms.
        # Keep its entire wording; a matching number alone is not corroboration.
        def terms(text):
            words = re.findall(r'\d+(?:\.\d+)?%?|[a-zA-Z]{3,}', text.lower())
            return set(words + re.findall(r'(?=([\u4e00-\u9fff]{2}))', text))
        title_terms = terms(title)

        def overlap(text):
            return len(title_terms & terms(text))

        facts.sort(key=overlap, reverse=True)
        if brief and (len(summary) > 88 or _OVERREACH.search(title) or len(title) > 44):
            return facts[0], ''
        if _OVERREACH.search(title) or len(title) > 44:
            title = facts[0]
    if summary == title:
        summary = ''
    # Use whole attributed statements. Never cut off a unit or qualification.
    if facts and (not summary or len(summary) > (88 if brief else 140) or _OVERREACH.search(summary)):
        alternatives = [f for f in facts if f != title and f not in title]
        summary = next(iter(alternatives), '') if not brief or title not in facts else ''
    if brief:
        if not summary and not facts:
            summary = _clean_meta(a.get('so_what')) or _clean_meta(a.get('commercial_signal'))
        return title, summary if summary != title else ''
    insight = _t1_insight(x)
    label = '影响'
    if (not insight or len(insight) > 100 or _OVERREACH.search(insight)
            or insight in (title, summary)):
        gaps = [g for g in a.get('gaps') or [] if isinstance(g, dict)]
        insight = next((v for g in gaps if (v := _clean_meta(g.get('missing')))), '')
        label = '待确认'
    return title, summary, label, insight


def _email_basis(x):
    return {'summary': '据摘要', 'full_text': '据全文', 'title': '仅标题'}.get(x.get('evidence_level'), '')


def _cloud_usage_note(stats):
    rows = stats.get('cloud_usage') or []
    if not rows:
        return ''
    stages = []
    for stage, label in [('daily', '日报'), ('weekly', '周报')]:
        count = sum(r['stage'] == stage for r in rows)
        if count:
            stages.append(f'{label} {count} 次')
    totals = []
    for key, label in [('input_tokens', '输入'), ('output_tokens', '输出'),
                       ('cache_read_input_tokens', '缓存读'), ('cache_creation_input_tokens', '缓存写')]:
        values = [r[key] for r in rows if r.get(key) is not None]
        if key.startswith('cache_') and not sum(values):
            continue
        amount = f'{sum(values):,}' if values else '未知'
        if 0 < len(values) < len(rows):
            amount += '（部分未返回）'
        totals.append(f'{label} {amount}')
    return '云端 Token（' + ' · '.join(stages) + '）' + ' · '.join(totals)


def _email_note(stats, data):
    fetched = stats.get('fetched', stats.get('article_count', 0))
    analyzed = stats.get('analyzed', stats.get('analyzed_count', 0))
    deferred = f"因配额未纳入分发 {data['deferred_count']} 条。" if data['deferred_count'] else ''
    return (f"本期获取 {fetched} 篇，新分析 {analyzed} 篇，邮件选入 {len(data['t1']) + len(data['t2'])} 条。"
            f"{deferred}分析记录已归档至本地数据库。")


def _is_stale_for_email(x, date_label=None, stale_days=14):
    pub = _pub_date_label(x)
    if not pub or not date_label:
        return False
    try:
        pub_dt = datetime.strptime(pub, '%Y-%m-%d').date()
        ref_dt = datetime.strptime(str(date_label)[:10], '%Y-%m-%d').date()
    except ValueError:
        return False
    return (ref_dt - pub_dt).days > stale_days


def _is_cross_domain_pillar(x):
    """Macro, policy or industrial supply-chain signals that break an AI-only echo chamber."""
    return bool(set(lines_of(x)) & {MACRO, POLICY, INDUSTRY})


def _funnel_rank_key(x, date_label=None):
    a = x.get('analysis') or {}
    rel_rank = {'core': 0, 'adjacent': 1, 'peripheral': 2, 'none': 3}.get(
        str(a.get('relevance') or '').strip().lower(), 2
    )
    readiness_rank = {'decision': 0, 'validation': 1, 'monitor': 2}.get(readiness_of(x), 2)
    narrow_penalty = 1 if _is_narrow_engineering(x) else 0
    stale_penalty = 1 if _is_stale_for_email(x, date_label=date_label) else 0
    return (
        narrow_penalty,
        stale_penalty,
        rel_rank,
        readiness_rank,
        0 if x.get('status') == 'priority' else 1,
        -x.get('score', 0),
        x.get('title', ''),
    )


def _eligible_for_depth(x, date_label):
    if _is_narrow_engineering(x) or _is_stale_for_email(x, date_label=date_label):
        return False
    return readiness_of(x) in ('decision', 'validation') or x.get('status') == 'priority'


def email_funnel(items, t1_limit=3, t2_limit=5, max_per_source=2, date_label=None, cross_domain_target=2):
    """Three-tier funnel for the email edition: fresh AI/business/macro balance, zero empty-talk noise."""
    shown = _shown(items)
    reps, _siblings = group_by_event(shown)
    ranked = sorted(reps, key=lambda x: _funnel_rank_key(x, date_label=date_label))
    # Reject weak inputs before merging so they cannot displace a usable sibling
    # or be counted as an additional source.
    eligible = []
    for x in ranked:
        if _is_email_noise(x) or x.get('evidence_level') in ('none', 'title'):
            continue
        version = str((x.get('meta') or {}).get('prompt_version') or '')
        if version in ('10', '11') and not _located_lines(x):
            continue
        eligible.append(x)
    deduped, extra_sources_list, merged_count = _dedupe_email_candidates(eligible)
    t1_raw, t2_raw = [], []
    source_counts = {}
    deferred_by_diversity = []
    dropped_from_shown = merged_count + len(ranked) - len(eligible)
    clean_candidates = zip(deduped, extra_sources_list)

    # First pass: select T1 deep signals (strict priority/validation, fresh-first, source-capped).
    remaining = []
    for x, extra_srcs in clean_candidates:
        src_key = str(x.get('source_name') or '').strip().lower()
        is_t1 = _eligible_for_depth(x, date_label)
        if is_t1 and len(t1_raw) < t1_limit:
            if max_per_source and src_key and source_counts.get(src_key, 0) >= max_per_source:
                deferred_by_diversity.append((x, extra_srcs))
                continue
            t1_raw.append((x, extra_srcs))
            if src_key:
                source_counts[src_key] = source_counts.get(src_key, 0) + 1
        else:
            remaining.append((x, extra_srcs))

    # Reserve up to `cross_domain_target` total email slots for strong macro/policy/supply-chain
    # signals (core/adjacent, fresh) so the daily brief never degenerates into an AI-only feed.
    t1_cross = sum(1 for x, _ in t1_raw if _is_cross_domain_pillar(x))
    need_cross = max(0, min(t2_limit, cross_domain_target - t1_cross))
    cross_picks = []
    after_cross = []
    for x, extra_srcs in remaining:
        a = x.get('analysis') or {}
        rel = str(a.get('relevance') or '').strip().lower()
        src_key = str(x.get('source_name') or '').strip().lower()
        if (
            len(cross_picks) < need_cross
            and _is_cross_domain_pillar(x)
            and rel in ('core', 'adjacent')
            and not _is_stale_for_email(x, date_label=date_label)
            and not (max_per_source and src_key and source_counts.get(src_key, 0) >= max_per_source)
        ):
            cross_picks.append((x, extra_srcs))
            if src_key:
                source_counts[src_key] = source_counts.get(src_key, 0) + 1
        else:
            after_cross.append((x, extra_srcs))

    t2_general_limit = max(0, t2_limit - len(cross_picks))
    for x, extra_srcs in after_cross:
        src_key = str(x.get('source_name') or '').strip().lower()
        if max_per_source and src_key and source_counts.get(src_key, 0) >= max_per_source:
            deferred_by_diversity.append((x, extra_srcs))
            continue
        if len(t2_raw) < t2_general_limit:
            t2_raw.append((x, extra_srcs))
            if src_key:
                source_counts[src_key] = source_counts.get(src_key, 0) + 1
        else:
            dropped_from_shown += 1

    t2_raw.extend(cross_picks)

    # Backfill remaining slots only if cross-source candidates were insufficient.
    for x, extra_srcs in deferred_by_diversity:
        is_t1 = _eligible_for_depth(x, date_label)
        if is_t1 and len(t1_raw) < t1_limit:
            t1_raw.append((x, extra_srcs))
        elif len(t2_raw) < t2_limit:
            t2_raw.append((x, extra_srcs))
        else:
            dropped_from_shown += 1

    t1 = []
    for idx, (x, extra_srcs) in enumerate(t1_raw, 1):
        title, summary, label, insight = _email_copy(x)
        t1.append({
            'kj': idx,
            'domain': _email_domain_label(x),
            'title': title,
            'summary': summary,
            'insight': insight, 'label': label, 'basis': _email_basis(x),
            'readiness': readiness_of(x),
            'source': x.get('source_name', 'Unknown'),
            'extra_sources': extra_srcs,
            'published': _pub_date_label(x),
            'url': x.get('url', ''),
            'score': x.get('score', 0),
        })

    t2 = []
    for x, extra_srcs in t2_raw:
        headline, signal = _email_copy(x, brief=True)
        t2.append({
            'domain': _email_domain_label(x),
            'headline': headline,
            'signal': signal, 'basis': _email_basis(x),
            'source': x.get('source_name', 'Unknown'),
            'extra_sources': extra_srcs,
            'published': _pub_date_label(x),
            'url': x.get('url', ''),
            'score': x.get('score', 0),
        })

    deferred = _deferred(items)
    filtered = [x for x in items if x.get('status') == 'filtered']
    t3_count = len(filtered) + len(deferred) + dropped_from_shown
    return {
        't1': t1,
        't2': t2,
        't3_count': t3_count,
        'deferred_count': len(deferred),
        'filtered_count': len(filtered),
    }


def _email_headline(items, stats, funnel_data):
    if stats.get('sample_mode'):
        return '本页仅展示报告结构与三层漏斗流程，不形成真实判断。'
    fetched = stats.get('fetched', stats.get('article_count', 0))
    analyzed = stats.get('analyzed', stats.get('analyzed_count', 0))
    failed = stats.get('failed', stats.get('error_count', 0))
    if not fetched:
        return '本轮未获取到新内容，暂无新信号。'
    if analyzed == 0 and failed > 0:
        return '本轮分析未完成，请检查模型服务或运行日志。'
    t1, t2 = funnel_data['t1'], funnel_data['t2']
    carried = (analyzed == 0 and stats.get('skipped', 0) > 0)
    prefix = '本轮无新增分析，沿用最新结果；' if carried else ''
    if t1:
        topics = '、'.join(dict.fromkeys(x['domain'] for x in t1))
        return f'{prefix}本期关注{topics}。另有 {len(t2)} 条速览。' if t2 else f'{prefix}本期关注{topics}。'
    if t2:
        return f'{prefix}今日无深度拆解条目，精选 {len(t2)} 条商业与经济信号。'
    if funnel_data['deferred_count']:
        return f'本期有 {funnel_data["deferred_count"]} 条高分线索因来源单期配额未纳入邮件分发，可在本地管理台查看。'
    return '今日信源无值得展开的商业、AI 或宏观增量信号。'


def _format_email_source(item):
    parts = [item['source']]
    if item.get('basis'):
        parts.append(item['basis'])
    if item.get('extra_sources'):
        parts[0] += f"（另见 {'、'.join(item['extra_sources'][:2])}）"
    if item.get('published'):
        parts.append(item['published'])
    if item.get('url'):
        parts.append(item['url'])
    return ' · '.join(parts)


def _render_email_digest(items, stats, date_label):
    subject = f'Opportunity Radar｜个人情报简报｜{date_label}'
    fetched = stats.get('fetched', stats.get('article_count', 0))
    funnel_data = stats.get('edited_brief') or email_funnel(items, date_label=date_label)
    t1, t2 = funnel_data['t1'], funnel_data['t2']
    lines = [f'OPPORTUNITY RADAR · {date_label}', '=' * 64]
    if stats.get('sample_mode'):
        lines += ['', '【演示数据声明】以下内容为离线样例，仅用于展示版式与流程，不代表真实来源或真实结论。']
    disclosed = disclosure(stats)
    if disclosed:
        lines += ['', f'【运行完整性提醒】{disclosed}']
    lines += ['', f'今日导读：{_email_headline(items, stats, funnel_data)}']

    if t1:
        lines += ['', '一、 重点解读']
        for item in t1:
            lines.append(f"  {item['kj']}. [{item['domain']}] {item['title']}")
            if item['summary']:
                lines.append(f"     核心事实：{item['summary']}")
            if item['insight']:
                lines.append(f"     {item['label']}：{item['insight']}")
            lines.append(f"     来源：{_format_email_source(item)}")

    if t2:
        lines += ['', ('二' if t1 else '一') + '、 商业与经济速览']
        for item in t2:
            loc = _format_email_source(item)
            if item['signal']:
                lines.append(f"  · {item['headline']}：{item['signal']}（{loc}）")
            else:
                lines.append(f"  · {item['headline']}（{loc}）")

    lines += ['', _email_note(stats, funnel_data)]
    if note := _cloud_usage_note(stats):
        lines.append(note)
    return subject, '\n'.join(lines)


def render_digest(items,stats,date_label=None,include_appendix=True):
    """Consulting-format brief: answer first, then the few judgments that carry it.

    The email edition (`include_appendix=False`) uses the 3-tier funnel (`email_funnel`)
    and strips machine audit logs; the full edition keeps all appendices for local audit.
    """
    date_label=date_label or datetime.now().astimezone().strftime('%Y-%m-%d')
    if not include_appendix:
        return _render_email_digest(items, stats, date_label)
    subject=f'Opportunity Radar｜个人情报简报｜{date_label}'
    fetched=stats.get('fetched',stats.get('article_count',0)); new=stats.get('new',0)
    queued=stats.get('queued',stats.get('analyzed_count',0)); analyzed=stats.get('analyzed',stats.get('analyzed_count',0))
    failed=stats.get('failed',stats.get('error_count',0)); skipped=stats.get('skipped',0)
    counts=stats.get('counts') or _counts(items); strong=sum(1 for x in items if _pay_strong(x))
    shown=_shown(items); deferred=_deferred(items)
    filtered=[x for x in items if x.get('status')=='filtered']
    coverage=stats.get('coverage')
    lines=[f'Opportunity Radar · 个人情报简报 · {date_label}','='*64]
    lines.append(f'报告编号 OR-{date_label.replace("-","")} · 生成于 {datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %Z")}')
    lines.append(f'数据基础：本轮获取 {fetched} 篇 · 新增分析 {analyzed} 篇'
                 + (f' · 已有结果跳过 {skipped} 篇' if skipped else '')
                 + (f' · 分析覆盖率 {coverage:.0%}' if isinstance(coverage,(int,float)) else '')
                 + f' · 入选 {len(shown)} 条')
    if stats.get('sample_mode'):
        lines += ['','【演示数据声明】以下内容为离线样例，仅用于展示版式与评分流程，不代表真实来源或真实商业机会。']

    lines += ['','一、执行摘要（情报主线）','  '+intelligence_headline(items,stats)]
    note=intelligence_note(items)
    if note: lines.append('  '+note)
    lines.append('  用途：经核实的政策/媒体/市场情报，服务长线投资与个人低成本创业；未核实不作为投入依据。')
    preview=long_term_themes(items)[:3]
    if preview:
        lines.append('  长线关注：')
        for i,t in enumerate(preview,1):
            lines.append(f'   {i}. {t["title"]}（{INTELLIGENCE_LINE_LABEL[t["line"]]}）')
    else:
        lines.append('  长线关注：本期没有形成可跟踪主题；观察级线索见附录。')

    lines += ['','二、情报整合与长线关注',
              '  按情报主线与事件整合；同一主题给出官方/媒体/市场角度与对照情况，并给长线触发条件。']
    lines += integration_lines(items,stats)

    lines += ['','三、证据与方法（Basis of preparation）']
    lines += _methods_lines(items,stats)

    lines += ['','四、附录 D · 机会与验证（下游：投资/创业，经核实后使用）']
    lines += _opportunity_lines(items,stats)

    lines += ['','五、附录 A · 条目明细（可追溯证据）']
    representatives,_siblings=group_by_event(shown)
    if representatives:
        for i,x in enumerate(sorted(representatives,key=_order_key),1):
            lines+=_card(i,x)
            lines+=event_summary_lines(x)
    else:
        lines+=['',empty_reason(stats)]

    lines += ['','六、附录 B · 未纳入与失败']
    if deferred:
        lines.append(f'   本期未纳入分发（来源单期配额）：{len(deferred)} 条。原始判断保留，不代表价值较低。')
        for x in sorted(deferred,key=lambda v:(-v.get('score',0),v.get('title',''))):
            lines.append(f"     - [{STATUS_LABEL.get(x.get('status'),x.get('status'))} · {x.get('score',0)}/100] {x.get('title','')}（{x.get('source_name','Unknown')}）")
    if filtered:
        for reason in REASON_LABEL:
            group=[x for x in filtered if x.get('filter_reason')==reason]
            if group:
                lines.append(f'   已过滤 · {REASON_LABEL[reason]}：{len(group)} 篇')
                lines+=[f"     - [{x.get('score',0)}/100] {x.get('title','')}" for x in group[:10]]
    if not deferred and not filtered:
        lines.append('   无。')

    lines += ['','七、附录 C · 来源与数据源']
    src=source_breakdown(items)
    if src:
        lines.append('   来源贡献（分析条目 / 可定位引文）：')
        for r in src:
            detail=f"可定位引文 {r['located']}/{r['evidence']}" if r['evidence'] else '无引文'
            lines.append(f"     {r['source']}：分析 {r['items']} 条 · {detail}")
    lines.append('   情报主线：'+(('，'.join(f"{INTELLIGENCE_LINE_LABEL.get(k,k)} {v}" for k,v in summarize(items))) or '无')+'。按来源声明统计，未声明来源计为 (undeclared)。')
    conflict_lines=stats.get('conflicts') or []
    if conflict_lines:
        lines.append('   数据冲突（记录，不判定对错）：')
        lines+=[f'     {line}' for line in conflict_lines]
    quality=Counter(_evidence_text(x) for x in items)
    lines.append('   数据质量：证据等级分布 '+(', '.join(f'{k} {v}' for k,v in quality.most_common()) or '无')+'。仅标题或无法定位的摘录不能作为已验证需求。')
    sync=stats.get('source_sync')
    if sync:
        rows=[f"{name} {row.get('status')}"+(f"（{row.get('reason')}）" if row.get('reason') else '')
              for name,row in (sync.get('sources') or {}).items()]
        lines.append(f"   外部数据源同步（{str(sync.get('started_at') or '')[:10] or '时间未记录'}）："+', '.join(rows)+'. 各源独立入库，不进入本报告的证据与主张。')
    watch_lines=_watch_lines(stats)
    lines+=watch_lines
    lines+=_source_audit_note(stats)
    lines.append(_rules_line(stats))
    lines.append('   免责声明：初筛分数只表示相对优先级；营收、利润、市场规模和法律许可等主张必须核对原始来源及独立证据。')
    return subject,'\n'.join(lines)

def _watch_lines(stats):
    """Everything the digest did not promote, still visible with its reason.

    A weak signal is not a fact and never enters the publication gate; it is kept so a
    later run, a corroborating source or a human reviewer can act on it.
    """
    watch=stats.get('watchlist')
    if not watch: return []
    limit=int(watch.get('limit') or 8)
    lines=['','   弱信号（保留在库中，不进入主阅读区）',
           '   口径：这些条目保留在库中并参与追溯，不进入主阅读区；弱信号不等于事实，也不计入发布门禁。']
    opps=watch.get('opportunities') or {}; opp_items=opps.get('items') or []
    records=int(opps.get('records') or opps.get('count') or 0)
    titles=int(opps.get('count') or 0)
    extra_note=(f"，原始 {records} 条记录（同一文章重分析会生成多条）" if records>titles else '')
    lines.append(f"   1. 低置信 Opportunity：{titles} 个标题{extra_note}"
                 '（仅 signal_detected，未经问题/买方/付费验证）')
    for item in opp_items[:limit]:
        dup=(f" · 同标题 {(item.get('duplicates') or 0)+1} 条" if item.get('duplicates') else '')
        lines.append(f"      - [{display.label(item.get('tier'),item.get('reason'))}] {item.get('title')}"
                     f"（confidence {float(item.get('confidence') or 0):.2f} · 追溯链接 {item.get('links')}{dup}）")
    if int(opps.get('count') or 0) > len(opp_items):
        lines.append(f"      - 另有 {int(opps.get('count') or 0)-len(opp_items)} 条，见归档 JSON")
    nums=watch.get('numeric_without_claims') or {}; num_items=nums.get('items') or []
    lines.append(f"   2. 有数字但未形成可核验主张：{int(nums.get('count') or 0)} 篇")
    for item in num_items[:limit]:
        lines.append(f"      - [{display.label(item.get('tier'),item.get('reason'))}] {item.get('title')}"
                     f"（数字候选 {item.get('candidates')} 个）")
    if int(nums.get('count') or 0) > len(num_items):
        lines.append(f"      - 另有 {int(nums.get('count') or 0)-len(num_items)} 篇，见归档 JSON")
    links=watch.get('candidate_links') or {}; link_items=links.get('items') or []
    lines.append(f"   3. 可能相关事件（未确认合并）：{int(links.get('count') or 0)} 对。未经确认，不作为同一事件")
    for item in link_items[:limit]:
        basis=item.get('basis') or ''
        lines.append(f"      - [{display.label(item.get('tier'),item.get('reason'))}] {item.get('left')} ↔ {item.get('right')}"
                     f"（依据 {basis} · {float(item.get('confidence') or 0):.2f}）")
    if int(links.get('count') or 0) > len(link_items):
        lines.append(f"      - 另有 {int(links.get('count') or 0)-len(link_items)} 对，见归档 JSON")
    cap=int(watch.get('cap_unprocessed') or 0)
    if cap:
        lines.append(f"   4. N0–N5 本轮上限外：{cap} 篇已分析文章未进入主张提取，下一轮继续（不是丢弃）。")
    return lines

def _rules_line(stats):
    lane_weights=stats.get('lane_weights') or {}
    lane_th=stats.get('lane_thresholds') or {}
    parts=[]
    for lane in LANES:
        w=lane_weights.get(lane)
        if not w: continue
        th=lane_th.get(lane) or {}
        wtxt=' · '.join(f'{WEIGHT_LABEL.get(k,k)} {v}' for k,v in w.items())
        parts.append(f"{lane} 通道 {wtxt}（优先 {th.get('priority',75)} / 观察 {th.get('watch',55)}）")
    if not parts:
        th=stats.get('thresholds') or {}
        return f"   评分规则：版本 {stats.get('rules_version','v2')} · 阈值 优先 {th.get('priority',75)} / 观察 {th.get('watch',55)}。初筛分数只表示相对优先级。"
    return (f"   评分规则：版本 {stats.get('rules_version','v2')}。"+'；'.join(parts)+
            '。初筛分数只表示相对优先级，不同通道之间不可直接比较。')

def _source_audit_note(stats):
    """Surface feed and evidence problems instead of quietly shrinking the report."""
    issues=stats.get('source_issues') or []
    unresolved=int(stats.get('unresolved_sources') or 0)
    rows=['','   来源审计：']
    if not issues and not unresolved:
        return rows+['     本轮没有登记层面的阻塞问题。']
    match=stats.get('source_match') or {}
    if stats.get('render_only') and match:
        rows.append(f"     旧记录来源匹配：按 ID {match.get('by_id',0)} 条 · 按名称 {match.get('by_name',0)} 条 · 未匹配 {match.get('unresolved',0)} 条 · 名称冲突 {match.get('ambiguous',0)} 个。")
    if unresolved:
        rows.append(f'     {unresolved} 条历史记录未匹配到来源登记：通道按内容判断，且不套用任何来源配额。')
    for issue in issues[:12]:
        rows.append(f"     [{issue.get('severity','info')}] {issue.get('source_id','')} · {issue.get('code','')}：{issue.get('message','')}")
    return rows
