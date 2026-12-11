import unittest
from opportunity_radar.digest import render_digest, management_note, readiness_of, decision_request

def item(status='watch',score=60,title='t',reason=''):
    return {'title':title,'url':'https://example.invalid/a','source_name':'s','analysis':{},'score':score,'status':status,
            'filter_reason':reason,'evidence_level':'summary','classification':{'article_type':'user_pain','signal_type':'user_pain'},'risk_flag':''}

def news(status='priority',score=88,title='Acme raises guidance'):
    return {'title':title,'url':'https://example.invalid/n','source_name':'News','analysis':{},
            'score':score,'status':status,'filter_reason':'','evidence_level':'summary','evidence_state':'rss_excerpt_only',
            'classification':{'article_type':'funding','signal_type':'payment_demand','buyer_type':'enterprise_it'},'risk_flag':''}

def validation_item(status='priority',score=80,title='real candidate'):
    it=item(status,score,title)
    it['evidence']=[{'id':'e1','quote':'q','field':'summary'}]
    it['evidence_state']='rss_excerpt_only'
    it['market_validation']='single_source'
    it['classification']={'article_type':'user_pain','signal_type':'user_pain','pain_evidence':'repeated'}
    it['analysis']={'actionability':'investigate','summary_zh':title,
                    'facts':[{'ordinal':1,'text':'f','quote':'q','status':'located','evidence_id':'e1'}],
                    'gaps':[{'missing':'m','why_it_matters':'w','how_to_close':'h'}],
                    'actions':[{'step':'s','kind':'verify_fact','done_when':'d'}]}
    return it


LANE_WEIGHTS={
 'A':{'importance':25,'source_reliability':20,'evidence_completeness':20,'novelty':15,'relevance':10,'timeliness':10},
 'B':{'pain_severity':20,'buyer_clarity':15,'payment_evidence':25,'corroboration':15,'feasibility':10,'solution_gap':10,'novelty':5},
 'C':{'technical_maturity':25,'reproducibility':20,'impact_scope':20,'source_reliability':20,'novelty':15}}

def stats(**kw):
    d={'fetched':0,'new':0,'queued':0,'analyzed':0,'failed':0,'skipped':0,
       'lane_weights':LANE_WEIGHTS,
       'lane_thresholds':{l:{'priority':75,'watch':55} for l in 'ABC'}}
    d.update(kw); return d

class Tests(unittest.TestCase):
 def test_sample_mode_disclaims_real_business_judgment(self):
  _,body=render_digest([item('watch',60,'synthetic')],stats(sample_mode=True,fetched=1,analyzed=1),'2026-10-20')
  self.assertIn('不形成真实情报判断',body)
  self.assertIn('演示数据声明',body)
 def test_empty_no_data_is_honest(self):
  subject,body=render_digest([],stats(),'2026-10-20')
  self.assertIn('2026-10-20',subject);self.assertIn('本轮没有从 FreshRSS 获取到文章',body)
 def test_all_skipped_is_not_no_opportunity(self):
  _,body=render_digest([],stats(fetched=10,skipped=10),'2026-10-20')
  self.assertIn('本轮没有新的分析任务',body);self.assertIn('不代表没有机会',body)
 def test_skipped_and_failed_are_not_no_new_content(self):
  _,body=render_digest([],stats(fetched=10,skipped=5,failed=5),'2026-10-20')
  self.assertIn('本轮分析未完成',body)
  self.assertNotIn('本轮没有新增分析任务',body)
 def test_failed_run_is_reported_as_empty(self):
  _,body=render_digest([],stats(fetched=10,failed=3),'2026-10-20')
  self.assertIn('分析结果为空',body)
 def test_a_priority_item_is_traceable_in_the_opportunity_appendix(self):
  _,body=render_digest([news()],stats(fetched=1,analyzed=1),'2026-10-20')
  block=body.split('四、附录 D')[1].split('五、附录 A')[0]
  self.assertIn('Acme raises guidance',block)
 def test_a_selected_item_is_traceable_in_the_appendix(self):
  _,body=render_digest([item('priority',80,'real candidate')],stats(fetched=1,analyzed=1),'2026-10-20')
  self.assertIn('[80/100] real candidate',body)
 def test_the_intelligence_sections_are_always_present(self):
  _,body=render_digest([item('watch',60)],stats(fetched=1,analyzed=1),'2026-10-20')
  for heading in ('一、执行摘要（情报主线）','二、情报整合与长线关注','三、证据与方法',
                  '四、附录 D','五、附录 A','六、附录 B','七、附录 C'):
   self.assertIn(heading,body)
 def test_filtered_grouped_by_reason(self):
  _,body=render_digest([item('filtered',20,'a job',reason='hiring')],stats(fetched=1,analyzed=1),'2026-10-20')
  self.assertIn('招聘/企业动态：1 篇',body)
 def test_stats_line_reports_each_stage(self):
  _,body=render_digest([],stats(fetched=10,new=2,updated=1,queued=3,analyzed=3,failed=1,skipped=7),'2026-10-20')
  self.assertIn('获取 10',body);self.assertIn('新增 2',body);self.assertIn('内容更新 1',body);self.assertIn('已有结果跳过 7',body)
 def test_conclusion_first(self):
  it=validation_item('watch',62,'ParaView crinkle'); it['intelligence_lines']='macro_economy'
  _,body=render_digest([it],stats(fetched=10,analyzed=10),'2026-10-20')
  head=body.split('一、执行摘要（情报主线）\n')[1].split('\n')[0].strip()
  self.assertIn('长线关注',head);self.assertIn('先核实',head)
 def test_next_step_is_inline(self):
  it=item('watch',62,'ParaView crinkle'); it['analysis']={'suggested_next_step':'联系 3 位 ParaView 用户确认复现条件'}
  _,body=render_digest([it],stats(fetched=1,analyzed=1),'2026-10-20')
  self.assertIn('下一步观察：联系 3 位 ParaView 用户确认复现条件',body)
 def test_strategic_note_has_no_raw_tuple(self):
  _,body=render_digest([item('watch',62)],stats(fetched=1,analyzed=1),'2026-10-20')
  self.assertNotIn("('",body)
 def test_rules_are_readable(self):
  _,body=render_digest([],stats(),'2026-10-20')
  self.assertIn('B 通道',body);self.assertIn('付费证据 25',body);self.assertNotIn("{'pain_severity'",body)
 def test_render_only_is_labelled(self):
  s=stats(fetched=10,analyzed=10); s['render_only']=True
  _,body=render_digest([item('watch',60)],s,'2026-10-20')
  self.assertIn('未重新调用模型',body);self.assertNotIn('运行统计：',body)
 def test_evidence_ids_rendered(self):
  it=item('watch',60); it['evidence']=[{'id':'e1','quote':'owners paid','field':'summary','start':0}]
  _,body=render_digest([it],stats(fetched=1,analyzed=1),'2026-10-20')
  self.assertIn('[e1] owners paid',body)
 def test_unlocated_quote_is_never_presented_as_fact(self):
  it=item('watch',60); it['evidence']=[{'id':'e1','quote':'q','field':'summary','start':0},
                                       {'id':'e2','quote':'invented sentence','field':'unlocated','start':-1}]
  _,body=render_digest([it],stats(fetched=1,analyzed=1),'2026-10-20')
  fact_line=next(l for l in body.splitlines() if '事实（可在原文定位）' in l)
  self.assertNotIn('invented sentence',fact_line)
  self.assertIn('未核实引文（原文中未找到，不作为事实）',body)
 def test_no_verified_quote_is_stated_plainly(self):
  it=item('watch',60); it['evidence']=[{'id':'e1','quote':'x','field':'unlocated','start':-1}]
  _,body=render_digest([it],stats(fetched=1,analyzed=1),'2026-10-20')
  self.assertIn('事实（可在原文定位）：无可定位引文',body)
 def test_analysis_record_rendered(self):
  s=stats(fetched=1,analyzed=1); s['model']='qwen'; s['prompt_version']='2'
  _,body=render_digest([],s,'2026-10-20')
  self.assertIn('模型 qwen',body);self.assertIn('提示词 v2',body);self.assertIn('规则 v2',body)
  self.assertNotIn('规则 vv2',body)
 def test_evidence_locator_summary(self):
  it=item('watch',60)
  it['evidence']=[{'id':'e1','quote':'q','field':'summary','start':0},{'id':'e2','quote':'x','field':'unlocated','start':-1}]
  _,body=render_digest([it],stats(fetched=1,analyzed=1),'2026-10-20')
  self.assertIn('1 条可定位 · 1 条无法在原文中定位',body)
 def test_basis_of_preparation_section(self):
  it=item('watch',60); it['evidence']=[{'id':'e1','quote':'q','field':'summary','start':0}]
  _,body=render_digest([it],stats(fetched=10,new=8,queued=6,analyzed=6,counts={'watch':1,'priority':0,'filtered':5}),'2026-10-20')
  self.assertIn('三、证据与方法',body);self.assertIn('漏斗：本轮获取 10',body)
  self.assertIn('口径：本轮进入分析的 6 条',body)
 def test_none_commercial_signal_is_not_appended(self):
  it=item('watch',60); it['analysis']={'summary_zh':'用户报告了下载问题','commercial_signal':'none'}
  _,body=render_digest([it],stats(fetched=1,analyzed=1),'2026-10-20')
  self.assertIn('初判：用户报告了下载问题',body);self.assertNotIn('下载问题 none',body)

 def test_key_judgments_are_capped_at_four(self):
  items=[validation_item('priority',90-i,f'item {i}') for i in range(6)]
  _,body=render_digest(items,stats(fetched=6,analyzed=6),'2026-10-20')
  block=body.split('  关键判断\n')[1].split('  建议行动与验证台账')[0]
  self.assertEqual(block.count('KJ'),4)
 def test_source_audit_section_reports_issues(self):
  s=stats(fetched=1,analyzed=1,source_issues=[{'severity':'warning','source_id':'x','code':'stale_last_verified_at','message':'re-review'}])
  _,body=render_digest([],s,'2026-10-20')
  self.assertIn('来源审计',body);self.assertIn('stale_last_verified_at',body)
 def test_management_note_counts_selected_items_only(self):
  a=item('watch',60,'w'); a['classification']={'article_type':'user_pain','buyer_type':'engineering_team'}
  b=item('filtered',20,'f'); b['classification']={'article_type':'tech','buyer_type':'engineering_team'}
  note=management_note([a,b])
  self.assertIn('入选 1 条',note); self.assertIn('有 1 条面向工程团队',note)

class LegacyRecordTests(unittest.TestCase):
 def test_archived_record_without_an_explicit_state_still_renders(self):
  it=item('watch',60); it['evidence']=[{'id':'e1','quote':'q','field':'summary'}]
  it['evidence_level']='summary'; it.pop('evidence_state',None)
  _,body=render_digest([it],stats(fetched=1,analyzed=1),'2026-10-20')
  self.assertIn('E1 · 摘要引文已定位',body)

 def test_estimate_is_shown_when_it_exceeds_what_we_can_claim(self):
  it=item('watch',60)
  it['evidence']=[{'id':'e1','quote':'q','field':'summary'}]
  it['evidence_basis']='excerpt'; it['content_basis_estimate']='full_text'
  _,body=render_digest([it],stats(fetched=1,analyzed=1),'2026-10-20')
  self.assertIn('内容完整性估计',body)
  self.assertIn('content_access_level=full_text',body)

 def test_estimate_hint_is_absent_when_the_source_is_reviewed(self):
  it=item('watch',60)
  it['evidence']=[{'id':'e1','quote':'q','field':'summary'}]
  it['evidence_basis']='full_text'; it['content_basis_estimate']='full_text'
  _,body=render_digest([it],stats(fetched=1,analyzed=1),'2026-10-20')
  self.assertNotIn('内容完整性估计',body)

 def test_evidence_scope_is_printed_in_the_appendix(self):
  it=item('watch',60); it['evidence']=[{'id':'e1','quote':'q','field':'summary'}]
  it['evidence_state']='multi_source_coverage'
  _,body=render_digest([it],stats(fetched=1,analyzed=1),'2026-10-20')
  self.assertIn('证据口径',body)
  self.assertIn('尚未核对这些来源是否独立',body)

class OutputConsistencyTests(unittest.TestCase):
 """Every surface must describe the same item the same way."""
 def _rich(self):
  it=validation_item('priority',80,'same item')
  return it
 def test_brief_and_card_agree_on_evidence_and_validation(self):
  _,body=render_digest([self._rich()],stats(fetched=1,analyzed=1),'2026-10-20')
  brief=body.split('四、附录 D')[1].split('五、附录 A')[0]
  self.assertIn('E1 · 摘要引文已定位',brief)
  self.assertIn('单一来源',brief)
  card=next(l for l in body.splitlines() if l.startswith('   证据：'))
  self.assertIn('E1 · 摘要引文已定位',card)
 def test_multi_source_is_described_as_coverage_in_every_surface(self):
  from opportunity_radar.render_html import render_html
  it=self._rich(); it['market_validation']='multi_source'; it['evidence_state']='multi_source_coverage'
  _,body=render_digest([it],stats(fetched=1,analyzed=1),'2026-10-20')
  html=render_html([it],stats(fetched=1,analyzed=1),'2026-10-20')
  for surface in (body,html):
   self.assertIn('多来源覆盖',surface)
   self.assertIn('未核对',surface)
   self.assertNotIn('交叉验证已通过',surface)
 def test_one_evidence_vocabulary_only(self):
  from opportunity_radar import digest
  self.assertFalse(hasattr(digest,'EVIDENCE_LABEL'))

class DistributionTests(unittest.TestCase):
 """A quota decides what is printed, not what an item is worth."""
 def _deferred(self):
  it=item('priority',94,'供应链中断公告'); it['distribution']='deferred'
  return it
 def test_deferred_item_keeps_its_verdict_in_the_appendix(self):
  _,body=render_digest([self._deferred()],stats(fetched=1,analyzed=1),'2026-10-20')
  self.assertIn('本期未纳入分发（来源单期配额）：1 条',body)
  self.assertIn('优先验证 · 94/100',body)
  # It must not also appear as a normal reading card.
  self.assertNotIn('1. [94/100] 供应链中断公告',body)
 def test_headline_reports_deferral_instead_of_no_signal(self):
  _,body=render_digest([self._deferred()],stats(fetched=1,analyzed=1),'2026-10-20')
  head=body.split('一、执行摘要（情报主线）\n')[1].split('\n')[0]
  self.assertIn('未进入阅读区',head)
  self.assertNotIn('没有信号通过筛选门槛',head)
 def test_stats_line_separates_verdict_from_distribution(self):
  _,body=render_digest([self._deferred()],stats(fetched=1,analyzed=1),'2026-10-20')
  self.assertIn('优先验证：1',body)
  self.assertIn('未纳入分发：1',body)
 def test_management_note_explains_the_deferral(self):
  from opportunity_radar.digest import management_note
  note=management_note([self._deferred()])
  self.assertIn('不代表价值较低',note)
 def test_html_shows_deferred_separately_from_filtered(self):
  from opportunity_radar.render_html import render_html
  html=render_html([self._deferred()],stats(fetched=1,analyzed=1),'2026-10-20')
  self.assertIn('本期未纳入分发',html)
  self.assertIn('优先验证 · 94/100',html)

class FailureReportingTests(unittest.TestCase):
 def test_a_failed_run_is_not_reported_as_no_new_tasks(self):
  from opportunity_radar.digest import empty_reason
  reason=empty_reason({'fetched':10,'analyzed':0,'failed':5,'skipped':5})
  self.assertIn('分析结果为空',reason)
  self.assertNotIn('没有新的分析任务',reason)

class EmptyReportTests(unittest.TestCase):
 def test_empty_briefing_states_the_evidence_distribution_as_none(self):
  _,body=render_digest([],stats(),'2026-10-20')
  self.assertIn('证据等级分布 无。',body)

class CoverageDisclosureTests(unittest.TestCase):
 def test_partial_coverage_is_named_in_the_headline_and_the_body(self):
  _,body=render_digest([item()],stats(fetched=10,queued=10,analyzed=6,failed=4,coverage=0.6,
        publication_status='PASS_WITH_LIMITATIONS',failed_causes={'http_5xx':4},not_attempted=0))
  self.assertIn('未完整完成',body);self.assertIn('覆盖率 60%',body)
  self.assertIn('运行完整性',body);self.assertIn('服务端错误 5xx 4',body)
 def test_a_breaker_is_visible_in_the_report(self):
  _,body=render_digest([item()],stats(fetched=10,queued=10,analyzed=9,failed=0,not_attempted=1,
        coverage=0.9,publication_status='PASS',failed_causes={'circuit_open':1}))
  self.assertIn('熔断后未尝试 1 篇',body)
 def test_a_complete_run_does_not_claim_a_gap(self):
  _,body=render_digest([item()],stats(fetched=5,queued=5,analyzed=5,coverage=1.0,publication_status='PASS'))
  self.assertNotIn('运行完整性',body)

class ConflictSectionTests(unittest.TestCase):
 def test_conflicts_are_printed_with_both_values(self):
  _,body=render_digest([item()],stats(fetched=1,analyzed=1,conflicts=[
      '冲突主张：1 组（记录，不判定对错）',
      '  · COCA COLA CO · capex · 2017-01-01/2017-12-31 · USD（restatement）']))
  self.assertIn('数据冲突',body)
  self.assertIn('COCA COLA CO',body)
 def test_no_conflicts_no_section(self):
  _,body=render_digest([item()],stats(fetched=1,analyzed=1))
  self.assertNotIn('数据冲突',body)



class EmailEditionTests(unittest.TestCase):
 """The mail carries the brief; traceability lives in the database and archive."""
 def _items(self):
  it=item('priority',80,'real candidate'); it['evidence']=[{'id':'e1','quote':'q','field':'summary'}]
  return [it]

 def test_email_edition_omits_appendices(self):
  _,body=render_digest(self._items(),stats(fetched=1,analyzed=1,model='claude-sonnet-5',prompt_version='10',prompt_hash='abc12345'),'2026-10-20',include_appendix=False)
  self.assertIn('今日认知主线',body)
  self.assertIn('深度信号（商业逻辑与认知破壁）',body)
  for removed in ('三、证据与方法','四、附录 D','五、附录 A','六、附录 B','七、附录 C','提示词 v10','abc12345','完成标准','切入点'):
   self.assertNotIn(removed,body)
  self.assertIn('已归档至本地数据库',body)

 def test_email_edition_uses_three_tier_funnel_and_folds_noise(self):
  long_insight='这是一段超过八十个字符的完整商业与认知启示说明，绝对不应该在渲染阶段被截断成省略号，必须完整展示给读者阅读。'
  t1=validation_item('priority',88,'high value signal')
  t1['analysis']['so_what']=long_insight
  t2=item('watch',62,'industry watch item')
  t2['analysis']={'action_title':'行业风向测试','so_what':'大厂试水新入口，保持关注','relevance':'peripheral','actionability':'none'}
  t2_noise=item('watch',60,'DealBook empty summit')
  t2_noise['analysis']={'action_title':'DealBook 空谈峰会','so_what':'无实质数据与商业增量','relevance':'none','actionability':'none'}
  t3=item('filtered',20,'noise pr',reason='no_business_signal')
  _,body=render_digest([t2,t2_noise,t3,t1],stats(fetched=4,analyzed=4),'2026-10-20',include_appendix=False)
  self.assertIn('1. [综合信号] high value signal',body)
  self.assertIn(long_insight,body)
  self.assertNotIn('…',body)
  self.assertIn('商业与经济速览（30 秒拓宽视野）',body)
  self.assertIn('行业风向测试：大厂试水新入口，保持关注',body)
  self.assertNotIn('DealBook 空谈峰会',body)
  self.assertNotIn('noise pr',body)
  self.assertIn('已自动过滤 2 篇无实质数据的峰会空谈、统计预告及品牌赞助噪音',body)

 def test_email_edition_strips_duplicated_field_prefixes_and_dedupes_same_story(self):
  t1=validation_item('priority',88,'AWS AgentCore payments')
  t1['published']='2026-12-09T10:00:00+00:00'
  t1['analysis']['action_title']='AWS 把 agent 支付做成托管层。'
  t1['analysis']['summary_zh']='【核心事实】AWS 发布 AgentCore 托管支付。'
  t1['analysis']['so_what']='【商业与认知启示】平台收走信任控制层。'
  dup1=item('watch',77,'Hawley Introduces AI Data Center Moratorium Bill to Protect American Families')
  dup1['source_name']='U.S. Senate (.gov)'
  dup1['url']='https://senate.example/1'
  dup1['analysis']={'action_title':'美参议员提AI数据中心暂停法案','so_what':'【商业与认知启示】算力基建面临地方政治风险。','relevance':'adjacent','actionability':'monitor'}
  dup2=item('watch',68,'Senator Hawley introduces a data center moratorium bill, the first from a Republican')
  dup2['source_name']='TechCrunch AI'
  dup2['url']='https://tc.example/2'
  dup2['analysis']={'action_title':'数据中心暂停令首现共和党','so_what':'【商业与认知启示】数据中心审批政治化。','relevance':'adjacent','actionability':'monitor'}
  _,body=render_digest([t1,dup1,dup2],stats(fetched=3,analyzed=3),'2026-12-10',include_appendix=False)
  self.assertNotIn('核心事实：【核心事实】',body)
  self.assertNotIn('商业与认知启示：【商业与认知启示】',body)
  self.assertNotIn('：【商业与认知启示】',body)
  self.assertIn('2026-12-09',body)
  self.assertNotIn('。；',body)
  self.assertIn('美参议员提AI数据中心暂停法案',body)
  self.assertNotIn('数据中心暂停令首现共和党',body)
  self.assertIn('另见 TechCrunch AI',body)

 def test_email_funnel_enforces_source_diversity_and_carried_over_label(self):
  items=[]
  for i in range(4):
   it=item('watch',80-i,f'Blog post {i}')
   it['source_name']='Prolific Blog'
   it['url']=f'https://blog.example/{i}'
   it['analysis']={'action_title':f'单源观点 {i}','so_what':f'单源启示 {i}','relevance':'adjacent','actionability':'monitor'}
   items.append(it)
  other=item('watch',65,'Macro indicator shift')
  other['source_name']='BEA News'
  other['url']='https://bea.example/1'
  other['analysis']={'action_title':'美国宏观消费分化','so_what':'关注真实消费支出结构','relevance':'adjacent','actionability':'monitor'}
  items.append(other)
  _,body=render_digest(items,stats(fetched=5,analyzed=0,skipped=5),'2026-12-10',include_appendix=False)
  self.assertIn('本轮无新增分析，沿用最新结果',body)
  self.assertIn('美国宏观消费分化',body)
  # Prolific Blog gets capped at 2 before backfilling, so BEA News appears ahead of Blog post 2/3
  self.assertLess(body.index('美国宏观消费分化'),body.index('单源观点 2'))

 def test_email_funnel_prioritizes_fresh_items_and_preserves_cross_domain_macro_signals(self):
  stale_t1=validation_item('priority',95,'Old Ignite Keynote')
  stale_t1['published']='2026-11-17T08:00:00+00:00'
  stale_t1['source_name']='Microsoft Blog'
  stale_t1['intelligence_lines']='technology_research'
  stale_t1['analysis']['action_title']='旧月度发布会回顾'
  stale_t1['analysis']['relevance']='core'

  fresh_tech=[]
  for i in range(6):
   it=validation_item('priority',88-i,f'Fresh AI Launch {i}')
   it['published']='2026-12-11T08:00:00+00:00'
   it['source_name']=f'Tech Source {i}'
   it['url']=f'https://tech{i}.example/a'
   it['intelligence_lines']='technology_research'
   it['analysis']['action_title']=f'新鲜 AI 商业进展 {i}'
   it['analysis']['relevance']='core'
   fresh_tech.append(it)

  macro=item('watch',72,'FRED Treasury Convenience Yield')
  macro['published']='2026-12-10T08:00:00+00:00'
  macro['source_name']='FRED Blog'
  macro['url']='https://fred.example/1'
  macro['intelligence_lines']='macro_economy'
  macro['analysis']={'action_title':'美债便利收益率下降','so_what':'央行买盘未能托住安全资产溢价','relevance':'adjacent','actionability':'monitor'}

  empty_notice=item('watch',70,'District Plan')
  empty_notice['published']='2026-12-11T08:00:00+00:00'
  empty_notice['source_name']='Local Gov'
  empty_notice['url']='https://local.example/1'
  empty_notice['intelligence_lines']='policy_regulation'
  empty_notice['analysis']={'action_title':'某区规划仅发布解读标题，未披露任何可量化项目与投入','so_what':'仅发布解读标题','relevance':'adjacent','actionability':'monitor'}

  from opportunity_radar.digest import email_funnel
  res=email_funnel([stale_t1,*fresh_tech,macro,empty_notice],date_label='2026-12-12')
  t1_titles=[x['title'] for x in res['t1']]
  t2_titles=[x['headline'] for x in res['t2']]
  self.assertNotIn('旧月度发布会回顾',t1_titles)
  self.assertIn('美债便利收益率下降',t2_titles)
  self.assertNotIn('某区规划仅发布解读标题，未披露任何可量化项目与投入',t1_titles+t2_titles)

 def test_email_edition_keeps_excluded_counts_visible(self):
  it=item('priority',94,'supply'); it['distribution']='deferred'
  _,body=render_digest([it],stats(fetched=1,analyzed=1),'2026-10-20',include_appendix=False)
  self.assertIn('未纳入分发 1 条',body)
  self.assertIn('本地数据库',body)

 def test_email_edition_still_discloses_partial_coverage(self):
  _,body=render_digest(self._items(),stats(fetched=10,queued=10,analyzed=6,failed=4,coverage=0.6,
        publication_status='PASS_WITH_LIMITATIONS'),'2026-10-20',include_appendix=False)
  self.assertIn('覆盖率 60%',body)
  self.assertIn('运行完整性',body)

 def test_split_report_keeps_the_appendices_for_storage(self):
  from opportunity_radar.digest import split_report
  _,body=render_digest(self._items(),stats(fetched=1,analyzed=1),'2026-10-20')
  brief,sections=split_report(body)
  self.assertNotIn('四、附录 D',brief)
  self.assertEqual([k for k,_,_ in sections],['appendix_d','appendix_a','appendix_b','appendix_c'])
  self.assertTrue(sections[0][2].startswith('四、附录 D'))
  self.assertIn('七、附录 C',sections[3][2])


class ReadinessTests(unittest.TestCase):
 def test_existing_purchase_is_validation_not_decision(self):
  it=validation_item('priority',80,'paid user complaint')
  it['classification']['buyer_payment_evidence']='existing_purchase'
  it['analysis']['actionability']='investigate'
  self.assertEqual(readiness_of(it),'validation')

 def test_explicit_budget_with_evidence_and_action_is_decision(self):
  it=validation_item('priority',80,'budgeted buyer')
  it['classification']['buyer_payment_evidence']='explicit_budget'
  it['analysis']['actionability']='decide'
  it['market_validation']='multi_source'
  it['evidence_state']='full_text_verified'
  self.assertEqual(readiness_of(it),'decision')

 def test_same_family_coverage_is_not_independent_enough_for_a_decision(self):
  it=validation_item('priority',80,'budgeted buyer')
  it['classification']['buyer_payment_evidence']='explicit_budget'
  it['analysis']['actionability']='decide'; it['evidence_state']='full_text_verified'
  it['market_validation']='multi_source'
  it['event']={'independent_corroboration':False,'source_families':['one-family'],
               'independent_source_units':1,'members':[{},{}]}
  self.assertEqual(readiness_of(it),'validation')

 def test_two_source_families_with_budget_are_decision_grade(self):
  it=validation_item('priority',80,'budgeted buyer')
  it['classification']['buyer_payment_evidence']='explicit_budget'
  it['analysis']['actionability']='decide'; it['evidence_state']='full_text_verified'
  it['event']={'independent_corroboration':True,'source_families':['a','b'],
               'independent_source_units':2,'members':[{},{}]}
  self.assertEqual(readiness_of(it),'decision')

 def test_title_only_signal_is_monitor(self):
  it=validation_item('priority',80,'title only')
  it['evidence']=[]; it['evidence_state']='title_only'
  it['analysis']['facts']=[]
  self.assertEqual(readiness_of(it),'monitor')

 def test_single_forum_post_is_validation_when_pain_repeats(self):
  it=validation_item('watch',60,'forum pain')
  self.assertEqual(readiness_of(it),'validation')


class DecisionSummaryTests(unittest.TestCase):
 def test_no_decision_grade_item_says_so_before_detail(self):
  _,body=render_digest([validation_item('watch',60)],stats(fetched=1,analyzed=1),'2026-10-20')
  head=body.split('一、执行摘要（情报主线）\n')[1].split('\n')[0]
  self.assertIn('不据此投入',head)
  self.assertIn('决策级 0',body)

 def test_decision_request_is_explicit_and_defaults_to_no_investment(self):
  items=[validation_item('watch',60)]
  request=decision_request(items,stats(fetched=1,analyzed=1))
  self.assertIn('限时验证',request)
  self.assertIn('默认不投入',request)

 def test_verification_ledger_names_gap_and_stop_condition(self):
  _,body=render_digest([validation_item('watch',60,'ledger candidate')],stats(fetched=1,analyzed=1),'2026-10-20')
  ledger=body.split('验证台账（候选')[1]
  self.assertIn('关键缺口',ledger)
  self.assertIn('停止条件',ledger)
  self.assertIn('不是市场规模或收入预测',ledger)

 def test_risk_register_is_a_table_not_a_bullet_list(self):
  _,body=render_digest([validation_item('watch',60)],stats(fetched=1,analyzed=1),'2026-10-20')
  block=body.split('  风险与反证\n')[1].split('  监测清单')[0]
  self.assertIn('风险 | 触发条件 | 影响 | 应对',block)
  self.assertIn('单一来源',block)

 def test_validation_records_are_shown_in_the_judgment_and_ledger(self):
  it=validation_item('watch',60,'validated candidate')
  it['validation']=[{'kind':'interview','result':'supports','note':'买方确认预算','recorded_at':'2026-11-12T00:00:00+00:00'}]
  _,body=render_digest([it],stats(fetched=1,analyzed=1),'2026-10-20')
  self.assertIn('验证记录：访谈 / 支持',body)
  self.assertIn('验证记录（最近）',body)
  self.assertIn('买方确认预算',body)

 def test_v9_executive_fields_override_fallbacks(self):
  it=validation_item('watch',60,'v9 item')
  it['analysis'].update({'action_title':'模型给出的完整执行标题',
                         'so_what':'模型给出的决策含义。',
                         'why_now':'本周发布新版本。',
                         'kill_criteria':['两周内找不到第二来源']})
  _,body=render_digest([it],stats(fetched=1,analyzed=1),'2026-10-20')
  self.assertIn('KJ1｜模型给出的完整执行标题',body)
  self.assertIn('影响（so what）：模型给出的决策含义。',body)
  self.assertIn('时效性：本周发布新版本。',body)
  self.assertIn('停止条件：两周内找不到第二来源',body)


class ProvenanceRenderingTests(unittest.TestCase):
 def test_youtube_and_search_provenance_are_printed(self):
  it=validation_item('watch',60,'provenance item')
  it['youtube']={'channel':'Test Channel','transcript_kind':'auto',
                 'excerpt_start':75.0,'excerpt_end':180.0}
  it['discovery']={'provider':'google_news','query_id':'gnews-ai',
                   'publisher':'Reuters','page_status':'not_attempted'}
  s=stats(fetched=1,analyzed=1,
          youtube={'candidates':2,'selected':1,'fetched':1,'analyzed':1,'skipped_reason':{}},
          discovery={'queries':1,'candidates':3,'selected':1,'page_fetched':0,
                     'page_skipped':0,'providers':{'google_news':3}})
  _,body=render_digest([it],s,'2026-10-20')
  self.assertIn('YouTube：Test Channel · 字幕 自动字幕',body)
  self.assertIn('公开检索：google_news · gnews-ai',body)
  self.assertIn('YouTube 字幕：候选 2',body)
  self.assertIn('公开检索：查询 1',body)
  self.assertIn('按 E1 上限处理',body)


class ReadabilityTests(unittest.TestCase):
 """Wording fixes: no slot-filled grammar, no repeated evidence row, a real watch trigger."""
 def test_lane_b_implication_reads_as_a_sentence(self):
  from opportunity_radar.digest import _implication
  it=validation_item('priority',80,'grammar check')
  it['classification']['buyer_type']='engineering_team'
  it['classification']['delivery_fit']='custom_tool'
  it['analysis']['pain_point']='无法动态获取面名称'
  text=_implication(it)
  self.assertIn('工程团队面临「无法动态获取面名称」的问题',text)
  self.assertNotIn('存在「',text)

 def test_readiness_reason_does_not_repeat_evidence_basis(self):
  from opportunity_radar.digest import readiness_reason, _evidence_basis
  it=validation_item('priority',80,'dedupe check')
  reason=readiness_reason(it)
  basis=_evidence_basis(it)
  self.assertEqual(reason,'可执行性：调查')
  self.assertIn('E1',basis)
  self.assertNotIn('E1',reason)

 def test_watch_trigger_is_the_unresolved_fact_not_the_action(self):
  from opportunity_radar.digest import _watch_rows
  it=validation_item('watch',60,'watch trigger check')
  rows=_watch_rows([it])
  self.assertEqual(len(rows),1)
  _,trigger,_=rows[0]
  self.assertEqual(trigger,'一旦确认：m')
