# A01 定向独立复核

2026-12-04 07:46 UTC 取证。基线为 `fe0752e` 后共享工作树，读取 `progress.md`、完整 `MASTER_TRACKER.md` 后检查代码与原始收据。结论：**FAIL，A01-L2-03、06 未闭合，07 定向通过，08 全国读模型通过但台账仍有口径缺口**。

## Findings

### A01-L2-03 · P1 · 已绑定资料和两个取样时次，未强制执行本机与时限

- **已证**：注册只接受连接器卡片的 `(dataset, version)`，并比对数据库中的完整资料内容；Run 和 Batch 固定抓取所用版本。`national_source.py:21`、`:31`、`:36` 将样本限定为 2026-12-04 北京时间 15:00、16:00 两个整点，仅计划 Run 可出站，每窗已有一次保留即拒绝。`writer.py:94` 和 `:167` 只写 AQI 并去掉该样本原附带字段；`research_access.py:190` 的新链拒绝这类产品导出。`s06-0a873db28150/pytest.json` 记录 3 项定向 PG PASS（离线）；不含真实 HTTP、期限测试或恢复测试。
- **未证／有反例**：卡片第 9–11 行明示这不是总站许可证，时次、单次读取、只限本机、复核即回收及最迟 12:00 UTC 是此次研究边界；不支持常态归档、公开服务、向答辩受众展示或长期留存。通常的 `CNEMC_MODE=periodic` 同样允许在一般库登记该资料 (`admission.py:148`；`registration.py:59`)；实验的显式武装、临时库、回环仅由脚本提供。`publication_runs()` (`national_source.py:61`) 没有当前时刻、复核状态或隔离运行时条件。V4 §4 要求明确例外由相关入口执行，这里只约束观察时刻，未约束留存/访问期限。最小反例：在可处置 PG 放入该卡片的一条合格计划 Run/Revision/Receipt，将请求时钟推进到 2026-12-04 12:00 UTC 或复核结束后，已认证 GET 全国快照/精确读仍命中这条数据；从同一关系选取的逐时、研究统计和管理员账本也不因期限而主动退出。这是静态路径反例，未在运行中的实源环境复现。
- **回收边界**：`r0810_live_national.py:730` 的正常路径会结束 Worker/Beat/Redis、关闭回环 WSGI 并拆除 `network=none` 的 tmpfs PG；浏览器路由限同源，脚本只留计数，不另存图表或真实行。`r0810_live_national.py:760` 把 `cleanup` 定义为标签下 Docker 对象为空，并在清理本地路径前写入 `completed_at`；`rmtree(ignore_errors=True)` 不确认浏览器临时目录或其他本地路径消失；单进程 `alarm` 不是异常终止后的独立回收。既有四份 `real_L` 预跑收据在首槽前失败，空 Docker 对象不能证明有样本后的回收已验。最小修复方向：此卡片仅可用于明确的临时实验运行；在统一样本读取关系以 DB 时钟失效，复核结束即退役；回收完成时间和剩余资源一起核验。勿为此恢复逐用途许可系统。

### A01-L2-06 · P2 · 零 UseGrant 操作面已接入，执行发现仍宣称不可执行的样本操作

- **已证**：`s07-b-769bdece6937/V01/result.json` 的单 Beat F 自然触发一次、一次来源读取，管理会话看到 jobs、ledger、operations、quality、run、window 且普通读者均被拒；旧边界 Window/Run 拒绝、质量隐藏；计划接替及其回执、CSRF 和角色隔离通过。`s07_admin.py:172`、`:277` 按可用 Run 查候选账本，详情拒绝排除的 Run。
- **未闭合**：`s08_management_catalog.py:100` 对 `purpose=execute` 做时间、端点和预算判定，但不应用样本仅允许 `scheduled` 的条件；同一校验允许 `services.py:114` 对手动/复查登记，`reserve()` 才拒绝 (`services.py:404`)。最小反例：在首次取样目标小时内、未预留、已启用且请求预算充足时，由有 `run_collection` 权限的用户请求 `/api/v1/admin/catalog/products/?purpose=execute&reason=manual&target=<样本时次>`，得到 A01 选项，POST `/api/v1/admin/collection-runs/` 却只登记一个必被 Worker 以 `outside_source_sample` 拒绝的 Run。此反例由代码推导，F 卡片不包含 `scheduled` 限制，因而原管理收据不能覆盖。执行发现和登记应共用样本的原因门；复核读本身不应被禁。

### A01-L2-08 · P2 · 全国读模型通过，台账有效口径仍可能受歧义贡献污染

- **已证**：`projection.py:53` 的 `Exists` 按修订 FK 查全部第二条 `first/content_changed`，不按产品、批次或署名过滤；`duplicate` 不改变原血缘。`s07-b-e8e430dba4e7/V01/result.json` 为真实 PG/Redis/Worker 接 F，分别注入同产品和不同产品原始回执。`r08_l_chain.py:548` 的反例中，全国分页、地图、逐时分母和精确读按预期移除该城，反例改为 `duplicate` 又恢复原署名。不是实源回执复验。
- **台账缺口**：`collection/queries.py:111` 只在同窗混合或 `source_endpoint(product)` 为真时限定当前修订来自 `publication_receipts`；`source_endpoint` 的 `PROFILES` 不含 A01，因此普通纯 A01 时窗仍将歧义修订计入 V。可沿用同一 F 反例：不插入坏 Run，仅对同一 A01 修订追加一个不同产品的原始回执，比较全国页与管理员 Window 详情/`operations/trends`。前者隐藏读数，后两者按当前 revision quality 仍计入 V；趋势的首次观测标志另按原 `first` 存在性形成 (`s07_admin.py:589`)。建议区别实际到报/接收的 O、可核对的 V 和供复核的原收据；不隐匿或删除原收据。现有 F 反例不查纯窗 V，也没有执行该 HTTP 反例。

### A01-L2-07 · PASS · 同窗受限 Run 不覆盖可用投影

`source_status.py:65` 在选最新事件前先限制 Run 集合；实际 SQL 同查 Run/Item/Batch/Receipt 关系。`collection/queries.py:273`、`:410` 用同一集合裁剪视图，混窗隐藏全窗结果、前序和原 E；列表同用该关系。`s07-b-e8e430dba4e7/V01/result.json` 及 `r08_l_chain.py:492` 的较新受限失败/限频 Run 注入，证明适用 Run 的 `source_event`/时刻仍原值，合法明细可读，受限深链拒绝，混窗 E 未冒用。已执行的是 F 公共 HTTP 和直接调用管理员域接口，不是实源双账户全流程，也不解除 03 的过期风险。

## 收据范围

- F `s07-b-e8e430dba4e7` (`source_sha256=30eca6127cea06694e8fa084e446726c19bd5212c2fc21ba928bc4a143f55427`) 与 `s07-b-769bdece6937` 证明不同代码快照下的定向行为。`s06-0a873db28150` 仅证明本地构造资料、登记时窗和出站保留检查。
- 实源 **NOT RUN（独立复核未执行）**：截至取证，四份 `real_L` 原收据 (`s07-b-11648686b7d0`、`34bc3cb7a1dd`、`de680db34388`、`1191733dec7f`) 均在首槽前 `FAIL`，无真实快照。未触碰另一个在途 A01。正式 SQL 对账脚本实际联结 City、Identifier、Revision、Receipt、Batch、RunItem、Run、Window、SourceReference，也读取同源 Session API 与正式页面；有代码不等于已通过。该脚本按 Run reservation 和响应计数，不是独立线上的请求日志；后续两槽实收据和回收应分列核验。
- 本复核不作外部法律/授权判断，不运行采集、不操作在途服务/数据库、不操作 Git，不复跑 F。未审全量性能、迁移或其他产品。审查时主要文件 SHA-256 前缀：`national_source.py:bcb105e13edf`、资料卡 `4f5c4a10aece`、`projection.py:988b1e91525c`、`source_status.py:de1de1362809`、`collection/queries.py:fc7fb3cde1a9`、`s08_management_catalog.py:da804f1c6305`、实源脚本 `d6f0c699e463`。
