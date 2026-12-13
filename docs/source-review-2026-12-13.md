# 2026 年 12 月 13 日信源复核

生产读取 config/sources.local.csv。76 个登记项中 42 个启用，18 个已核准但停用，16 个仍待复核。另有 4 条开启的定向检索。不要用默认示例注册表统计生产覆盖率。

按上海时间 11 月 14 日至 12 月 13 日查询，articles 与 analyses 按 article_key 联接后 754 条，187 条来自 search: 前缀。这里统计的是现存分析，不能据此还原每次模型调用。期间有 32 次运行，15 次 success。按 run_id 去重，在这 15 份归档中通过邮件纯文本匹配非空文章链接，命中 58 条，其中 4 条是检索来源。早期模板不一定逐条列出链接，不能把两个分母相除当作渠道转化率。12 月 12 日刚调整过信源，旧窗口不代表当前结构。

## 本周先验证三件事

| 需要回答的问题 | 优先考虑的一手材料 | 接入判断 |
| --- | --- | --- |
| 云厂商资本开支、折旧、合同承诺是否同步变化 | [SEC EDGAR](https://www.sec.gov/search-filings/edgar-application-programming-interfaces) 的 10-Q、10-K 和公司事实数据 | 已有 SEC 采集器，12 月 13 日为 not_configured。需要真实联系信息 OR_INGEST_SEC_USER_AGENT。采集器有独立存储，开通后也不会自动写入日报。优先看微软、Alphabet、亚马逊、Meta、英伟达的披露 |
| 芯片订单与营收表现是否一致 | [台积电月度营收](https://investor.tsmc.com/chinese/monthly-revenue/2026) | 每月看一次同比与累计变化，台积电整体收入不能等同于 AI 收入。先做人工参照，避免日更重复 |
| 国内价格、工业和消费数据究竟怎样变化 | [国家统计局数据发布库使用说明](https://www.stats.gov.cn/zs/tjws/jbtjzswd/tjzn/202412/t20241216_1957774.html) | 原 cn-nbs 只抓标题，近 7 篇均过滤。本机 RSS 导航地址不是可直接解析的 XML。优先查正式数据表、发布期和同比口径，保留评论作为解读 |

## 暂不扩容

- 旧 us-fed 综合新闻稿 14 篇全过滤。[G.17](https://www.federalreserve.gov/feeds/g17.html) 是更窄的工业产出线索，但本机试取 g17.xml 为 403。不要用公告标题代替指标。
- [英伟达 IR](https://investor.nvidia.com/investor-resources/rss/default.aspx) 列出 SEC 文件订阅，旧登记里没有此地址。本机试取返回 403。现有 newsroom 已启用，不再重复加新闻稿。
- us-bls 的旧 RSS 反复提供过期条目，独立 BLS、EIA、Federal Register 在 12 月 13 日同步记录均为 ok。保留结构化通道。
- 先看三封真实混合版邮件。每封只记一条最值得保留的消息、一条浪费时间的消息和一处缺少原始依据的判断。高频转载源可以替换，季度财报和低频政策源不按 30 天零命中删除。暂不建立新的打分、追踪或标签系统。
