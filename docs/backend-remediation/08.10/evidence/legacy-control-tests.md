# 退役的控制面测试

原断言可在后端起点 `6b76c80f` 查阅。下表区分随产品决策废止的行为和继续执行的保护。

| 原测试 | 处置及现行验证 |
|---|---|
| `test_s06_disposition.py::test_v11_regrant_before_sweep_keeps_only_continuous_inputs` | 授权重叠、撤回与清扫已退役。新迁移核查旧表、观测与修订原值，并拒绝写入历史表。 |
| `test_s06_disposition.py::test_v12_expiry_open_reader_and_idempotent_cleanup` | 逐用途期限已退役。对正在读取的暂存文件、独立文件、重试和幂等的断言移入 `test_expired_stage_waits_for_open_reader`。 |
| `test_s06_disposition.py::test_v11_optional_fields_binding_preview_and_physical_removal` | 按字段剥除原始数据及处置预览已退役。现行回执强制批次、贡献唯一性及管理会话，见 `test_v4_observation_evidence.py`。 |
| `test_s06_disposition.py::test_v17_c02_regrant_and_sweep_commit_orders` | 重批与清扫的两种提交顺序随数据库写入口一起退役。锁及事务回滚由采集、账号、研究导出和暂存恢复用例覆盖。 |
| `test_s06_disposition.py::test_v17_c02_registered_grant_cannot_backdate_continuity` | 已归档的授予表禁止写入，旧授权连续性水位和注册时序退役。历史元数据在原卷结构升级探针中逐列核对。 |
| `test_observation_disposition.py::test_mixed_batch_disposition_preserves_other_fields_and_independent_scope` | 已退役的跨批、跨字段级联删除会破坏实源历史。当前按贡献回执选数据，旧批、同窗非适用 Run 和独立站点均有隔离检查。 |
| `test_observation_disposition.py::test_reconciles_due_work_even_when_one_off_schedule_is_missing` | 删除许可处置 Worker 后由 `expire_stages` 恢复暂存清理。`test_stage_expiry_runs_without_reconciling_observations` 验到期文件独立清理；文件替换、持锁和 fsync 失败另有实库用例。 |
| `test_observation_disposition.py::test_hard_erasure_deadline_is_rejected_at_persistence_boundary` | 不再登记任意字段硬性擦除期限。具体 A01 有限取样和暂存截止分别有独立验证。 |
| `test_observation_disposition.py::test_distinct_natural_expiry_boundaries_each_advance_the_change_cursor` | 两次许可到期变更游标已退役。观测游标的修订、水位与分页继续由 S02/S04 执行。 |
| `test_s06_controlled_storage::test_orphan_failure_does_not_hide_registered_work` | 独立备份签认目录及 `.partial` 清扫已退出宿主。`test_one_unavailable_file_does_not_starve_later_expirations` 保留失败文件与可清理文件并存的恢复检查。 |
| `test_s06_controlled_storage::test_orphan_catalog_lock_timeout_leaves_registered_cleanup_committed` | 原备份目录锁已退役。文件恢复只使用暂存卷代号和产品事务锁；异卷重试、fsync 失败及后续文件独立提交有实库覆盖。 |

## 旧分段备份与签章恢复

以下是 `6b76c80f` 两个文件的全部 21 个测试函数，按参数化展开为 33 个 pytest 节点。与[历史 V15 收据](../../../verification/S07_V15.json)的 `a_r_reconciliation.a_skip_resolution` 核对，旧备份文件 14 个函数、24 个节点，准备流程文件 7 个函数、9 个节点。该收据只证明旧基线的节点处置。V4 下线分段备份、保管方签章、发布及一次性恢复读，不再以这些节点作为活动验证门槛。

仍适用的保护见[本机 F 备份恢复探针](../../../../tests/r0810_local_backup_probe.py)及[独立复核](retirement-l2-followup.md)：同一 PostgreSQL 快照核定来源及批次范围，私有归档和摘要校验，拒绝非空恢复目标和损坏文件，确实还原观测血缘、用户及治理记录，不复制会话，并重新登录核收藏所有权。以下只将这些断言作为现行保护，不声称重演旧签章、HTTP 发布、提交顺序或故障模型。涉及归档表的保护看独立迁移验证，不由备份恢复探针推断真实库升级。

| `tests/test_s06_backup.py` 原函数 | 节点数 | 退役理由及保留的保护 |
|---|---:|---|
| `test_v13_legal_sibling_survives_revocation_and_regrant` | 1 | 不再按授权撤回、重授来移除旧备份副本或保活同源兄弟分段。单档按实际批次核定范围，不合规库在写档前整档拒绝；没有兄弟分段操作。 |
| `test_v13_unsigned_or_changed_material_never_opens_segment` | 1 | 保管方签章 HTTP 发布入口下线。现行本机恢复验版本、文件格式、清单及 SHA-256，不等同第三方签名。 |
| `test_v13_current_proof_requires_committed_registration_witness` | 1 | 发布以已提交登记及外部见证为条件的协议退出。当前归档内的批次清单与导出由同一快照产生。 |
| `test_v13_missing_volume_is_pending_and_publish_loss_is_closed` | 1 | 备份介质代号、待处置分段与发布失败状态退出。本机归档失败不得留下半包；暂存介质换卷与待重试独立由 `test_swapped_private_root_never_proves_absence` 验证。 |
| `test_v14_one_new_session_reads_and_target_rolls_back` | 1 | 一次性网页登录领取和逻辑恢复的临时目标回滚退出。现行隔离目标实还原并在恢复后新登录；旧会话不可复用，异用户收藏不可读。 |
| `test_v14_failure_after_preflight_clears_every_target_row` | 8 | 八个外部主体复用、链路、摘要、权威 PG、主体绑定与角色变化反例随协议退出。现行覆盖摘要损坏、非私有文件、非空目标拒绝；外部主体、外部 PG 与一次性任务不再存在。 |
| `test_v17_restore_commit_failure_releases_no_body` | 2 | 常规或延后恢复提交失败均不得释放 HTTP 正文的用例退出。现行无恢复正文；归档失败清除半包，不是原提交时钟测试。 |
| `test_v17_successful_commit_observed_after_cutoff_is_withheld` | 2 | 发布和恢复两个签章截止反例退出。现行备份不靠外部签章时钟授权，校验源批及归档摘要。 |
| `test_v13_catalog_dependency_never_partially_archives` | 1 | 不再查逐用途目录依赖许可或产出局部分段。混有未核来源或受限批时在导出调用前整档拒绝。 |
| `test_v14_rejects_no_right_or_current_external_request` | 1 | 无备份用途或无当前外部请求不能领取分段的规则退出。当前不开放网络备份请求，文件受本机私有边界约束；恢复后只用本地账号重新登录。 |
| `test_v17_c01_cutoff_crossed_while_publisher_waits` | 1 | 产品锁等待中跨越外部签章截止的旧发布流程退出，无等价备份时钟断言。 |
| `test_v17_c01_publication_waits_for_withdrawal_commit` | 1 | 发布在前置撤回事务之后的分段竞争退出。现行快照演练只验证并发晚写批次不混进归档。 |
| `test_v17_c01_withdrawal_waits_for_publisher_commit` | 1 | 撤回等待发布提交后再删分段的相反顺序退出。现行没有发布状态或授权清扫。 |
| `test_v17_c01_restore_and_withdrawal_both_commit_orders` | 2 | 两个提交顺序的签章恢复、同源兄弟副本与一次令牌退出。本机恢复仅验隔离目标和私有资源边界。 |

| `tests/test_s06_backup_preparation.py` 原函数 | 节点数 | 退役理由及保留的保护 |
|---|---:|---|
| `test_v13_failed_manifest_commit_retains_durable_cleanup_intent` | 1 | PG 分段清单提交失败后保留处置任务的工作流退出。现行备份失败清掉半包，暂存重试是独立工作流。 |
| `test_v17_directory_rights_withdrawal_between_preparation_commits_writes_nothing` | 1 | 逐用途目录许可在两次准备提交间撤回的门槛退出。现行在同一快照先核全部批次再导出，拒绝后目录为空。 |
| `test_v17_release_receipt_commit_cannot_outlive_external_seal` | 2 | 发布和恢复收据提交不能越过外部封印的协议退出，无等价封印断言。 |
| `test_v13_unwitnessed_final_ack_is_unreadable_and_reconciled` | 1 | 无外部见证确认的分段不得读、要经清扫的协议退出。当前只接受符合格式和摘要的私有归档。 |
| `test_v17_withdraw_regrant_after_durable_ack_closes_physical_gate` | 2 | 发布和恢复两个持久确认后撤回再授权的闸门退出。现行无分段确认、重新授权或对外释放。 |
| `test_v17_publication_marker_finishing_after_seal_withholds_the_copy` | 1 | 发布文件 xattr 与外部封印截止的配合退出。现行验证私有归档和摘要，不依赖 xattr。 |
| `test_v13_retry_after_unwitnessed_copy_unlinked_and_cleanup_commit_rejected` | 1 | 无见证副本解绑后旧备份清扫提交失败的处置账本退出。暂存的 unlink、fsync、PG 提交回滚和二次清理由 [现行验证记录](../VERIFICATION.md)的实际 Worker 复验，非旧备份分段复跑。 |

## 采集、配额和历史清扫

| 原模块及函数 | 退役理由及现行验证 |
|---|---|
| `collection/test_cnemc_disposition.py::test_partial_review_of_window_with_unknown_expected` | 不再按 `review` 授权裁剪站点。`test_unknown_roster_projects_only_the_requested_station` 保留未知分母和所选站点隔离。 |
| `collection/test_cnemc_disposition.py::test_batch_issues_need_package_ledger_rights` | 不再凭分包账本许可决定问题可见性。`test_run_issue_requires_linkage_to_the_actual_batch` 验实际 Run/Batch 关联。 |
| `collection/test_cnemc_disposition.py::test_partial_retention_and_shared_catalog_then_total_disposal` | 逐站、共享目录和账本的多阶段擦除退役。`test_source_pause_preserves_roster_and_station_lineage` 改验停源不擦数据；历史已处置 Window 的不可读边界单列。 |
| `collection/test_cnemc_disposition.py::test_worker_startup_sweeps_expired_catalogue_and_roster` | Worker 不再因许可到期清扫名册。`scripts/verify_s07_host.py startup` 的[隔离收据](../../../../tmp/s07-evidence/s07-b-6c021af9b7ef/V02/startup.json)验旧任务不注册、旧队列消息清除、普通任务仍落库。 |
| `collection/test_cnemc_disposition.py::test_disposition_preserves_authorized_reused_station_code` | 旧许可清扫不再决定复用站码的物理保留。`test_observations_preserve_station_identity_across_relocation` 和 `test_spurious_prior_or_changed_identity_cannot_extend_or_replace_current_epoch` 验站址历元、读数归属及不同证据不得接管当前身份。 |
| `collection/test_cnemc_jobs.py::test_nonrenewing_total_across_503_retry_new_uuid_and_rollover` | 不续期验证额度退出。`test_source_budget_applies_to_503_retry_and_new_uuid` 保留跨请求 UUID 和 503 的来源预算；不再断言永久占用旧额度。 |
| `collection/test_cnemc_jobs.py::test_a07_a10_same_window_finite_gaps_and_zero_on_mixed_hour` | 不对未经核实的 A10 执行实际补采。`test_a07_partial_window_cannot_open_an_unverified_a10` 保留 A07 的有限缺口，拒绝 A10；不是旧混合响应对账。 |
| `collection/test_cnemc_jobs.py::test_split_manifests_sharing_validation_ceiling_cannot_reallocate_spent_shares` | 逐授权的分配份额及重分配退出。`test_v16_source_budget_is_shared_across_products_and_keeps_failed_reservation` 验来源预算跨产品共享及失败请求仍入账。 |
| `collection/test_cnemc_jobs.py::test_withdraw_validation_ledger_seals_allocation_and_erases_request_links` | 验证账本撤回、封存份额、清除请求时间及授予关系退出。`test_v17_pausing_collection_preserves_existing_fixture_evidence` 保留停源后的既有批次证据；历史归档写保护由迁移验证。 |
| `collection/test_cnemc_recovery_catalog.py::test_disposition_retains_authorized_observations_across_relocation` | 不以旧留存条款决定迁址前后擦除。`test_observations_preserve_station_identity_across_relocation` 验迁址记录的站点身份和观测分别保留。 |
| `collection/test_cnemc_recovery_catalog.py::test_a10_scan_counts_registered_windows_across_local_midnight` | 旧 A10 按源日和扫描额度继续翻窗的执行用例退役。`test_existing_a10_run_does_not_create_retry_or_fetch` 对已有 A10 历史账本验只读、不新建重试、不打开 HTTP。 |
| `collection/test_collection_postgres.py::test_v15_withdraw_acquisition_authorization_at_every_access_boundary` | 旧授权可在排队、认领、已请求三阶段撤回的轨迹退出。`test_v15_pause_collection_at_every_access_boundary` 用实际停用复验这三个边界。 |
| `collection/test_collection_postgres.py::test_v15_revoke_serializes_against_waiting_access_reservation` | 许可行锁改为控制面停用。`test_v15_pause_serializes_against_waiting_access_reservation` 验来源停用与等待预留的竞争。 |
| `collection/test_collection_postgres.py::test_v16_has_to_authorize_actual_batch_scope` | L/S/T 不再按逐用途许可裁剪实际批次。`test_v16_has_to_register_actual_fixture_profile_without_uses` 分型验证必须有匹配来源的登记资料。 |
| `collection/test_collection_postgres.py::test_f01_rights_transition_during_quota_refusal_preserves_wait` | 不用许可时序决定限流重试。`test_f01_blocked_reservation_keeps_source_budget_timer`、`test_f01_quota_wake_rechecks_admission` 分别验限流定时和唤醒时的执行准入。 |
| `collection/test_collection_postgres.py::test_v17_display_withdrawal_and_retention_disposition_have_different_effects` | 展示撤权与留存撤权清扫的双路径退出。改以 `test_v17_pausing_collection_preserves_existing_fixture_evidence` 验暂停不损已采读数，`test_v11_batch_redaction_rechecks_exact_research_and_export` 验遮蔽后不可读但不物理删批。 |
| `collection/test_collection_postgres.py::test_l2_02_grant_expiring_during_budget_check_cannot_open_http` | 许可到期替换为实际执行人失去资格。`test_l2_02_inactive_executor_during_budget_check_cannot_open_http` 保留预算与 HTTP 之间竞态。 |
| `collection/test_collection_postgres.py::test_l2_03_disposition_erases_roster_and_manifest_even_without_batch` | 不再因许可撤回抹掉无批次排队/清单。`test_l2_03_historical_disposed_window_cannot_resume_even_without_batch` 验历史已处置窗口不可重新执行。 |
| `collection/test_collection_postgres.py::test_f02_unscoped_issue_is_classified_without_retaining_ungranted_detail` | 去掉以许可判断未解析目标的原报文可留性。`test_f02_unresolved_identity_does_not_create_an_observation` 保留质量分类，不为未解析身份造观测；`test_run_issue_requires_linkage_to_the_actual_batch` 核回执边界。 |
| `collection/test_collection_postgres.py::test_l2_followup_02_newly_effective_quota_rechecks_prior_reservation` | 新验证许可触发的预算变更退出。`test_l2_followup_02_tightened_source_budget_counts_prior_reservation` 直接收紧来源预算，既有预留继续计数。 |
| `collection/test_collection_postgres.py::test_l2_followup_02_optional_metadata_expiry_during_final_tally` | 不再按旧许可到期剥掉可用规范化元数据。`test_l2_followup_02_normalized_receipt_metadata_does_not_require_use_grants` 核来源描述可留、原始值未存。 |
| `collection/test_collection_postgres.py::test_l2_followup_03_partial_station_withdrawal_preserves_other_station` | 不再逐站撤权擦除。`test_l2_followup_03_disposed_window_never_exposes_partial_station_evidence` 验历史处置信号对所有过滤一致，仍保全独立站回执。 |
| `collection/test_collection_postgres.py::test_disposed_empty_station_does_not_reveal_other_survivors` | 不再按许可擦除形成可见剩余站。`test_l2_followup_03_disposed_window_never_exposes_partial_station_evidence` 验真实站与不存在站过滤都只得同一处置状态。 |
| `collection/test_collection_postgres.py::test_l2_followup_06_t_needs_processing_and_retention_only_for_aqi` | T 不再凭处理/留存条款裁剪 AQI。`test_l2_followup_06_t_writes_only_aqi_without_use_grants` 验按产品合同仅写 AQI。 |

## 观测读取、质量和用户资源

下表补齐[自编 F、写入及治理](fixture-write-test-changes.md)、[研究](research-test-changes.md)和[目录与来源状态](catalog-tests.md)中按主题汇总的旧函数。改名且有现行覆盖的断言直接列现行函数；完全退出的旧条款不计为本轮复跑。

| 原模块及函数 | 退役理由及现行验证 |
|---|---|
| `test_history_policy.py::test_uci_preflight_accepts_complete_independent_days_but_requires_fingerprint_right` | 不再登记指纹用途。`test_uci_preflight_requires_a_verified_archive_reference_not_grants` 验证有实际可核归档版本，不能用产品记录替代。 |
| `test_history_policy.py::test_unbound_issues_in_a_mixed_batch_are_reconciled_independently` | 不按留存条款清扫未绑目标的问题。`test_unbound_issue_keeps_mixed_batch_scope_and_attribution` 保留混合批范围、署名及失去来源后的隐藏。 |
| `test_history_policy.py::test_current_read_cannot_detect_unauthorized_sibling_code` | 同时有效且已登记的独立代码不依赖用途条款。`test_current_read_resolves_an_active_registered_sibling_code` 验目录版本与实际贡献。 |
| `test_history_policy.py::test_correction_requires_target_review_and_preserves_target_dispute` | 逐目标 `review` 授权退出。`test_correction_cannot_clear_an_independent_target_dispute` 保留独立目标争议及双边修订。 |
| `test_observation_access.py::test_s02_does_not_borrow_s01_or_other_operation_permissions` | S02 不再借用 S01 授权记录或用途许可。`test_exact_read_respects_synthetic_space_disputes_and_role` 验自编空间、争议资格和实际角色。 |
| `test_observation_access.py::test_a_grant_must_cover_the_requested_scope` | 地理、代码、指标、时间分别匹配授权的参数矩阵退役。`test_exact_selector_rejects_invalid_anchor_or_unrepresentable_scope` 和 `test_batched_scope_matches_product_code_epoch_and_contributing_batch` 核现行可表示范围、实际产品、代码、站址及来源。 |
| `test_observation_access.py::test_confirmed_grants_do_not_combine_incomplete_field_sets` | 不再组合不完整的用途授权。`test_unique_key_contribution_does_not_ignore_another_product_contender` 验竞争贡献不能合并成唯一来源。 |
| `test_observation_access.py::test_explicit_prohibition_takes_precedence_only_in_matching_scope` | 旧按条款 `deny` 优先不再存在。`test_same_city_and_hour_are_not_evidence_of_the_historical_batch` 负例核旧北京精确读取不扩到同城同刻的其他贡献。 |
| `test_observation_access.py::test_actor_permissions_and_operation_validity_are_rechecked` | 去掉许可用途时钟。`test_exact_read_rechecks_active_actor_and_analysis_permission` 保留账号活性和研究权限复查。 |
| `test_observation_access.py::test_display_withdrawal_invalidates_the_next_read_and_preserves_authorized_analysis` | 同一来源使用不再按展示/分析条款拆开。`test_loss_of_contributing_batch_excludes_exact_read_and_preserves_revision` 验读与分析同失贡献，修订仍在。 |
| `test_persistence.py::test_missing_scope_is_denied` | S01 旧来源、受众、地理、时效及开关行退役。`test_fixture_read_rejects_other_products`、`test_fixture_read_does_not_substitute_other_synthetic_rows` 核固定夹具范围和异源不能替代。 |
| `test_persistence.py::test_operator_revoked_while_consumer_waits_for_grants` | Worker 不再等待授权行锁。`test_operator_rechecked_after_worker_gets_run_lock` 在 Run 锁等待中移除权限或禁用账号，验不写入。 |
| `test_s04_favorites.py::test_station_revisit_and_actual_source_disposition` | 收藏回访不触发来源擦除。`test_station_revisit_and_missing_dataset_provenance` 验私有占位及没有资料时不暴露原目标。 |
| `test_s04_favorites.py::test_favorite_migration_preserves_existing_session_observations_and_window` | 不给过去观测补造许可或来源。`test_favorite_migration_preserves_session_and_unattributed_legacy_data` 保留既有会话、观测和窗口。 |
| `test_s04_favorites.py::test_city_favorite_uses_authorized_non_anchor_readings_as_identity` | 许可身份改为已核来源身份。`test_city_favorite_uses_verified_non_anchor_readings_as_identity` 保留非锚指标也可标识同一城市。 |
| `test_s04_selection.py::test_batched_scope_matches_code_product_day_and_independent_fields` | 不按独立字段许可证选择观测。`test_batched_scope_matches_product_code_epoch_and_contributing_batch` 核产品、代码、历元与实际贡献批。 |
| `test_s04_selection.py::test_product_lock_and_end_clock_cover_empty_pages` | 授权到期钟不再控制空页。`test_product_lock_and_end_check_cover_empty_pages` 保留产品锁及结束时复核。 |
| `test_s04_selection.py::test_explicit_outside_epoch_needs_independent_disclosable_catalog` | 不为历元之外的查询借目录许可。`test_outside_epoch_requires_a_confirmed_site` 验站点身份与时间边界。 |
| `test_s04_selection.py::test_exact_recomputes_rights_attribution_when_one_of_two_bases_expires` | 署名不再从重叠许可选取。`test_exact_rechecks_contributing_batch_after_projection` 验返回前复查实际贡献批。 |
| `test_s04_station.py::test_directory_requires_catalog_and_keeps_identity_across_relocation` | 以目录版本代替 `catalog` 用途。`test_directory_requires_catalog_edition_and_keeps_identity_across_relocation` 保留迁址身份和时态。 |
| `test_s05_private.py::test_v11_csv_roundtrip_and_distinct_grants` | 区分 CSV 用途许可的组合退出。`test_v11_csv_roundtrip_and_batch_credit` 验实际 CSV、批次署名与领取。 |
| `test_s05_private.py::test_csv_scope_column_cannot_be_deselected_or_covered_by_wildcard` | 旧通配授权退出。`test_csv_scope_column_cannot_be_deselected` 保留拒绝删列。 |
| `test_s05_private.py::test_retained_legacy_csv_without_new_rights_expires_by_format` | 不以新授权续存旧格式。`test_retained_legacy_csv_expires_by_format` 保留旧格式过期；迁移与只读归档另看 `test_v4_legacy_csv_metadata_survives_migration_without_reading_data`。 |
| `test_s05_races.py::test_v14_transient_deny_never_resurrects_ticket` | 临时用途 deny 及随后的许可恢复退出。`test_v14_serializes_real_writes` 以来源、事实变更或真实会话变化验旧票据；不重演许可恢复。 |
| `test_s05_races.py::test_v18_dispose_scoped_manifest_and_saved_baseline` | 不再因用途撤回立刻清除导出清单与保存基线。`test_v18_cleanup_expired_metadata` 验 TTL 清除元数据、保存意图及其他未过期票据仍在。 |
| `test_s05_revisions.py::test_mapping_correction_recomputes_same_means_on_changed_hourly_membership` | 旧授权夹具退出。`test_mapping_correction_inherits_source_boundary_and_invalidates_ticket` 核映射继承实际来源边界及旧票据失效。 |
| `test_s05_selection.py::test_pages_rights_hidden_rows_and_parent_version` | 许可隐藏行改为来源与批次隔离。`test_pages_source_domain_hidden_rows_and_parent_version` 保留分页和父版本约束。 |
| `test_s05_selection.py::test_authorized_aqi_source_description_requires_both_uses` | 不从两个用途条款推导 AQI 源描述。`test_aqi_description_follows_unique_contributing_batch` 核描述只能来自唯一贡献。 |
| `test_s05_statistics.py::test_v08_calendar_iqr_heatmap_and_restricted_series` | 逐用途限制序列改为批次遮蔽。`test_v08_calendar_iqr_heatmap_and_redacted_batch` 保留自然日、IQR 与热图验证。 |
| `test_s05_statistics.py::test_v05_scope_truncation_and_unconfirmed_window` | 不按授权期限截断声明的研究窗口。`test_v05_empty_hours_and_unconfirmed_window` 验预期小时、无观测和窗口尚未确认。 |
| `test_s05_statistics.py::test_pearson_unknown_calendar_or_restricted_display` | 展示条款裁剪 Pearson 详情退出。`test_pearson_unknown_calendar_or_zero_pairs` 保留未知分母与零配对，实际同刻配对另见 `test_v06_pairs_join_by_instant_not_by_row_position`。 |

## 暂存、目录和管理接口

| 原模块及函数 | 退役理由及现行验证 |
|---|---|
| `test_s06_controlled_storage.py::test_legacy_unbound_file_and_missing_root_stay_pending` | 不再通过旧用途处置登记任务。`test_legacy_unbound_file_stays_pending` 保留无介质代号时不误删，`test_swapped_private_root_never_proves_absence` 保留介质缺失及替换不能证明文件不存在。 |
| `test_s06_history_generation.py::test_old_stage_registration_cannot_read_stream_after_disposition_and_regrant` | 删除处置再授权竞态。`test_stage_registration_cannot_read_stream_after_expiry_cleanup` 保留到期清理后不能读取旧流。 |
| `test_s06_history_generation.py::test_old_stages_cannot_be_submitted_retried_or_deduplicated_after_loss` | 不按逐字段用途失效改变暂存代际。`test_expired_stages_cannot_be_submitted_or_retried_and_fresh_archive_deduplicates` 保留到期后任务不可提交、重试及新上传按归档去重。 |
| `test_s06_history_generation.py::test_overlapping_retention_preserves_stage_and_its_input` | 重叠留存用途不再决定文件寿命。`test_stage_reaper_leaves_an_unexpired_stage_and_its_input` 保留未过期文件。 |
| `test_s06_history_generation.py::test_parsed_rows_cannot_commit_after_disposition_and_regrant` | 不再用授权代际阻止旧解析结果。`test_parsed_rows_cannot_commit_after_expiry_cleanup` 保留清理后不得写入，独立检验解析到提交的竞争。 |
| `test_s06_pending_http.py::test_v11_pending_regrant_cannot_revive_old_inputs_through_http` | 撤回再授与旧逐字段原值组合退出。`test_v11_batch_redaction_rechecks_exact_research_and_export` 保留普通会话精确读、研究及导出失效；独立批次及原行不被清除。 |
| `test_s07_catalog.py::test_catalog_discovers_only_authorized_historical_references` | 以可追溯唯一贡献代替展示授权。`test_catalog_discovers_only_attributable_references` 保留历史目录分页及范围隔离。 |
| `test_s07_catalog.py::test_city_station_discovery_uses_catalog_rights_without_observations` | 无观测目录按实际来源身份而非用途授权。`test_city_station_discovery_requires_a_source_identity_without_observations` 保留零观测、时态、异源和会话边界。 |
| `test_s07_catalog.py::test_coordinates_require_confirmed_crs_and_independent_field_permission` | 逐字段坐标授予退出。`test_coordinates_require_confirmed_crs_and_attributable_source` 保留 CRS、定位证据和确认程度，缺一不得上图。 |
| `test_s07_contract_user_http.py::test_research_projection_contract_with_and_without_detail_rights` | 独立明细用途许可退出。`test_research_projection_contract_rechecks_contributing_batch` 核合法明细合同、失去批次后覆盖数下降及旧明细 `409`。 |
| `test_s07_operations.py::test_trends_only_return_authorized_days_including_authorized_empty_day` | 趋势天数不用授权区间决定。`test_trends_use_product_dates_and_preserve_empty_buckets` 验产品有效日和空桶。 |
| `test_s08_alias.py::test_alias_retention_reconciler_deletes_rights_expired_metadata` | 去掉许可过期导致的别名自动清扫，无等价清扫断言。当前别名写入仍要求具名权限，见 `test_alias_permission_is_rechecked_after_receipt_write`。 |
| `test_s08_alias.py::test_disposition_clears_alias_but_keeps_job_city_anchor_and_version_watermark` | 许可处置不再能删除别名。`test_missing_alias_preserves_job_city_and_command_version` 令别名行缺失，验证城市锚和写入水位仍在。 |
| `test_s08_management_catalog.py::test_empty_day_with_partial_denial_uses_current_directory_and_finish_time` | 空日不由部分用途拒绝决定。`test_empty_day_uses_directory_period_and_rechecks_at_session_finish` 检查目录时间及请求返回前复验。 |
| `test_s08_management_catalog.py::test_expiring_lookahead_cannot_create_a_continuation` | 许可到期造成的翻页失效退役。`test_unprovable_lookahead_cannot_create_a_continuation` 在响应前使后续窗口不可披露，拒绝游标。 |
| `test_s08_object_audit.py::test_run_requires_its_full_window_rights` | 不要求整窗旧审阅授权。`test_run_requires_a_non_disposed_window` 继续核历史已处置与未知 Run 不可读且响应一致。 |
| `test_s08_object_audit.py::test_schedule_audit_excludes_activation_after_partial_takeover_review_loss` | 许可部分撤回不再控制接管审计。`test_schedule_audit_excludes_activation_when_takeover_cannot_be_proved` 注入无法证明接管范围，首尾页都不披露。 |
| `test_s08_object_audit.py::test_station_loses_linked_history_and_grant_audit_is_minimal` | 旧 grant 对象审计退役。`test_station_loses_linked_history_and_retired_grant_kind_is_rejected` 保留站点历史隔离并拒绝已撤种类。 |
| `test_s08_operations.py::test_first_valid_write_ignores_writes_to_unreviewable_fields` | 不按逐字段审阅许可找首次写入。`test_first_valid_write_ignores_writes_outside_selected_indicator` 仍以选中指标确定首写。 |
| `test_s08_receipts_session.py::test_grant_withdrawal_checks_recorded_grant_and_current_manager` | 撤回命令及收据查询退出。`test_retired_control_paths_cannot_mutate_or_disclose_old_records` 验原六条 GET/POST 均 `404`、撤授权收据查询无效且无治理记录写入。 |
| `test_s08_receipts_session.py::test_schedule_lookup_mirrors_command_replay_after_execution_use_withdrawn` | 执行用途撤回改成实际执行者权限移除。`test_schedule_lookup_mirrors_command_replay_after_executor_permission_withdrawn` 保留查询与重放一致性。 |
| `test_s08_schedule.py::test_host_enrollment_checks_open_data_scope_before_future_ledger` | 不再预查 `review`/`retain_normalized` 用途。`test_host_enrollment_checks_executor_before_future_ledger` 保留先核执行人、后核未来账本。 |
| `test_s08_schedule.py::test_host_enrollment_respects_current_grant_validity_and_window_conflicts` | 以执行者账号有效性代替授权时钟。`test_host_enrollment_requires_active_executor_and_rejects_window_conflicts` 保留有效、冲突及失活三种结果。 |
| `test_s08_schedule.py::test_schedule_rechecks_execution_rights_at_transaction_exit` | 独立收集/处理用途退役。`test_schedule_rechecks_executor_permission_at_transaction_exit` 对草稿、提议、启用和废弃仍复核实际执行权限。 |
| `test_s08_series.py::test_series_cursor_is_stable_under_unpermitted_catalog_changes` | 未授权目录改为无可核来源目录。`test_series_cursor_is_stable_under_unattributed_catalog_changes` 保留不可见变化不扰动游标。 |
| `test_s08_series.py::test_series_requires_derived_analysis_rights_and_returns_bounded_options` | 逐用途衍生分析许可退出。`test_series_requires_recognized_source_and_returns_bounded_options` 验实际来源身份及选项上限。 |
