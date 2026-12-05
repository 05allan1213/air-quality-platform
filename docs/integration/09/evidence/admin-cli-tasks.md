# 09.4 / 09.7：管理命令、后台任务和裁决冲突的隔离证据

2026-12-05（北京时间），定向复核对应[管理操作清单](admin-operations.md)。`PASS（注册）`只证明框架发现入口；`PASS（命令）`、`PASS（服务）`及`PASS（Worker）`分别指实际命令处理、共用服务调用、实际 Broker 到 Worker 消费，不能相互代替。以下不签收持久库、正式来源出站或管理员浏览器体验。

## 本轮运行收据

- **注册核查：PASS。** 在无外部网卡、无宿主 `/run`、无 PostgreSQL/Redis socket 的私有命名空间，加载 `config.settings`，实际调用 Django `get_commands()`，并通过 Celery `import_default_modules()` / `finalize()` 核实注册结果。项目应用共 **11 个管理命令、6 个 Celery 任务**（不含第三方或 Django/Celery 框架自带项）；路由为标准设置，不把 S06 重命名的队列写成正式队列。
- **定向 PostgreSQL 回归：84 PASS，0 FAIL，0 NOT RUN。** `tmp/s06-evidence/s06-bcdf3ecced4a/{pytest.json,V01/result.json}`。同批覆盖真实 PostgreSQL、独立连接锁等待、回环 Django HTTP 和 F/注入数据。第一次选择器误写 `test_expiry_jobs_purge_only_expired_private_metadata`，`s06-1999681ab94d` pytest 退出 4、收集未执行；改用存在的 `test_v18_cleanup_expired_metadata` 后才取得 84 项证据。
- **实际 Worker/Redis/Beat 采集演练：PASS。** `tmp/s06-evidence/s06-6740e16a6aae/{runtime.json,V01/result.json}`。Worker 实订阅该实例的 collection、fixture、history 三队列；证实采集任务消费，不能从订阅推定另两队列消费。两个通过的运行使用同一只读快照 SHA-256 `32f28929a76c305fb94ad0d248bb41db2a21925235c3ed2ed4b6c6fcb9d0a024`，各自隔离守卫和清理通过，剩余容器零；Worker 演练剩余子进程零。没有外部路由和宿主运行 socket，也未接触持久库、原卷或源站。

可复现（后端仓库根）：

```sh
env -i HOME="$HOME" PATH="$PATH" LANG=C .venv/bin/python -B scripts/verify_s06.py pytest \
  tests/test_s06_quality.py tests/test_v4_quality_lineage.py tests/test_r08_quality_governance.py \
  tests/test_s08_schedule.py tests/test_s08_object_audit.py tests/test_s08_receipts_session.py \
  tests/test_catalog_evidence.py tests/test_v4_public_catalog.py tests/test_s06_history_generation.py \
  tests/test_s05_private.py::test_v18_cleanup_expired_metadata
env -i HOME="$HOME" PATH="$PATH" LANG=C .venv/bin/python -B scripts/verify_s06.py collection
```

## 反向清单：项目管理命令

`collection` 和 `observations` 命令分别位于 `backend/<app>/management/commands/<name>.py`。以下按注册名称列出，裸 `python backend/manage.py` 不会自动执行任一业务命令。

| 编号 / 命令 | 反向入口与受影响记录 | 本轮行为证据 |
|---|---|---|
| CLI-01 `cnemc_register` | `collection.registration.install`；私有清单登记来源、产品、目录和禁用 Job，不投递。 | **PASS（隔离命令）**：`s06-8ad1295a9e51` 两次从私有文件登记同一 F Job，重复 JSON 键返回 `invalid_manifest`，保持零 Run。正式 CNEMC Job 见[采集专项](../02_REAL_DATA_COLLECTION.md)。 |
| CLI-02 `s03_register_job` | `collection.services.register_job`；隔离 F 的 Job 登记，不是正式 CNEMC 入口。 | **PASS（隔离命令）**：同一 Run 的独立测试以 `f-exact-v1` 注册禁用、无到期时刻的 Job，非法 cadence 被拒，没有增加 Job。 |
| CLI-03 `s03_reconcile_due` | `collection.services.reconcile_due`；Compose Worker 启动先执行此命令，定时同服务为 TASK-02。 | **PASS（隔离命令）**：在仅有禁用 Job 时执行扫描，零 Window、零 Run；实际到期扫描的自然投递见 TASK-02。 |
| CLI-04 `s08_register_schedule_template` | `collection.s08_schedule.register_template`；具名操作者从既有 Job 登记模板、周期及相位，供 M08 创建草稿。 | **PASS（命令）**：`test_host_enrollment_requires_active_executor_and_rejects_window_conflicts`、`test_host_enrollment_checks_executor_before_future_ledger`，成功及窗口冲突/执行者失权；没有因此投递。 |
| CLI-05 `init_public_catalog` | Compose 迁移服务在 `migrate` 后执行；初始化全国 A01 产品身份，仍无来源批次、作业或申请。 | **PASS（命令）**：`test_empty_catalog_boots_no_data_without_jobs_or_approvals` 执行两次，验证目录空态及不建 Job。 |
| CLI-06 `catalog_evidence` | `observations.directory_evidence.record/show`；独立资料及本人回执，为 M09/站址变更提供证据，关联城市/站点身份期和治理审计。 | **PASS（命令）**：`test_catalog_evidence.py` 的登记、回读、身份冲突与迁址/复码保留原观测。所用证据隔离，不是源站目录资料。 |
| CLI-07 `s02_register_uci` | `observations.uci_catalog.register_uci`；登记 H 的来源、城市、站点、身份期。 | **PASS（隔离命令）**：重复登记同一产品，两个站址、零批次；无权请求被拒。见[命令专项](cli-worker-closures.md)。 |
| CLI-08 `s02_stage_uci` | `observations.history.stage_uci`；stdin 校验后进入私有暂存。 | **PASS（正式首次、隔离拒绝）**：真实 Batch 2 源自已核内包；隔离替身被拒且清理，[范围](cli-worker-closures.md)。没有重新导入实际文件。 |
| CLI-09 `s02_redeliver` | `observations.history.redeliver`；复查操作者和待处理 Attempt，再发布原 UUID。 | **PASS（隔离命令、Broker）**：首信封丢失后只投原 UUID；Worker 对无效替身拒绝后重复命令不再投递。未对正式有效 ZIP 重投，[回执](cli-worker-closures.md)。 |
| CLI-10 `import_shenzhen_daily` | `observations.shenzhen_daily.import_file/import_preview`；独立地方 D、批次和回执。 | **PASS（隔离文件命令）**：`s06-8ad1295a9e51` 一条隔离输入，缺日期范围拒绝、首次 imported、原文件 replayed，同一批、同一回执及地方日 AQI。真实来源页面另见[深圳日报](../03_DATA_VERIFICATION.md)。 |
| CLI-11 `register_shenzhen_daily` | 退役命令，只引导至 CLI-10。 | **PASS（拒绝退出）**：相同隔离回归从 `run_from_argv` 确认退出 2，stderr 指向 `import_shenzhen_daily`。不计正常产品入口。 |

## 反向清单：Celery 任务

以 `backend/config/settings.py`、`backend/config/celery.py` 和三个 `tasks.py` 为准。标准配置的两个清理任务均为 60 秒 Beat 项；采集扫描项由 `collection.services.wake_scanner()` 建立数据库周期项，而非静态 Beat 列表。Worker 配置订阅 `s01.fixture,s02.history,s03.collection`。

| 编号 / 任务 | 标准队列、发布方及作用 | 本轮行为证据 |
|---|---|---|
| TASK-01 `collection.execute_run` | `s03.collection`；`collection.services.publish` 以 Run UUID 投递；抢占、预留、执行，关联 Window/Batch/Item/Receipt。 | **PASS（Worker）**：早于发布确认的消费为 1 次请求、7 个接受单元；旧投递/重投按原 UUID，重复信封零新增消息；预算不足 `pending/unsent`、零新预留、零请求。全部为隔离回环 F/I。 |
| TASK-02 `collection.reconcile_due` | `s03.collection`；独立 Beat 的数据库周期项进入同一 CLI-03 服务，不是读取观测的任务。 | **PASS（服务及自然分发）**：隔离演练核重复/到期；持久 Beat 与 Worker 的同刻任务见下列收据。 |
| TASK-03 `observations.import_history` | `s02.history`；按原 Attempt UUID 消费受控暂存。 | **PASS（Worker）**：正式首次 1,152 回执，另有隔离无效输入的重投、消费、拒绝及清理，[两组证据](cli-worker-closures.md)。 |
| TASK-04 `observations.expire_stages` | `s02.history`；Beat `v4.expired-import-stages` 每 60 秒，清理历史导入暂存及状态。 | **PASS（服务及自然分发）**：真实 PG 并发核到期暂存不能继续读或提交；持久 Beat 和 Worker 的同刻收据见下。 |
| TASK-05 `observations.expire_research` | `s02.history`；Beat `s05.expired-private-metadata` 每 60 秒，清理过期研究元数据，不等于观测清理。 | **PASS（直接任务调用及自然分发）**：`test_v18_cleanup_expired_metadata` 核保留未到期资源和观测；持久 Beat 和 Worker 的同刻收据见下。 |
| TASK-06 `samples.process_fixture` | 默认 `s01.fixture`；从 F 提交入口投递 `FixtureRun`，不用于正式采集。 | **PASS（隔离 Worker）**：具名提交后实际消费成功，回读一条合成观测；另验普通账号拒绝，[回执](cli-worker-closures.md)。 |

**任务分发收据（12 月 5 日 08:07:17 UTC）。** `aq-s09-business-beat-1` 逐项记录三条 `Sending due task`，分别在该秒的 `.171`、`.772`、`.795`。`aq-s09-business-worker-cnemc-1` 接收对应该时刻、同任务名的 `3addefef-c2e2-4924-9419-f54113b190f9`（扫描）、`40e74013-682e-4e2d-a38f-175cb0076263`（暂存）和 `a1d140b4-5130-412d-8177-2536962374d3`（研究资源）；三条分别于 `.187`、`.785`、`.808` 成功返回。未手动投递或在正式库造到期数据；分发和结果不表示本轮一定有具体待清理项。

## 裁决与冲突分支

| 编号 / 管理操作 | 当前快照的隔离结果 |
|---|---|
| Q-01 `readQualityIssue` / `adjudicateQualityIssue` | **PASS**：`test_formal_review_retains_dispute_and_rejects_fixture_signatures` 用隔离的正式形状深圳 D 夹具确认具名认领、隔离保留、正确版本结案；同请求返回原回执。无裁决权 403，旧版本或他人处置 409，撤回批次后读写 404。拒绝把 F 签名用于正式夹具；结案不清争议、不变当前修订，未写入 `QualityDecision` 或候选清除。 |
| Q-02 `adjudicateQualityIssue` / `lookupSelfCommandReceipt` | **PASS**：`test_phase02_two_claimants_get_one_action_and_owned_receipt` 见证 PostgreSQL 锁等待。两人争同版本时一条 200、一条 409、只写一次；重复提交同一 `action_id`，本人 lookup 200、他人 404；结案后旧回执的影响范围不再展示。 |
| Q-03 `adjudicateQualityIssue`（候选与裁决交错） | **PASS**：`test_v17_candidate_and_adjudication_commit_order` 两种顺序。新候选先提交则旧签名 409，无治理审计、无候选清除；裁决先提交则 200 且只清本次覆盖的候选，新证据仍使原键争议，不覆盖当前值。PG 已实际观测产品锁等待。 |
| Q-04 `adjudicateQualityIssue`（撤权与裁决交错） | **PASS**：`test_v17_role_and_adjudication_commit_order` 两种顺序。撤权先提交，等待方 403 且无清除/成功回执；裁决先提交则有一次合法清除及审计。测试以独立 HTTP 请求和 PG 事务核锁等待。 |
| Q-05 `adjudicateQualityIssue`（有据更正、跨对象和重开） | **PASS**：`test_v07_complete_evidence_clearance_and_closed_unordered_conflict`、`test_v07_candidates_from_closed_and_open_issues_are_all_covered`、`test_v07_substantive_evidence_reopens_review_without_clearing_isolation` 覆盖依据不足拒绝、F 候选清除、无序冲突结案不解除争议、新证据重开；`test_v08_v09_mapping_scope_and_exact_read_invalidation`、`test_quality_correction_rechecks_both_scopes_of_signed_original` 覆盖同键/新键/冲突映射、证据超期或范围收回、原回执与同 UUID 不同命令 409。均未对持久库存签发任何更正。 |
| Q-06 `readObjectAudit` / 受限证据 | **PASS**：`test_job_receipts_cursor_and_origin`、`test_quality_cross_key_correction_checks_both_objects`、`test_object_audit_shares_management_workbench_rate_limit` 验游标及权限、双端范围、共享 429；`test_historical_beijing_exact_batch_does_not_enter_quality_governance` 核模拟受限批次不会转入治理，不读取原卷。 |
| Q-07 `changeCollectionSchedule` / `redeliverCollectionRun` | **PASS**：`test_concurrent_predecessor_proposal_is_serialized` 同一前置方案并发为 201/409、仅一个后继草稿，废弃后可再提案；`test_future_window_blocks_activation` 覆盖跨未来业务窗的激活冲突。隔离 Broker 演练另证旧消息与重投竞争不生成重复 Run。 |

**未覆盖**：正式库裁决/更正/结案及并发写、正式站址变更、全管理分页不由这些命令和任务收据证明。既有正式认领不可重发；不能把隔离夹具的结案、签名或 F 证据当成真实来源的正式裁决依据。本文件不替代 09.9 终审。
