from collections import Counter
from datetime import datetime, timedelta, timezone
import argparse, hashlib, json, logging, os, re, sqlite3, sys
from pathlib import Path
from .config import Settings, load_scoring, parse_backoff
from .digest import render_digest, empty_reason, split_report, _cloud_usage_note
from .email_sender import send_email, send_email_detailed, parse_recipients
from .freshrss_client import FreshRSSClient, ordered_feed_ids
from .render_html import render_html
from .scoring import score_article, RULES_VERSION, DEFAULT_LANE_WEIGHTS, DEFAULT_LANE_THRESHOLDS
from .lanes import LANES
from .source_policy import load_sources, is_approved
from . import display
from .store import Store
from .unified import SchemaVersionError, SCHEMA_VERSION as UNIFIED_SCHEMA_VERSION
from .analyzer import (PROMPT_VERSION, PROMPT_HASH, CONNECT_RESET, CONNECT_REFUSED,
                       TIMEOUT, UNKNOWN, analysis_input_hash)
from .source_audit import audit_sources
from .sampling import parse_window, filter_articles
from .fulltext import apply_article_bodies
from .model_service import ensure_model, health_ok
from .log_util import rotate_log, RedactFilter
from . import publication
from . import youtube_source
from . import web_discovery

def _norm_name(value):
    """FreshRSS feed titles and registry names differ only in punctuation far more often
    than they differ in words, so matching on letters and digits alone recovers most rows."""
    return re.sub(r'[^0-9a-z一-鿿]+','',str(value or '').lower())

def lane_display_config(cfg):
    """Effective weights/thresholds per lane, so the report shows what actually scored."""
    lanes=(cfg or {}).get('lanes') or {}
    weights={}; thresholds={}
    for lane in LANES:
        entry=lanes.get(lane) or {}
        weights[lane]={**DEFAULT_LANE_WEIGHTS[lane],**(entry.get('weights') or {})}
        thresholds[lane]={**DEFAULT_LANE_THRESHOLDS[lane],**(entry.get('thresholds') or {})}
    return weights,thresholds

def source_index(sources):
    """Id lookup plus an unambiguous normalised-name lookup.

    Name matching exists only for records written before source_id was stored. A name
    that collides after normalisation is dropped rather than guessed: applying one
    source's lane or quota to another is worse than applying neither.
    """
    by_id={}; by_name={}; ambiguous=set()
    for x in sources:
        by_id[x.source_id]=x
        key=_norm_name(x.name)
        if not key: continue
        prior=by_name.get(key)
        if prior is not None and prior.source_id!=x.source_id:
            ambiguous.add(key)
        else:
            by_name[key]=x
    for key in ambiguous: by_name.pop(key,None)
    return by_id,by_name,ambiguous

def resolve_source(item,by_id,by_name):
    sid=str((item or {}).get('source_id') or '')
    if sid and sid in by_id: return by_id[sid]
    key=_norm_name((item or {}).get('source_name'))
    return by_name.get(key) if key else None

def source_for_article(article,by_feed,by_id):
    """Resolve a pipeline source for RSS (feed id) and YouTube (source id) records."""
    sid=str(getattr(article,'source_id','') or '')
    if sid and sid in by_id: return by_id[sid]
    return by_feed.get(getattr(article,'feed_id',''))


def apply_source_caps(items,sources):
    """Decide what enters this issue, without rewriting what the item is worth.

    `status` stays the evidence-and-score verdict. `distribution` records whether the
    item made it into this reading list. A quota must never turn a priority finding into
    a "filtered" one: that would say "not worth attention" when the truth is "did not fit
    today's slice". Deferred items keep their status, score and evidence in the appendix.

    Runs after every item is scored, ordered by priority then score, so a late high-value
    announcement is never displaced by an earlier low-value one. The limit is hard across
    both bands, because the cap exists to guarantee diversity, not to reward volume.
    """
    by_id,by_name,_=source_index(sources)
    for item in items:
        item['distribution']='included' if item.get('status') in {'priority','watch'} else ''
    used=Counter(); deferred=0; unresolved=0
    order=sorted(range(len(items)),key=lambda i:(items[i].get('status')!='priority',-items[i].get('score',0),i))
    for i in order:
        item=items[i]
        if item.get('status') not in {'priority','watch'}: continue
        source=resolve_source(item,by_id,by_name)
        if source is None: unresolved+=1; continue
        if not source.source_cap: continue
        used[source.source_id]+=1
        if used[source.source_id]>source.source_cap:
            item['distribution']='deferred'; deferred+=1
    return {'deferred':deferred,'unresolved':unresolved}

def evaluate(article,analysis,weights=None,thresholds=None,model='',source=None,lanes_config=None,
             multi_source=False,event_seen_before=None,min_full_text_chars=None):
    extra={}
    if min_full_text_chars: extra['min_full_text_chars']=min_full_text_chars
    sc=score_article(analysis,weights=weights,article=article,thresholds=thresholds,source=source,
                     lanes_config=lanes_config,multi_source=multi_source,
                     event_seen_before=event_seen_before,**extra)
    meta={'model':model,'prompt_version':PROMPT_VERSION,'prompt_hash':PROMPT_HASH,'rules_version':RULES_VERSION,'validation_status':'ok',
          'source_id':getattr(source,'source_id','') if source is not None else '',
          'lane':sc['lane'],'evidence_state':sc['evidence_state'],'evidence_basis':sc['evidence_basis'],
          'content_basis_estimate':sc['content_basis_estimate'],
          'input_hash':analysis_input_hash(article.url,article.title,article.summary,model),
          'source_content_hash':hashlib.sha256(article.summary.encode()).hexdigest(),
          'title_hash':hashlib.sha256(article.title.encode()).hexdigest(),
          'output_hash':hashlib.sha256(json.dumps(analysis,ensure_ascii=False,sort_keys=True).encode()).hexdigest()}
    return {'title':article.title,'url':article.url,'source_name':article.source_name,
            'published':getattr(article,'published',''),'analysis':analysis,
            'score':sc['score'],'signal_score':sc.get('signal_score',sc['score']),
            'evidence_score':sc.get('evidence_score',0),
            'editorial_priority':sc.get('editorial_priority',''),
            'priority_basis':sc.get('priority_basis',''),
            'status':sc['status'],'filter_reason':sc['filter_reason'],
            'source_id':meta['source_id'],'lane':sc['lane'],'distribution':'included',
            'evidence_level':sc['evidence_level'],'evidence_state':sc['evidence_state'],
            'evidence_rank':sc['evidence_rank'],'evidence_basis':sc['evidence_basis'],
            'content_basis_estimate':sc['content_basis_estimate'],
            'classification':sc['classification'],'market_validation':sc['market_validation'],
            'risk_flag':sc['risk_flag'],'verification_note':sc['verification_note'],
            'evidence':sc.get('evidence',[]),'evidence_integrity':sc.get('evidence_integrity',''),
            'components':sc['components'],'meta':meta,'scoring':sc}

def sample():
    from types import SimpleNamespace
    from datetime import datetime, timedelta, timezone, timezone
    a={'category':'customer_pain','summary_zh':'离线示例：小型餐厅每周手工排班与核对工时，重复性工作可能存在自动化需求，需访谈核实。',
       'pain_point':'每周手工排班并重复核对工时，平均耗费两小时以上','target_customer':'使用 Excel 排班的独立餐厅老板',
       'commercial_signal':'尚无真实付费证据','revenue_claim':'none','evidence_quotes':['重复性工作量可能存在自动化需求'],
       'uncertainties':['离线示例，不代表真实文章'],'suggested_next_step':'访谈 5 位餐厅老板，确认每周耗时与现有排班工具的付费情况',
       'relevance_score':60,'confidence':'low'}
    art=SimpleNamespace(title='离线示例：重复性工作自动化',url='https://example.invalid/sample',source_name='Sample only',
                        summary='离线示例：餐厅老板每周手工排班与核对工时，重复性工作量可能存在自动化需求，需访谈核实。',published=datetime.now(timezone.utc).isoformat(),feed_id='')
    return [evaluate(art,a)]

def _stats(items,fetched=0,new=0,queued=0,analyzed=0,failed=0,skipped=0,thresholds=None,weights=None,
           updated=0,duplicate_events=0,lane_weights=None,lane_thresholds=None,source_issues=None,
           deferred=0,unresolved_sources=0,source_match=None,not_attempted=0,publication_status=None,
           coverage=None,failed_causes=None,circuit_open=False):
    counts={s:sum(1 for x in items if x.get('status')==s) for s in ('priority','watch','filtered')}
    priority_counts={p:sum(1 for x in items if x.get('editorial_priority')==p)
                     for p in ('P0','P1','P2','P3','REJECT')}
    st={'fetched':fetched,'new':new,'updated':updated,'queued':queued,'duplicate_events':duplicate_events,'analyzed':analyzed,'failed':failed,'skipped':skipped,
        'counts':counts,'priority_counts':priority_counts,'rules_version':RULES_VERSION,'thresholds':thresholds or {},'weights':weights or {},
        'lane_weights':lane_weights or {},'lane_thresholds':lane_thresholds or {},'source_issues':source_issues or [],
        'deferred':deferred,'unresolved_sources':unresolved_sources,'source_match':source_match or {}}
    if publication_status is not None:
        st.update({'not_attempted':not_attempted,'publication_status':publication_status,
                   'coverage':coverage,'failed_causes':failed_causes or {},'circuit_open':circuit_open})
    st['empty_reason']=empty_reason(st); return st

def _validate_report(subject,body,html,items=None,stats=None):
    if not subject or not any(label in body for label in ('执行摘要', '今日导读', '今日认知主线')) or '<html' not in html.lower():
        raise ValueError('report validation failed; keeping the previous report')
    # Every number printed in the report must come from the records it renders. Recompute
    # the status counts here rather than trusting a value passed alongside them.
    # An incomplete run must say so in both formats. A report that prints fewer analyses
    # than it queued without disclosing coverage reads as a quiet day, which is the failure
    # R0 exists to prevent.
    if stats and stats.get('coverage') is not None and stats['coverage']<1:
        if '覆盖率' not in body or '覆盖率' not in html:
            raise ValueError('report does not disclose analysis coverage; keeping the previous report')
    if items is not None and stats and stats.get('counts'):
        actual={s:sum(1 for x in items if x.get('status')==s) for s in ('priority','watch','filtered')}
        expected={s:stats['counts'][s] for s in actual if s in stats['counts']}
        if {s:actual[s] for s in expected}!=expected:
            raise ValueError('report counts do not match the analysed items; keeping the previous report')

def _atomic_write(path,text):
    tmp=Path(str(path)+'.tmp'); tmp.write_text(text,encoding='utf-8'); os.replace(tmp,path)

def _write(report_dir,subject,body,html,name='latest-digest',archive=True,items=None,stats=None,run_id=None,
           email_body=None,email_html=None):
    """Write the latest report plus a dated local archive of the report and structured results.

    `body`/`html` are the complete report kept locally; `email_body`/`email_html` are the
    edition actually mailed. Both are validated; the archive keeps both so the emailed
    brief and the traceable appendices stay auditable side by side.
    The archive stores this application's generated analysis, evidence metadata and report
    artifacts. It intentionally does not snapshot full third-party article bodies.
    """
    from datetime import datetime, timedelta, timezone
    d=Path(report_dir); d.mkdir(parents=True,exist_ok=True)
    text=subject+'\n\n'+body
    email_body=email_body if email_body is not None else body
    email_html=email_html if email_html is not None else html
    email_text=subject+chr(10)+chr(10)+email_body
    _validate_report(subject,body,html,items,stats)
    _validate_report(subject,email_body,email_html,items,stats)
    report_hash=hashlib.sha256(text.encode()).hexdigest()[:16]
    email_report_hash=hashlib.sha256(email_text.encode()).hexdigest()[:16]
    _atomic_write(d/f'{name}.txt',text)
    _atomic_write(d/f'{name}.html',html)
    # The exact mailed edition, so resend and audit never fall back to the full appendix.
    _atomic_write(d/f'{name}-email.txt',email_text)
    _atomic_write(d/f'{name}-email.html',email_html)
    if not archive: return '',report_hash
    local_now=datetime.now().astimezone()
    stamp=local_now.strftime('%Y-%m-%d-%H%M%S')
    # Date folders keep daily browsing, backup and retention predictable.
    arch=d/'archive'/local_now.strftime('%Y')/local_now.strftime('%m')/local_now.strftime('%d')
    arch.mkdir(parents=True,exist_ok=True)
    txt=arch/f'{stamp}.txt'; html_path=arch/f'{stamp}.html'
    items_path=arch/f'{stamp}.items.json'; manifest_path=arch/f'{stamp}.manifest.json'
    email_txt=arch/f'{stamp}.email.txt'; email_html_path=arch/f'{stamp}.email.html'
    _atomic_write(txt,text); _atomic_write(html_path,html)
    _atomic_write(email_txt,email_text); _atomic_write(email_html_path,email_html)
    payload_items=[{k:item.get(k) for k in ('title','url','source_name','published','event','event_context','analysis','score','signal_score','evidence_score','editorial_priority','priority_basis','status','filter_reason',
                                             'source_id','intelligence_lines','lane','distribution','evidence_level','evidence_state','evidence_rank','evidence_basis','content_basis_estimate',
                                             'classification','market_validation','risk_flag','verification_note','youtube','discovery',
                                             'evidence','evidence_integrity','components','meta','scoring')} for item in (items or [])]
    _atomic_write(items_path,json.dumps({'schema_version':2,'generated_at':local_now.isoformat(),
                                         'run_id':run_id,'report_hash':report_hash,'items':payload_items},
                                        ensure_ascii=False,indent=2,default=str))
    manifest={'schema_version':2,'generated_at':local_now.isoformat(),'run_id':run_id,'report_hash':report_hash,
              'email_report_hash':email_report_hash,
              'subject':subject,'article_count':len(payload_items),
              'files':{'text':txt.name,'html':html_path.name,'items':items_path.name,'manifest':manifest_path.name,
                       'email_text':email_txt.name,'email_html':email_html_path.name},
              'stats':stats or {},
              'storage_note':'Generated analysis snapshot, full report and the emailed brief only; full source article bodies are not archived.'}
    _atomic_write(manifest_path,json.dumps(manifest,ensure_ascii=False,indent=2,default=str))
    return str(txt),report_hash

def attach_event_context(store, items, write=True):
    """Attach the event context without ever turning absence into evidence.

    Each item records an explicit runtime status: AVAILABLE, NOT_FOUND, UNAVAILABLE,
    READ_FAILED or SCHEMA_UNSUPPORTED. Presentation can then distinguish "no event" from
    "we could not read the event layer"; neither is mapped to EVIDENCE_BACKED/NO_EVIDENCE.
    """
    if not items:
        return 0
    from .linking import event_profile
    from .unified import (ArticleRef, EVENT_CONTEXT_AVAILABLE, EVENT_CONTEXT_NOT_FOUND,
                          EVENT_CONTEXT_READ_FAILED, EVENT_CONTEXT_SCHEMA_UNSUPPORTED,
                          EVENT_CONTEXT_UNAVAILABLE, SchemaVersionError, UnifiedStore)

    def mark_all(status, reason):
        for item in items:
            item.pop('event', None)
            item['event_context'] = {'status': status, 'reason': reason}

    def mark(item, status, reason):
        item.pop('event', None)
        item['event_context'] = {'status': status, 'reason': reason}

    if not Path(store.path).exists():
        mark_all(EVENT_CONTEXT_UNAVAILABLE, 'database file is unavailable')
        logging.warning('Event context unavailable: database file is unavailable')
        return 0
    try:
        uni = UnifiedStore(store.path, read_only=not write, migrate=False)
    except SchemaVersionError as exc:
        mark_all(EVENT_CONTEXT_SCHEMA_UNSUPPORTED, str(exc))
        logging.warning('Event context unavailable: schema check failed: %s', exc)
        return 0
    except Exception as exc:
        mark_all(EVENT_CONTEXT_READ_FAILED, f'{type(exc).__name__}: {exc}')
        logging.warning('Event context unavailable; the digest keeps its article view', exc_info=True)
        return 0

    # Two passes: file every article first, then describe the events. Otherwise the
    # first article of an event would report a membership of one.
    placed_events = []
    for item in items:
        key = Store.key(item.get('url', ''))
        try:
            if write:
                placed = uni.assign_article(ArticleRef(
                    key, item.get('url', ''), item.get('title', ''), item.get('published', ''),
                    item.get('source_id', '')))
                event_id = placed.get('event_id', '')
            else:
                with uni.connect() as conn:
                    row = conn.execute('SELECT event_id FROM event_articles WHERE article_key=?',
                                       (key,)).fetchone()
                event_id = row['event_id'] if row else ''
        except sqlite3.OperationalError as exc:
            status = (EVENT_CONTEXT_SCHEMA_UNSUPPORTED
                      if 'no such table' in str(exc).lower() or 'no such column' in str(exc).lower()
                      else EVENT_CONTEXT_READ_FAILED)
            mark(item, status, str(exc))
            continue
        except Exception as exc:
            mark(item, EVENT_CONTEXT_READ_FAILED, f'{type(exc).__name__}: {exc}')
            continue
        placed_events.append((item, event_id))

    grouped = 0
    for item, event_id in placed_events:
        if not event_id:
            mark(item, EVENT_CONTEXT_NOT_FOUND, 'no event assignment')
            continue
        try:
            item['event'] = event_profile(uni, event_id)
            item['event_context'] = {'status': EVENT_CONTEXT_AVAILABLE, 'reason': ''}
            grouped += 1
        except sqlite3.OperationalError as exc:
            status = (EVENT_CONTEXT_SCHEMA_UNSUPPORTED
                      if 'no such table' in str(exc).lower() or 'no such column' in str(exc).lower()
                      else EVENT_CONTEXT_READ_FAILED)
            mark(item, status, str(exc))
        except Exception as exc:
            mark(item, EVENT_CONTEXT_READ_FAILED, f'{type(exc).__name__}: {exc}')
    return grouped


def attach_conflicts(store, stats, limit=5):
    """Conflicts recorded in this database, for the report. Same-database only: the RSS
    database has its own; the SEC/EIA database is reported separately."""
    try:
        from .unified import UnifiedStore
        from .verify import conflict_lines, conflicts_report
        uni = UnifiedStore(store.path, read_only=True)
        with uni.connect() as conn:
            total = conn.execute('SELECT COUNT(*) FROM claim_conflicts').fetchone()[0]
        if not total:
            return 0
        stats['conflict_count'] = total
        stats['conflicts'] = conflict_lines(conflicts_report(uni, limit=limit), limit=limit)
        return total
    except Exception:
        logging.warning('Conflict section unavailable; the report omits it', exc_info=True)
        return 0


def send_decision(analyzed,updated,failed,email_on_empty):
    """Decide whether this run should send mail; keeps failure and no-new-content distinct."""
    if analyzed==0 and failed>0: return 'analysis_failed'
    if analyzed==0 and updated==0 and not email_on_empty: return 'no_new_content'
    return 'send'

def run_status(errors,failed_recipients=0):
    """Partial article or recipient failures are not a clean success."""
    return 'partial_failed' if (errors>0 or failed_recipients>0) else 'success'

def dry_run_status(analyzed,errors):
    """A dry run only skips the email; it must still report failures as failures."""
    if analyzed==0 and errors>0: return 'analysis_failed'
    return 'partial_failed' if errors>0 else 'dry_run'

# A breaker trips on connection-level breakage only. A 5xx means the server answered,
# so it is retried per call but does not by itself justify abandoning the run.
CIRCUIT_CAUSES=frozenset({CONNECT_RESET,CONNECT_REFUSED,TIMEOUT})
CIRCUIT_AFTER_FAILURES=3

def failure_cause(exc):
    """A model call carries its own cause; anything else is unclassified, never guessed."""
    return str(getattr(exc,'cause','') or UNKNOWN)

def failure_attempts(exc):
    value=getattr(exc,'attempts',None)
    return int(value) if isinstance(value,int) and value>0 else None

def hold_status(analyzed,failures):
    """A held run still records what happened: nothing analysed is analysis_failed."""
    return 'analysis_failed' if analyzed==0 and failures else 'partial_failed'

def _alert(store,s,reason):
    """Failure alert mail. Intentionally not called while every failure path is a HOLD:
    the R0 decision is that a held run sends no alert either. Kept for a future non-HOLD path."""
    try: n=store.consecutive_failures()
    except Exception: n=0
    if n < s.alert_after_failures: return False
    try:
        send_email(s.smtp_host,s.smtp_port,s.smtp_username,s.smtp_password,s.email_from,s.email_to,
                   '[Opportunity Radar] 连续运行失败告警',
                   f'连续 {n} 次运行失败。最近一次原因：{reason}\n\n请检查 FreshRSS、本地模型服务和运行日志。\n',
                   s.smtp_starttls,security=s.smtp_security)
        logging.warning('Alert email sent after %d consecutive failures',n); return True
    except Exception:
        logging.exception('Failed to send alert email'); return False

def _needs_reanalysis(article, previous_meta, current_model, *, reanalyze_on_model_change=False):
    """Return True when an already-analyzed article must be re-analyzed.

    Content updates always trigger re-analysis. Only a pinned editorial migration can reuse a prompt.
    Switching between local and external models skips re-analyzing unchanged articles
    unless reanalyze_on_model_change=True.
    """
    meta=previous_meta if isinstance(previous_meta,dict) else {}
    prev_hash=meta.get('input_hash')
    current_hash=analysis_input_hash(article.url,article.title,article.summary,current_model)
    if prev_hash==current_hash:
        return False
    # Only this reviewed v10 -> v11 pair shares the extraction schema. Keep the
    # original provenance; do not invalidate reviews or replay the backlog for style.
    if (PROMPT_VERSION, PROMPT_HASH) == ('11', 'c1dd7b1756a0') and meta.get('prompt_hash') == '95b2bc2166d8':
        old_model = meta.get('model')
        if old_model and (not reanalyze_on_model_change or old_model == current_model):
            if prev_hash == analysis_input_hash(article.url, article.title, article.summary,
                                                old_model, '10', meta['prompt_hash']):
                return False
    if not reanalyze_on_model_change and prev_hash:
        prev_model=str(meta.get('model') or '')
        if prev_model and prev_model!=str(current_model or ''):
            same_content_prev_model_hash=analysis_input_hash(article.url,article.title,article.summary,prev_model)
            if prev_hash==same_content_prev_model_hash:
                return False
    return True


def _direct_slice(candidates, existing, store, limit=20):
    """Keep newest-first order within each pass, one slot per feed before seconds."""
    if limit <= 0:
        return []
    seen = {a.url for a in existing}
    selected = []
    counts = Counter()
    prior = store.analyzed_inputs(Store.key(a.url) for a in candidates)
    fresh, changed, known = [], [], []
    for article in candidates:
        if article.url in seen:
            continue
        seen.add(article.url)
        previous = prior.get(Store.key(article.url))
        if previous is None:
            fresh.append(article)
        elif previous != (article.title, hashlib.sha256(article.summary.encode()).hexdigest()):
            changed.append(article)
        else:
            known.append(article)
    # Give corrections a chance even on a busy news day. Never raise the
    # existing total or per-source caps.
    for group in (changed + fresh, known):
        for cap in (1, 2):
            for article in group:
                sid = getattr(article, 'source_id', '') or article.feed_id
                if counts[sid] >= cap or article in selected:
                    continue
                counts[sid] += 1
                selected.append(article)
                if len(selected) >= limit:
                    return selected
    return selected


def _filter_recent_articles(articles, max_age_days, now=None):
    """Drop stale FreshRSS items on normal daily runs so multi-week archive edits cannot hijack today's brief."""
    if not max_age_days or max_age_days <= 0:
        return list(articles)
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=int(max_age_days))
    kept = []
    for a in articles:
        raw_pub = str(getattr(a, 'published', '') or '').strip()
        if not raw_pub:
            kept.append(a)
            continue
        try:
            dt = datetime.fromisoformat(raw_pub.replace('Z', '+00:00'))
        except ValueError:
            kept.append(a)
            continue
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        if dt.astimezone(timezone.utc) >= cutoff:
            kept.append(a)
    return kept

def _stored_items(store,sources,since=None,keys=None):
    """Rebuild report items from stored analyses, without calling the model.

    Shared by --render-only and by a run that analysed nothing new. The report says
    "conclusions carry over" in that case; it has to actually carry them over instead of
    printing an empty page under a promise, which is what overwrote a good report on
    2026-11-08 11:28.
    """
    from .lanes import derive_lane
    by_id,by_name,ambiguous=source_index(sources)
    if ambiguous:
        logging.warning('Ambiguous source names after normalisation, ignored for backfill: %s',', '.join(sorted(ambiguous)))
    unresolved=matched_id=matched_name=0
    items=[]
    for r in store.list_analyses(500,since=since):
        if keys is not None and Store.key(r['url']) not in keys: continue
        try: d=json.loads(r['result_json'])
        except (ValueError,TypeError): continue
        sc=d.get('scoring',{}); meta=d.get('meta',{})
        # The stored id is authoritative; FreshRSS feed titles differ from registry names,
        # and name matching alone left half the articles unattributed to a line.
        sid=str(meta.get('source_id') or r.get('source_id') or '')
        if sid and sid in by_id: source=by_id[sid]; matched_id+=1
        else:
            source=by_name.get(_norm_name(r['source_name']))
            if source is not None: matched_name+=1
        if not sc.get('lane') and source is None:
            unresolved+=1
            logging.warning('Legacy record matched no source; lane derived from content only: %s',r['title'][:80])
        lane=sc.get('lane') or derive_lane({},d.get('analysis',{}),source,sc.get('classification',{}))
        items.append({'title':r['title'],'url':r['url'],'published':r.get('published',''),'source_name':r['source_name'],'analysis':d.get('analysis',{}),
                      'score':r['score'],'status':sc.get('status','filtered'),'filter_reason':sc.get('filter_reason',''),
                      'source_id':meta.get('source_id','') or r.get('source_id',''),
                      'intelligence_lines':getattr(source,'intelligence_lines',''),
                      'lane':lane,'content_basis_estimate':sc.get('content_basis_estimate',''),
                      'evidence_basis':sc.get('evidence_basis',''),
                      'evidence_level':sc.get('evidence_level','none'),
                      'evidence_state':sc.get('evidence_state',''),'evidence_rank':sc.get('evidence_rank',''),
                      'classification':sc.get('classification',{}),'market_validation':sc.get('market_validation',''),
                      'risk_flag':sc.get('risk_flag',''),'verification_note':sc.get('verification_note',''),
                      'evidence':sc.get('evidence',[]),'evidence_integrity':sc.get('evidence_integrity',''),
                      'components':sc.get('components',{}),'meta':d.get('meta',{}),
                      'youtube':meta.get('youtube') or {},
                      'discovery':meta.get('discovery') or {}})
    return items,{'matched_id':matched_id,'matched_name':matched_name,'unresolved':unresolved,
                  'ambiguous':len(ambiguous)}


def _render_only(store,s,cfg):
    """Rebuild the report from stored analyses without calling the model or re-scoring."""
    rows=(load_sources()+youtube_source.source_objects(youtube_source.load_config())
          +web_discovery.source_objects(web_discovery.load_config()))
    # Scope to the newest run that analysed something, so items and run stats come from the same run.
    run=store.last_analysis_run() or store.latest_run() or {}
    since=run.get('started_at') if run.get('analyzed_count') else store.last_analysis_run_started_at()
    items,matched=_stored_items(store,rows,since=since)
    attach_validation(store,items)
    unresolved=matched['unresolved']; matched_id=matched['matched_id']; matched_name=matched['matched_name']
    ambiguous=range(matched['ambiguous'])
    lane_weights,lane_thresholds=lane_display_config(cfg)
    attach_event_context(store, items, write=False)
    caps=apply_source_caps(items,rows)
    # A re-render must report the run it renders, not "as many as it found": the run fetched
    # 40 articles and analysed 21 of them, and saying 21 hides the 19 already-analyzed ones.
    run_fetched=int(run.get('article_count') or len(items))
    run_analyzed=int(run.get('analyzed_count') or len(items))
    stats={'fetched':run_fetched,'new':0,'updated':0,'queued':run_analyzed,'analyzed':run_analyzed,
           'failed':int(run.get('error_count') or 0),
           'skipped':max(0,run_fetched-run_analyzed-int(run.get('error_count') or 0)),
           'coverage':run.get('coverage'),'publication_status':run.get('publication_status'),
           'counts':{k:sum(1 for x in items if x.get('status')==k) for k in ('priority','watch','filtered')},
           'rules_version':RULES_VERSION,'lane_weights':lane_weights,'lane_thresholds':lane_thresholds,
           'render_only':True,'unresolved_sources':unresolved,'deferred':caps['deferred'],
           'source_match':{'by_id':matched_id,'by_name':matched_name,'unresolved':unresolved,'ambiguous':len(ambiguous)}}
    stats['model']=next((x['meta'].get('model') for x in items if x.get('meta',{}).get('model')),'')
    stats['prompt_version']=next((x['meta'].get('prompt_version') for x in items if x.get('meta',{}).get('prompt_version')),'')
    stats['prompt_hash']=next((x['meta'].get('prompt_hash') for x in items if x.get('meta',{}).get('prompt_hash')),'')
    stats['empty_reason']=empty_reason(stats)
    stats['watchlist']=build_watchlist(store, None)
    subject,body=render_digest(items,stats)
    email_body=render_digest(items,stats,include_appendix=False)[1]
    html=render_html(items,stats); email_html=render_html(items,stats,include_appendix=False)
    _write(s.report_dir,subject,body,html,archive=False,email_body=email_body,email_html=email_html)
    print(body); print(f'Saved to {Path(s.report_dir)/"latest-digest.txt"} and latest-digest.html (render only, no archive).'); return 0

def _record_validation(s,args):
    """Append one interview/pricing/decision observation; never rewrite an older one."""
    if not args.candidate.strip():
        print('--validation-record needs --candidate <URL or exact title>',file=sys.stderr); return 2
    try:
        store=Store(s.db_path,migrate=False)
    except SchemaVersionError as exc:
        print(f'Database schema check failed: {exc}',file=sys.stderr); return 4
    row=store.find_article(args.candidate)
    if not row:
        print(f'Candidate not found by URL or exact title: {args.candidate}',file=sys.stderr); return 2
    rid=store.record_validation(Store.key(row['url']),row['title'],args.validation_kind,
                                args.validation_result,args.validation_note,args.validation_evidence)
    print(json.dumps({'recorded':rid,'candidate':row['title'],'url':row['url'],
                      'kind':args.validation_kind,'result':args.validation_result,
                      'note':args.validation_note},ensure_ascii=False,indent=2))
    return 0


def attach_validation(store,items):
    for item in items or []:
        rows=store.validation_records(Store.key(item.get('url','')))
        if rows: item['validation']=rows


def _source_sync_note(report_dir):
    """Status of the isolated source sync that the launcher ran before this CLI.

    Only statuses are read here. SEC/EIA observations never enter the RSS database, the
    prompt or the report body; a failed or unconfigured source must still be visible
    instead of looking like a day with no news.
    """
    path=Path(report_dir)/'sources'/'latest.json'
    try:
        data=json.loads(path.read_text(encoding='utf-8'))
    except (OSError,ValueError):
        return None
    if not isinstance(data,dict): return None
    sources={}
    for name,row in (data.get('sources') or {}).items():
        if isinstance(row,dict):
            sources[str(name)]={'status':str(row.get('status') or 'unknown'),
                                'reason':str(row.get('reason') or '')}
    return {'status':str(data.get('status') or 'unknown'),
            'started_at':str(data.get('started_at') or ''),'sources':sources}

WATCH_LIST_LIMIT = 8


def build_watchlist(store, pipe, limit=WATCH_LIST_LIMIT):
    """Weak-but-useful material the digest must still show.

    Discovery already keeps it: skeleton claims, `signal_detected` Opportunities,
    unconfirmed event links and numbers that N2-N5 could not turn into a claim. This only
    collects it for presentation; it changes no score, no gate and no stored row.
    """
    watch = {'limit': limit,
             'opportunities': {'count': 0, 'items': []},
             'numeric_without_claims': {'count': 0, 'items': []},
             'candidate_links': {'count': 0, 'items': []},
             'cap_unprocessed': 0}
    titles = {}
    try:
        with store.connect() as conn:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            opportunities = [dict(row) for row in conn.execute(
                """SELECT o.title, o.confidence, o.validation_state,
                          (SELECT COUNT(*) FROM opportunity_links l
                            WHERE l.opportunity_id=o.opportunity_id) AS links
                     FROM opportunities o
                    WHERE o.validation_state='signal_detected'
                    ORDER BY o.confidence DESC, links DESC, o.first_seen_at DESC""")] \
                if {'opportunities', 'opportunity_links'}.issubset(tables) else []
            titles = {row['article_key']: row['title'] for row in
                      conn.execute('SELECT article_key, title FROM articles')} \
                if 'articles' in tables else {}
            links = [dict(row) for row in conn.execute(
                """SELECT l.basis, l.confidence, l.status,
                          e1.title_norm AS left_title, e2.title_norm AS right_title
                     FROM event_links l
                     LEFT JOIN events e1 ON e1.event_id=l.left_key
                     LEFT JOIN events e2 ON e2.event_id=l.right_key
                    WHERE l.left_kind='event' AND l.right_kind='event'
                      AND l.status='candidate'
                    ORDER BY l.created_at DESC""")] \
                if {'event_links', 'events'}.issubset(tables) else []
    except Exception:
        # An old database without these tables must not break the digest.
        logging.exception('Watchlist query failed; the weak-signal section stays empty')
        return watch

    # The same article re-analysed can yield a second `signal_detected` row because the
    # canonical key contains the model's problem statement. Rows are kept; the report groups
    # them by title so a repeated weak signal does not crowd out other articles.
    items, by_title = [], {}
    for row in opportunities:
        tier, reason = display.opportunity_tier(row)
        title = str(row.get('title') or '')[:160]
        key = ' '.join(title.lower().split())
        if key in by_title:
            by_title[key]['duplicates'] += 1
            continue
        item = {'title': title,
                'confidence': float(row.get('confidence') or 0.0),
                'validation_state': row.get('validation_state') or '',
                'links': int(row.get('links') or 0),
                'duplicates': 0, 'tier': tier, 'reason': reason}
        by_title[key] = item
        items.append(item)
    watch['opportunities'] = {'count': len(items), 'records': len(opportunities),
                              'items': items[:limit]}

    step = ((pipe or {}).get('steps') or {}).get('claim_pipeline') or {}
    result = step.get('result') or {}
    numeric, seen = [], set()
    for detail in result.get('details') or []:
        key = str(detail.get('article_key') or '')
        if not key or key in seen or detail.get('error'):
            continue
        n1 = int(detail.get('n1_candidates') or 0)
        claims = int(detail.get('claims') or 0)
        if n1 <= 0 or claims > 0:
            continue
        seen.add(key)
        numeric.append({'article_key': key,
                        'title': str(titles.get(key) or key[:16])[:160],
                        'candidates': n1, 'tier': 'L2', 'reason': 'no_claim'})
    watch['numeric_without_claims'] = {'count': len(numeric), 'items': numeric[:limit]}
    watch['cap_unprocessed'] = int(result.get('unprocessed') or 0)

    links_out = []
    for row in links:
        tier, reason = display.link_tier(row)
        links_out.append({'left': str(row.get('left_title') or '')[:100],
                          'right': str(row.get('right_title') or '')[:100],
                          'basis': str(row.get('basis') or ''),
                          'confidence': float(row.get('confidence') or 0.0),
                          'tier': tier, 'reason': reason})
    watch['candidate_links'] = {'count': len(links_out), 'items': links_out[:limit]}
    return watch


def _period_due(report_dir, prefix, days):
    files = sorted(Path(report_dir).glob(f'{prefix}-*.txt'),
                   key=lambda path: path.stat().st_mtime, reverse=True)
    if not files:
        return True
    age = (__import__('time').time() - files[0].stat().st_mtime) / 86400.0
    return age >= days


def _period_due_calendar(report_dir, prefix, unit):
    """Calendar cadence: monthly fires once at the start of a new month (summarising the
    previous calendar month), yearly once at the start of a new year (previous calendar year).
    Compared against the last written report's mtime, so a missed run catches up once."""
    files = sorted(Path(report_dir).glob(f'{prefix}-*.txt'),
                   key=lambda path: path.stat().st_mtime, reverse=True)
    if not files:
        return True
    last = datetime.fromtimestamp(files[0].stat().st_mtime)
    now = datetime.now()
    if unit == 'month':
        return (now.year, now.month) != (last.year, last.month)
    return now.year != last.year


def _weekly_llm_caller(settings, usage_log=None):
    if getattr(settings, 'editor_model', ''):
        from .editor import caller
        return caller(settings, stage='weekly', usage_log=usage_log)
    if not (settings.llm_base_url and settings.llm_model):
        return None
    from .analyzer import LocalAnalyzer
    analyzer = LocalAnalyzer(
        settings.llm_base_url,
        settings.llm_model,
        timeout=settings.llm_timeout,
        max_tokens=max(2400, settings.llm_max_tokens),
        api_key=settings.llm_api_key,
        connect_retries=settings.llm_connect_retries,
        timeout_retries=settings.llm_timeout_retries,
        backoff=parse_backoff(settings.llm_retry_backoff),
        retry_after_max=settings.llm_retry_after_max,
        retry_max_seconds=settings.llm_retry_max_seconds,
        api_style=settings.llm_api_style,
    )

    def _call(system_prompt, user_content):
        messages = [{'role': 'system', 'content': system_prompt},
                    {'role': 'user', 'content': user_content}]
        return analyzer.complete(messages, max_tokens=max(2400, settings.llm_max_tokens), temperature=0.2)

    return _call


def _write_period_report(settings, period, usage_log=None):
    from . import period_report
    llm_call = _weekly_llm_caller(settings, usage_log) if period == 'weekly' else None
    try:
        report = period_report.build(settings.db_path, period, llm_call=llm_call)
    except Exception as exc:
        if llm_call is None:
            raise
        logging.warning('Weekly LLM synthesis failed (%s: %s); falling back to deterministic report',
                        type(exc).__name__, exc)
        report = period_report.build(settings.db_path, period, llm_call=None)
    result = period_report.write(report, settings.report_dir)
    logging.info('%s report written: %s', period, result['text'])
    return {'period': period, 'text': result['text'], 'json': result['json'],
            'events': report['event_count'], 'claims': report['claim_count'],
            'opportunities': len(report['opportunities']),
            'synthesis_status': (report.get('synthesis') or {}).get('status', '')}


def _maybe_period_reports(settings, usage_log=None):
    """Weekly on Sunday (weekday == 6) or when >= 7 days overdue; monthly/yearly on calendar boundaries."""
    written = []
    if datetime.now().weekday() == 6 or _period_due(settings.report_dir, 'weekly', 7):
        if _period_due(settings.report_dir, 'weekly', 1):
            written.append(_write_period_report(settings, 'weekly', usage_log))
    if _period_due_calendar(settings.report_dir, 'monthly', 'month'):
        written.append(_write_period_report(settings, 'monthly'))
    if _period_due_calendar(settings.report_dir, 'yearly', 'year'):
        written.append(_write_period_report(settings, 'yearly'))
    return written


def main(argv=None):
    # A report can contain currency symbols or non-CJK characters. On Windows the
    # console defaults to a legacy code page, and echoing the report used to raise
    # UnicodeEncodeError *after* the report was written, marking a good run as failed.
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except (AttributeError, ValueError):
        pass
    p=argparse.ArgumentParser(); p.add_argument('--dry-run',action='store_true'); p.add_argument('--sample',action='store_true'); p.add_argument('--render-only',action='store_true'); p.add_argument('--period',choices=('daily','weekly','monthly','yearly','auto'),default='daily'); p.add_argument('--youtube-check',metavar='URL',default='',help='fetch one YouTube transcript and print its excerpt, without analysis'); p.add_argument('--search-check',metavar='QUERY',default='',help='run one public search query and print results, without analysis'); p.add_argument('--search-provider',choices=('google_news','gdelt','newsapi','brave','guardian'),default='google_news'); p.add_argument('--validation-record',action='store_true',help='append one validation observation to the local log'); p.add_argument('--candidate',default='',help='candidate URL or exact title for --validation-record'); p.add_argument('--validation-kind',choices=('interview','pricing','buyer','decision','other'),default='interview'); p.add_argument('--validation-result',choices=('supports','contradicts','unknown'),default='unknown'); p.add_argument('--validation-note',default=''); p.add_argument('--validation-evidence',default=''); args=p.parse_args(argv)
    if args.youtube_check:
        try:
            result=youtube_source.explain(args.youtube_check)
        except Exception as exc:
            print(f'YouTube check failed: {type(exc).__name__}: {exc}',file=sys.stderr); return 2
        print(json.dumps(result,ensure_ascii=False,indent=2)); return 0
    if args.search_check:
        try:
            result=web_discovery.explain(args.search_check,args.search_provider)
        except Exception as exc:
            print(f'Search check failed: {type(exc).__name__}: {exc}',file=sys.stderr); return 2
        print(json.dumps(result,ensure_ascii=False,indent=2)); return 0
    s=Settings.from_env(); Path(s.log_path).parent.mkdir(parents=True,exist_ok=True)
    if args.validation_record:
        return _record_validation(s,args)
    rotate_log(s.log_path)
    root_logger=logging.getLogger()
    if not root_logger.handlers:
        handlers=[logging.FileHandler(s.log_path,encoding='utf-8'),logging.StreamHandler(sys.stdout)]
        for h in handlers: h.addFilter(RedactFilter())
        logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s',handlers=handlers)
    Path(s.report_dir).mkdir(parents=True,exist_ok=True)
    cfg=load_scoring(); lanes_cfg=cfg.get('lanes'); lane_weights,lane_thresholds=lane_display_config(cfg)
    min_chars=(cfg.get('evidence') or {}).get('full_text_min_chars')
    if args.period in ('weekly','monthly','yearly'):
        if not Path(s.db_path).exists():
            print(f'Database not found: {s.db_path}',file=sys.stderr); return 2
        result=_write_period_report(s,args.period)
        print(Path(result['text']).read_text(encoding='utf-8'))
        return 0
    if args.sample:
        items=sample(); stats=_stats(items,fetched=len(items),new=len(items),queued=len(items),analyzed=len(items),
                                    lane_weights=lane_weights,lane_thresholds=lane_thresholds)
        stats['sample_mode']=True
        stats['empty_reason']='离线演示数据，不代表真实来源、用户需求或商业机会。'
        subject,body=render_digest(items,stats); html=render_html(items,stats); _write(s.report_dir,subject,body,html,name='sample-digest',archive=False)
        print(body); print(f'\nSaved offline sample to {Path(s.report_dir)/"sample-digest.txt"}'); return 0
    missing=s.validate(mail=not (args.dry_run or args.render_only))
    if missing: print('Missing settings: '+', '.join(missing),file=sys.stderr); return 2
    if args.render_only:
        if not Path(s.db_path).exists():
            print(f'Database not found: {s.db_path}. Run a digest first, then re-render.',file=sys.stderr); return 2
        # Genuinely read-only: no schema migration, no backfill, no writes of any kind.
        return _render_only(Store(s.db_path,read_only=True),s,cfg)
    try:
        store=Store(s.db_path, migrate=False)
    except SchemaVersionError as exc:
        if Path(s.db_path).exists():
            # An existing database below the code schema must be migrated explicitly.
            print(f'Database schema check failed: {exc}', file=sys.stderr)
            return 4
        # A missing database is a fresh store, not an incompatible one: create it with the
        # current schema. This is what makes a clean install and an isolated E2E run work;
        # it never touches an existing older database.
        logging.info('Creating a new database at %s with schema v%s', s.db_path,
                     UNIFIED_SCHEMA_VERSION)
        store=Store(s.db_path)
    registry=load_sources()
    audit=audit_sources(registry)
    audit_errors=[x for x in audit if x['severity']=='error']
    source_issues=[x for x in audit if x['severity']!='info']
    if audit_errors:
        for issue in audit_errors:
            logging.error('Source registry blocked: %s [%s] %s',issue['source_id'],issue['code'],issue['message'])
        print(f'Source registry has {len(audit_errors)} blocking error(s). Run python -m opportunity_radar.source_audit and fix config/sources.csv.',file=sys.stderr)
        return 3
    sources=[x for x in registry if is_approved(x)]
    youtube_config=youtube_source.load_config()
    youtube_sources=youtube_source.source_objects(youtube_config)
    discovery_config=web_discovery.load_config()
    discovery_sources=web_discovery.source_objects(discovery_config)
    approved_feed_ids={x.freshrss_feed_id for x in sources if x.freshrss_feed_id and not x.freshrss_feed_id.startswith('direct:')}
    source_by_feed={x.freshrss_feed_id:x for x in sources}
    source_by_id={x.source_id:x for x in sources+youtube_sources+discovery_sources}
    try:
        win_start,win_end=parse_window(s.sample_since,s.sample_until)
    except ValueError as e:
        print(f'Invalid sample window: {e}',file=sys.stderr); return 2
    if not sources and not youtube_sources and not discovery_sources:
        msg='No approved sources in config/sources.csv. Keep sources disabled until reviewed.'
        if not args.dry_run: print(msg,file=sys.stderr); return 3
        items=[]; stats=_stats(items,lane_weights=lane_weights,lane_thresholds=lane_thresholds,source_issues=source_issues)
        subject,body=render_digest(items,stats); html=render_html(items,stats); _write(s.report_dir,subject,body,html); print(body); return 0
    ready,detail=ensure_model(s)
    if not ready:
        # A dead model is a held run, not a missing one: the record must show what stopped
        # the issue and that nothing was published. No subscription email and no alert mail.
        held=store.start_run(stage='preflight')
        store.finish_run(held,'failed',0,0,0,f'model unavailable: {detail}',exit_code=3,
                         publication_status=publication.HOLD,coverage=0.0,
                         failed_causes={'model_unavailable':1},not_attempted=0)
        logging.error('Local model unavailable: %s',detail)
        print(f'Local model unavailable: {detail}. Start deploy/windows/start-model.ps1 or set OR_MODEL_AUTOSTART=1.',file=sys.stderr)
        return 3
    rid=store.start_run(stage='starting'); store.update_run(rid,pid=os.getpid()); errors=analyzed=new_count=fetched=updated_count=duplicate_events=0; items=[]
    try:
        # Fail closed: only articles whose FreshRSS feed ID is explicitly mapped to an approved source are processed.
        store.update_run(rid,stage='fetching')
        client=FreshRSSClient(s.freshrss_base_url,s.freshrss_username,s.freshrss_api_key,s.request_timeout)
        # A windowed run has to look past max_articles to still fill the window; the
        # ceiling keeps a low-frequency feed from triggering an unbounded fetch.
        pool_limit=s.max_articles if not (win_start or win_end) else max(s.max_articles,200)
        raw=[]
        if approved_feed_ids:
            raw=[a for a in client.fetch_articles(pool_limit,feed_ids=ordered_feed_ids(approved_feed_ids)) if a.feed_id in approved_feed_ids]
        in_window=filter_articles(raw,win_start,win_end)
        if not (win_start or win_end) and getattr(s,'freshrss_max_age_days',0):
            fresh_only=_filter_recent_articles(in_window,s.freshrss_max_age_days)
            dropped_stale=len(in_window)-len(fresh_only)
            if dropped_stale:
                logging.info('FreshRSS recency filter dropped %d stale article(s) older than %d day(s)',
                             dropped_stale,s.freshrss_max_age_days)
            in_window=fresh_only
        articles=in_window[:s.max_articles]
        # Direct RSS sources (curated essays/newsletters without a FreshRSS feed ID) get their own
        # bounded, balanced slice so high-volume FreshRSS feeds cannot starve them out.
        try:
            from . import radar_fetcher
            direct_raw=radar_fetcher.collect_direct_sources(sources,hours_lookback=168,timeout=s.request_timeout)
            direct_in_window=filter_articles(direct_raw,win_start,win_end)
            direct_selected = _direct_slice(direct_in_window, articles, store)
            if direct_selected:
                articles.extend(direct_selected)
                logging.info('Direct RSS collected: fetched=%d selected=%d',len(direct_raw),len(direct_selected))
        except Exception:
            logging.exception('Direct RSS collector failed; continuing with FreshRSS sources')
        # Opt-in page fetch: the registry decides per source; the evidence rules do not move.
        pages_fetched=apply_article_bodies(articles,source_by_feed)
        # YouTube is optional and isolated: a failed collector is reported, never fatal.
        youtube_stats={'sources':0,'candidates':0,'selected':0,'fetched':0,'analyzed':0,
                       'skipped_seen':0,'skipped_filter':0,'skipped_reason':{}}
        try:
            yt_articles,youtube_stats,yt_issues=youtube_source.collect(youtube_config,store=store)
            articles.extend(yt_articles)
            source_issues.extend(yt_issues)
        except Exception as exc:
            logging.exception('YouTube collector failed; continuing with RSS sources')
            source_issues.append({'severity':'warning','code':'youtube_failed',
                                  'source_id':'youtube','message':f'{type(exc).__name__}: {exc}'})
        discovery_stats={'queries':0,'candidates':0,'selected':0,'fetched':0,'analyzed':0,
                         'page_fetched':0,'page_skipped':0,'skipped_seen':0,'skipped_reason':{},'providers':{}}
        try:
            d_articles,discovery_stats,d_issues=web_discovery.collect(discovery_config,store=store)
            articles.extend(d_articles)
            source_issues.extend(d_issues)
        except Exception as exc:
            logging.exception('Web discovery failed; continuing with the other sources')
            source_issues.append({'severity':'warning','code':'discovery_failed',
                                  'source_id':'discovery','message':f'{type(exc).__name__}: {exc}'})
        # Do this after optional body retrieval. A headline repeated as the
        # entire body cannot support a separate evidence-based analysis.
        if getattr(s, 'editor_model', ''):
            before = len(articles)
            articles = [a for a in articles if (a.summary or '').strip()
                        and (a.summary or '').strip() != (a.title or '').strip()]
            logging.info('Skipped %d empty/title-only inputs before inference', before-len(articles))
        fetched=len(articles)
        if win_start or win_end:
            logging.info('Sample window %s..%s: pool=%d in_window=%d sampled=%d',
                         s.sample_since or '(open)',s.sample_until or '(open)',len(raw),len(in_window),len(articles))
        store.update_run(rid,stage='analyzing')
        from .analyzer import LocalAnalyzer
        model=LocalAnalyzer(s.llm_base_url,s.llm_model,s.llm_timeout,s.llm_max_tokens,api_key=s.llm_api_key,
                            connect_retries=s.llm_connect_retries,timeout_retries=s.llm_timeout_retries,
                            backoff=parse_backoff(s.llm_retry_backoff),retry_after_max=s.llm_retry_after_max,
                            retry_max_seconds=s.llm_retry_max_seconds,api_style=s.llm_api_style)
        queued=skipped=not_attempted=0
        circuit_open=False
        causes=Counter()
        consecutive_transport_failures=0
        for a in articles:
            key=Store.key(a.url)
            src=source_for_article(a,source_by_feed,source_by_id)
            was_analyzed=store.analyzed(key)
            previous_meta=store.analysis_meta(key) if was_analyzed else {}
            new_count+=store.save_article(a,key,source_id=getattr(src,'source_id',''))
            if was_analyzed and not _needs_reanalysis(a,previous_meta,s.llm_model,reanalyze_on_model_change=s.reanalyze_on_model_change):
                skipped+=1; continue
            if was_analyzed:
                updated_count+=1
                logging.info('Source content changed; re-analyzing and invalidating stale review: %s',a.url)
                store.invalidate_review(key)
            if not was_analyzed and store.event_seen(Store.event_key(a.title),key,hashlib.sha256(a.summary.encode()).hexdigest()):
                duplicate_events+=1
                logging.info('Duplicate event skipped: %s',a.title)
                continue
            queued+=1
            if circuit_open:
                # The model is gone. Keep walking the list so every article it would have
                # analysed is recorded as not attempted, instead of vanishing from the count.
                not_attempted+=1; causes['circuit_open']+=1
                try: store.record_analysis_failure(rid,key,a.url,'analyze','model circuit open; article not attempted',
                                                   cause='circuit_open',attempts=0)
                except Exception: logging.exception('Could not record unattempted article: %s',a.url)
                continue
            try:
                prior_sources=store.event_sources(Store.event_key(a.title),key)
                multi_source=len(prior_sources|{a.source_name})>=2
                result=model.analyze(a.title,a.summary,a.source_name,a.url,published=a.published)
                item=evaluate(a,result,thresholds=None,model=s.llm_model,source=src,
                              lanes_config=lanes_cfg,multi_source=multi_source,event_seen_before=bool(prior_sources),
                              min_full_text_chars=min_chars)
                # Reporting only: which intelligence mainline(s) this source was registered for.
                item['intelligence_lines']=getattr(src,'intelligence_lines','')
                if getattr(a,'youtube',None):
                    item['youtube']=a.youtube; item['meta']['youtube']=a.youtube
                if getattr(a,'discovery',None):
                    item['discovery']=a.discovery; item['meta']['discovery']=a.discovery
                store.save_analysis(key,result,item['scoring'],item['meta'])
                if getattr(a,'youtube',None):
                    store.mark_youtube_analyzed(key)
                    youtube_stats['analyzed']=int(youtube_stats.get('analyzed') or 0)+1
                if getattr(a,'discovery',None):
                    discovery_stats['analyzed']=int(discovery_stats.get('analyzed') or 0)+1
                items.append(item); analyzed+=1
                # A run can spend an hour here; without this line the launcher log, the CLI log
                # and stdout all stay empty, and a working run is indistinguishable from a hang.
                logging.info('Analyzed %d of %d article(s): %s',analyzed,len(articles),a.url)
                consecutive_transport_failures=0
            except Exception as exc:
                errors+=1
                cause=failure_cause(exc); attempts=failure_attempts(exc)
                causes[cause]+=1
                try: store.record_analysis_failure(rid,key,a.url,'analyze',f'{type(exc).__name__}: {exc}',
                                                   cause=cause,attempts=attempts)
                except Exception: logging.exception('Could not record analysis failure: %s',a.url)
                logging.exception('Article analysis failed: %s',a.url)
                if cause in CIRCUIT_CAUSES:
                    consecutive_transport_failures+=1
                    # One health probe on the first connection-level failure; repeated failures
                    # then trip the breaker even if /health keeps answering.
                    unhealthy=(consecutive_transport_failures==1 and not health_ok(s.llm_base_url))
                    if not circuit_open and (unhealthy or consecutive_transport_failures>=CIRCUIT_AFTER_FAILURES):
                        circuit_open=True
                        logging.error('Model became unreachable (%s); %d article(s) already failed, '
                                      'the rest will be recorded as not attempted',cause,consecutive_transport_failures)
                else:
                    consecutive_transport_failures=0
        if analyzed==0 and skipped>0:
            # Nothing new since the last run: the brief is about the day's items, so it
            # carries them over, clearly labelled, instead of becoming an empty page.
            fetched_keys={Store.key(a.url) for a in articles}
            carried,_match=_stored_items(store,sources,keys=fetched_keys)
            if carried:
                items=carried
                logging.info('No new analysis; carried %d stored item(s) into the report',len(items))
        caps=apply_source_caps(items,sources+youtube_sources+discovery_sources)
        attach_event_context(store, items, write=True)
        # One production chain: the daily run now produces Evidence/Claim/Entity/
        # Opportunity/quality after analysis instead of leaving them to manual CLIs.
        try:
            from . import pipeline as production_pipeline
            analyzed_keys={Store.key(item.get('url','')) for item in items}
            pipe=production_pipeline.run_after_analysis(
                s.db_path, articles=articles, analyzed_keys=analyzed_keys, settings=s)
        except Exception as exc:
            logging.exception('Unified pipeline failed')
            pipe={'status':'failed','steps':{},
                  'blocking_failures':['pipeline'],
                  'warnings':[],'error':f'{type(exc).__name__}: {exc}'}
        if pipe.get('blocking_failures'):
            logging.error('Unified pipeline blocking failures: %s',pipe['blocking_failures'])
        # Re-read event profiles after the pipeline wrote claims/evidence for this run.
        attach_event_context(store, items, write=True)
        integrity_fault=bool(pipe.get('blocking_failures'))
        cov=publication.coverage(analyzed,queued)
        pub=publication.decide(analyzed,queued,integrity_fault=integrity_fault,
                               min_coverage=s.publish_min_coverage,hold_below=s.publish_hold_below)
        stats=_stats(items,fetched,new_count,queued,analyzed,errors,skipped,updated=updated_count,duplicate_events=duplicate_events,
                     lane_weights=lane_weights,lane_thresholds=lane_thresholds,source_issues=source_issues,
                     deferred=caps['deferred'],unresolved_sources=caps['unresolved'],
                     not_attempted=not_attempted,publication_status=pub,coverage=cov,
                     failed_causes=dict(causes),circuit_open=circuit_open)
        attach_conflicts(store,stats)
        stats['model']=s.llm_model; stats['prompt_version']=PROMPT_VERSION; stats['prompt_hash']=PROMPT_HASH
        stats['pipeline']=pipe
        stats['watchlist']=build_watchlist(store, pipe)
        stats['youtube']=youtube_stats
        stats['discovery']=discovery_stats
        sync=_source_sync_note(s.report_dir)
        if sync: stats['source_sync']=sync
        if pages_fetched: stats['full_text_fetched']=pages_fetched
        if win_start or win_end:
            stats['sample_window']={'since':s.sample_since,'until':s.sample_until,
                                    'pool':len(raw),'in_window':len(in_window),'sampled':len(articles)}
        attach_validation(store,items)
        subject,body=render_digest(items,stats)
        cloud_usage = []
        if not args.dry_run and pub != publication.HOLD and analyzed and getattr(s, 'editor_model', ''):
            from .editor import caller, edit_brief
            edit = caller(s, usage_log=cloud_usage)
            if edit:
                stats['edited_brief'], count = edit_brief(items, datetime.now().date().isoformat(), edit)
                logging.info('Cloud editor accepted %d of %d lead stories (%s)', count,
                             len(stats['edited_brief']['t1']), s.editor_model)
        # The email edition stops after the basis-of-preparation section; the appendices
        # are stored in SQLite and the archive instead of being mailed to every recipient.
        html=render_html(items,stats)
        if args.period=='auto' and not args.dry_run:
            # Periodic report generation must never abort daily publication or email delivery.
            try:
                stats['period_reports']=_maybe_period_reports(s, cloud_usage)
            except Exception as exc:
                logging.exception('Periodic report generation failed; continuing with daily publication')
                stats['period_report_error']=f'{type(exc).__name__}: {exc}'
        if cloud_usage:
            stats['cloud_usage'] = cloud_usage
        email_body=render_digest(items,stats,include_appendix=False)[1]
        email_html=render_html(items,stats,include_appendix=False)
        store.update_run(rid,stage='rendering')
        archive_path,report_hash=_write(s.report_dir,subject,body,html,items=items,stats=stats,run_id=rid,
                                              email_body=email_body,email_html=email_html)
        try:
            _brief,appendix_sections=split_report(body)
            store.save_report_sections(report_hash,[('email_brief','邮件正文（不含附录）',email_body)]+appendix_sections,run_id=rid)
        except Exception:
            logging.exception('Report appendices could not be stored in the database; the archive still holds them')
        out=Path(s.report_dir)/'latest-digest.txt'
        if args.dry_run:
            status=dry_run_status(analyzed,errors)
            if pub==publication.HOLD and status=='dry_run': status=hold_status(analyzed,errors+not_attempted)
            if integrity_fault: status='failed'
            exit_code=0 if status=='dry_run' else 1
            message=('No email sent (dry run)' if status=='dry_run'
                     else (f'Dry run with {errors} failed and {not_attempted} unattempted article(s); no email sent'
                           if not integrity_fault else
                           'Dry run held: unified pipeline failure '+','.join(pipe.get('blocking_failures') or [])))
            store.finish_run(rid,status,fetched,analyzed,errors,message,archive_path,report_hash,exit_code=exit_code,
                             publication_status=pub,coverage=cov,failed_causes=dict(causes),not_attempted=not_attempted)
            print(body)
            if status=='analysis_failed': print('No analysis succeeded; see the log. Report saved to '+str(out)+'.',file=sys.stderr)
            elif status=='partial_failed': print(f'Dry run completed with {errors} failed article(s). Report saved to {out}.',file=sys.stderr)
            else: print(f'Saved to {out} and latest-digest.html; no email sent.')
            return exit_code
        if pub==publication.HOLD:
            # The only place that may stop a subscription email. It must run before every
            # other send branch, including the duplicate and no-new-content paths.
            reason=(f'生产管线失败（{",".join(pipe.get("blocking_failures") or [])}）'
                    if integrity_fault else
                    f'分析覆盖率 {cov:.0%} 低于 {s.publish_hold_below:.0%}')
            store.finish_run(rid,hold_status(analyzed,errors+not_attempted),fetched,analyzed,errors,
                             f'HOLD: {reason}; subscription email skipped',archive_path,report_hash,
                             exit_code=1,publication_status=publication.HOLD,coverage=cov,
                             failed_causes=dict(causes),not_attempted=not_attempted)
            logging.error('Publication held (%s); no subscription email sent. Report: %s',reason,out)
            print(body)
            print(f'发布暂缓 HOLD（{reason}）：本地报告已保存到 {out}，未发送订阅邮件。',file=sys.stderr)
            return 1
        decision=send_decision(analyzed,updated_count,errors,s.email_on_empty)
        if decision=='analysis_failed':
            store.finish_run(rid,'analysis_failed',fetched,analyzed,errors,'All attempted analyses failed; email skipped',
                             archive_path,report_hash,exit_code=1,publication_status=pub,coverage=cov,failed_causes=dict(causes),not_attempted=not_attempted)
            logging.error('No analysis succeeded; digest not sent.')
            print(body); print('No analysis succeeded; digest not sent. See the log.',file=sys.stderr); return 1
        if decision=='no_new_content':
            store.delivery(rid,'skipped_no_new_content','No new analyses')
            store.finish_run(rid,'no_new_content',fetched,analyzed,errors,'No new content; email skipped',
                             archive_path,report_hash,exit_code=0,publication_status=pub,coverage=cov,failed_causes=dict(causes),not_attempted=not_attempted)
            logging.info('No new content; digest not sent.')
            print(body); print(f'No new content; report saved to {out} but not emailed.'); return 0
        # Idempotency is about what the recipient saw: the emailed brief, not the local appendix.
        # Billing metadata can vary on retries of the very same edition.
        note = _cloud_usage_note(stats)
        edition = email_body.removesuffix('\n' + note) if note else email_body
        key=hashlib.sha256(f'{subject}|{edition}'.encode()).hexdigest()[:32]
        recipients=parse_recipients(s.email_to)
        already=store.sent_recipients(key)
        pending=[r for r in recipients if r.casefold() not in already]
        if not pending:
            store.delivery(rid,'skipped_duplicate','All recipients already sent',key)
            status=run_status(errors)
            store.finish_run(rid,status,fetched,analyzed,errors,'Duplicate report; email skipped',
                             archive_path,report_hash,exit_code=0 if status=='success' else 1,publication_status=pub,coverage=cov,failed_causes=dict(causes),not_attempted=not_attempted)
            logging.info('Duplicate report; email skipped.')
            print(f'Same report already sent to all recipients; email skipped. Report saved to {out}.'); return 0 if status=='success' else 1
        store.update_run(rid,stage='sending')
        results=send_email_detailed(s.smtp_host,s.smtp_port,s.smtp_username,s.smtp_password,s.email_from,pending,subject,email_body,s.smtp_starttls,html=email_html,security=s.smtp_security)
        failed=[]
        for res in results:
            store.delivery(rid,'sent' if res['ok'] else 'failed',res.get('error',''),key,res['recipient'])
            if not res['ok']: failed.append(res)
        if failed:
            msg=f"{len(results)-len(failed)}/{len(results)} pending recipient(s) sent; failed: "+', '.join(r['recipient'] for r in failed)
            logging.error(msg)
            store.finish_run(rid,'partial_failed',fetched,analyzed,errors,msg,archive_path,report_hash,exit_code=1,publication_status=pub,coverage=cov,failed_causes=dict(causes),not_attempted=not_attempted)
            print(body); print(msg,file=sys.stderr); return 1
        status=run_status(errors)
        store.finish_run(rid,status,fetched,analyzed,errors,'Some articles failed' if status!='success' else '',
                         archive_path,report_hash,exit_code=0 if status=='success' else 1,publication_status=pub,coverage=cov,failed_causes=dict(causes),not_attempted=not_attempted)
        if status!='success': logging.warning('Run completed with article errors: %d',errors)
        logging.info('Digest sent: articles=%d analyzed=%d errors=%d recipients=%d',fetched,analyzed,errors,len(results))
        return 0 if status=='success' else 1
    except Exception as e:
        store.finish_run(rid,'failed',fetched,analyzed,errors+1,str(e),exit_code=1,
                         publication_status=publication.HOLD,coverage=locals().get('cov'),
                         failed_causes={**locals().get('causes',{}),'integrity':1},
                         not_attempted=locals().get('not_attempted',0))
        logging.exception('Run failed; publication held')
        print(f'Run failed: {e}',file=sys.stderr); return 1
if __name__=='__main__': raise SystemExit(main())
