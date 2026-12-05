# 09.4-ADMIN：采集、质量、运行管理操作

独立只读复核 `/root/runtime_baseline`：现行 resolver 为 51 路径、68 操作；其中 21 条管理路径、29 操作。两个账号管理操作见 [ACC](account-operations.md)。此处其他 27 项的匿名 403 均见 `test_actual_cookie_errors_and_framework_boundaries`；其中 26 项在 `s06-81803c735fb2/pytest.json` 有直接 2xx 见证，不等同于最终 27 项的全部行为通过。

|operationId|成功/拒绝见证及第 09 阶段适用范围|
|---|---|
|`submitFixtureRun`|本阶段隔离 `s07-b-0a7c59c4a811/V12/admin.json`：普通账号 403、具名账号 POST 202，同一 FixtureRun 在 Worker 中 `succeeded`，对应旧查询读到一条合成观测。不是外部实采。|
|`listHistoryImports`|`test_history_status_is_owned_or_reviewed_and_does_not_expose_staging`：本人/具名审阅分页 200、隐匿私有暂存信息。实库 M08 历史列表 200，具名审阅账号所见首批 1 条与 SQL 相符，见下方核读。|
|`submitHistoryImport`|同上与 `test_history_enqueue_rechecks_winning_pg_commit`：202、分发未知 503、失权/重复 403。真实 H 提交一次并入 Batch 2。|
|`readHistoryImport`|同上：本人 200、越权 403；实际 H attempt 先锁超时 503，后读回 200/succeeded、stage cleared，无重投。M08 后续从原列表点击详情及刷新均 200，关闭还焦。|
|`readObservationEvidence`|`test_phase02_visibility_action_reasons_and_evidence_routes` 等：键、候选、批次 200，错参数/越权/撤批受拒。真实 Batch 12 与修订 12535 独立读回。|
|`listCollectionJobs`|`test_admin_discovery_filters_before_paging_and_links`：先按权限筛再分页，Job 列表与详情链接相符。实库 Job 5 可见；实库跨页未验。|
|`createCollectionScheduleDraft`|`test_configure_only_and_original_receipt` 等：201 不投递、幂等；失权 403/命令冲突 409。实际 A03/A07/A05 有各自草稿。|
|`readCollectionSchedule`|`test_schedule_read_rejects_query_parameters` 等：具名 200、未知参数 400、缺权 403。真实 Job 5 预览；未在实库制造冲突。|
|`changeCollectionSchedule`|`test_concurrent_predecessor_proposal_is_serialized`、`test_future_window_blocks_activation` 等：propose 201，activate/discard 200，403/409。Job 5 原激活回执可查；隔离后继激活、回执归属与 CSRF 已验。|
|`listCollectionRuns`|`test_admin_discovery_filters_before_paging_and_links`：200、错游标 400。真实 Job 运行历史进入自然 Run。|
|`submitCollectionRun`|`test_v17_manual_submission_checks_session_after_job_wait`：202 或等待时失权后 403、未偷投；正式 A04 手动请求 202、一次投递、Batch 4。自然窗不计此 POST。|
|`readCollectionRun`|`test_v05_v16_pre_manifest_failure_ledger` 等：200，包括清单前失败的有据状态，无批次不伪造。实际 A07 运行可查。|
|`redeliverCollectionRun`|`test_v04_v17_legacy_and_idempotent_redelivery` 等：同 Run 202、重复信封幂等，400/403/409；隔离 Redis 重投见 09.7。A01 同窗自动重试不是此 POST。|
|`readCollectionJob`|`test_v04_five_command_contracts` 等：200 返回控制版本；只配计划不可执行。真实 Job 5 可查。|
|`changeCollectionJob`|同上与 `test_v04_v17_cross_job_control_and_same_reason_worker_pause`：四种控制动作、版本与共享闸门冲突。真实 Job 暂停/恢复 v1→2→3；未实库强制源/产品恢复。|
|`listCollectionWindows`|`test_admin_discovery_filters_before_paging_and_links`：200，处置/不可见窗口不披露。隔离 HTTP 根据目录找到 F 窗；不以正式窗口详情替代分页对账。|
|`readCollectionWindow`|同上：200，具执行但无审阅权 403。真实 Window 10 的 Run、Batch 12 可读；质量事件另从 Run 展示。|
|`lookupSelfCommandReceipt`|`test_phase02_two_claimants_get_one_action_and_owned_receipt`：本人 200、他人/失权 404。隔离计划亦验本人/非本人；独立正式 lookup 现已读原事件 1163，本人 200、另一普通账号 404；未重新认领。|
|`readObjectAudit`|`test_job_receipts_cursor_and_origin`、`test_schedule_receipts_keep_the_original_template_and_predecessor` 等：200、跨用户/对象游标 400、越权 403、共享限流 429；实库 Job 5 首试 503；修后审计 200，4 条列表、已知两条原版本变更逐项核对，普通账号 403。|
|`listQualityIssues`|`test_ledger_quality_operations_use_different_witnesses` 等：有权按产品/窗口 200、普通人 403。正式列表请求成功不代表筛选与全部分页皆证。|
|`readQualityIssue`|`test_formal_review_retains_dispute_and_rejects_fixture_signatures` 等：合法详情和允许动作、403、受限旧批/无对象 404。真实事件 452 已读。|
|`adjudicateQualityIssue`|同上与 `test_phase02_two_claimants_get_one_action_and_owned_receipt`：认领、隔离、明确理由与版本、幂等及并发，400/403/404/409。实库只认领事件 452，未虚构更正或结案。|
|`prepareStationChange`|`test_v08_timebound_rename_relocation_reuse_and_independent_source` 等：F 更名/迁址/复码预览 200、错源或 F 证据用于正式对象 403、冲突 409。真实站址复用不是新变更。|
|`applyStationChange`|同上与 `test_v08_block_crossing_window_without_rebinding`：200，不改旧观测；跨窗需 review，越权/过期 403/409。无正式变更资料，不对持久库造变更。|
|`listManagementProducts`|`test_execute_uses_admission_without_registering_or_reserving` 等：五种 purpose 分别核验，GET 不建 Run，不同权限/参数/游标/锁有 400/403/503。正式 A04 execute 和 M10 目录可用，不代表所有路径无争锁。|
|`readOperationsHealth`|`test_first_valid_write_is_window_bounded_and_fails_closed` 等：基本状态与窗口首写权限区分。09.1 实库五组件、治理 Window 10、隔离 PG 故障。**正式窗口首写 PASS**：2026-12-05 18:45:45–18:45:46 北京时间，Web `017c5294…`；具名读取 `GET /api/v1/admin/operations/health/?window=10&object_code=1001A&indicator=AQI&include=first_valid_write`，200（响应头 1.068 秒）、`known`、未截断、`O=V=1`。独立只读 SQL 前后相同：Job 5 / Window 10 / Batch 12，单一受理项及 `first` 回执，唯一 `revision_no=1` 的有效初始修订，无资格变更。`latest_first_valid_write_at=2026-12-04T19:50:39.556767Z` 逐微秒对齐，不是观测时刻 `19:00:00Z` 或抓取时刻 `19:49:02.668957Z`。零业务写入、无在途采集；仓外 `/tmp/aq-s09-m10-first-write.4R8TGD/result.json`，SHA-256 `84543f2c283f8390ec17729692580fb436b17697ff7e0cc62e717849761605aa`。|
|`readOperationsTrend`|`test_v17_trends_match_independent_sql` 等：运行覆盖、空分母、窗口、范围与时区；写入日有专门 first/修订/排重用例。实库 A01/A04 七日图表与 SQL 对齐；30 日负载结果见[规模专项](../08_VISUAL_PERFORMANCE.md)，不从 200 或目录能力推断。|

前三张逐项表合计 68 个不同 operationId，含公开资源及旧 F。实库未定位的直接操作不自动等于产品缺陷；需按现行使用边界补验证，不对正式库存人为注入故障。

## 实库 M08 只读核对（一次运行）

前端 `scripts/verify-live-management-reads.mjs --live`；实测 Web `017c5294…`、SPA `5ab2721d…`。具名审阅账户登录后从 M08「历史导入」打开原 UCI H Attempt `03aa6a0a-e181-423f-b4d4-82343db088fa`。历史账本和只读 SQL 均为首批 1 条；详情和刷新均 200，`sent/succeeded` 与 Batch 2、暂存 `cleared`、投递 1 次和三个时刻相符。关闭后焦点回到原行。**此分支 PASS**。

随后 Job 5 详情和计划读取 200，点击「对象审计」实际 `GET /api/v1/admin/object-audit/` 返回 503；**该分支 FAIL**，未收响应错误码或持锁者，不推断根因。按约定停止，无重跑；原命令 lookup、普通账号拒绝及运行末尾 SQL 快照对比 **NOT RUN**。浏览器记录无业务写入、出域／被拦请求或页面异常。仓外 `~/.local/state/air-quality-s09/evidence/management-reads.6SjtNW/{result.json,exit}`，JSON SHA-256 `56c90bf120d9cd1d661dc84375bffe29e5e578d0cfa0220651bd6537d6913096`，整轮退出 1。

### M08 审计 503 后续：同会话 GET 排队与原回执复读

12 月 5 日北京时间 18:04 的失败收据保留。PG 在 `10:04:46.068 UTC` 记录 `observations_source` 的主键行锁等待超时；没有 blocker PID。代码中 Job 对象审计与窗口/运行摘要都先锁 Source；同页后台摘要已排队，审计却不在队列内。隔离 Chromium 挂住已发送的窗口摘要，点击审计，修前可稳定与摘要重叠并收到注入的 503 (`/tmp/aq-s09-m08-audit-red.eMIUAX`)。修复仅将 `object-audit/` 的 GET 纳入已有会话队列；不改后端锁、时限、权限或写命令。修后弹窗立即可开，释放摘要前 0 次审计 GET，释放后恰 1 次并有审计记录。一同执行的 M08/M10 18 项通过（`/tmp/aq-s09-m08-audit-green.BZkpy4`）。它不证明事件当时一定由本抽屉持锁，也不排除此后的跨会话竞争。

18:25–18:27，Web `017c5294…`、SPA `ceb7cadf…`。首次复访审计已在相关摘要之后返回 200，但脚本在相对 `listitem` 内再次套了含 dialog 的定位器，未找到已渲染的记录，整轮 FAIL (`management-reads.Sz8pUB`)。改为条目内相对匹配，保留原 SQL/HTTP/版本断言，并新增 DOM `time.datetime` 与原时间一致。最终 `management-reads.OIjhzu` 退出 0，JSON SHA-256 `ac16f7abea2493f46d76f8abad854cfe51146046389b43369d573c76c6b38a0f`：

- Job 5 审计返回 4 条、DOM 同为 4 条。已知原暂停 `1→2`、恢复 `2→3` 的动作、所属用户、时刻、结果、版本都与独立 SQL 对齐；不以此次读取重做控制变更。
- H 原历史导入列表、详情/刷新及还焦通过。原事件 1163 的原信封只做独立查询：本人 200，对账动作、状态、版本和记录时刻，另一账号 404；普通账号的历史导入、详情、对象审计均为 403。
- 前后指定业务记录的 SQL 快照一致；业务写入、出域／被拦请求、页面错误均为 0。lookup 用 POST 运输只读查询，不是第二次认领。以上不是 M08 所有控制动作的实库验收。
