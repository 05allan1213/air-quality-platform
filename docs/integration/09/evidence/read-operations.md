# 09.4-READ：观测与研究操作

独立只读核对 `/root/data_baseline`，`s06-81803c735fb2/pytest.json`（751 PASS）。下列 13 个操作均有实际成功断言，且 `test_actual_cookie_errors_and_framework_boundaries` 分别用匿名 Session 核 403。引用的函数名可在 `tests/` 精确检索；真实来源与前端证据另见[逐产品对账](../03_DATA_VERIFICATION.md)和[观察与研究流程](../06_E2E_WORKFLOWS.md)。

|operationId|直接用例与断言|真实业务与边界|
|---|---|---|
|`discoverObjects`|`test_catalog_discovers_only_attributable_references` 核来源与歧义贡献；`test_unavailable_a01_does_not_hide_shenzhen_daily_reports` 核独立 D、错源与空、冲突参数 400|A/B 及深圳实库目录；`test_wide_catalog_scans_sparse_candidates_and_rechecks_anchor` 在 `s06-89b155da179f` 实测锚行撤回后 409；现代产品代表及旧目录的游标不得混用，见 09.5-M06-WIDE|
|`discoverResearchSeries`|`test_series_requires_recognized_source_and_returns_bounded_options`，`test_series_cursor_is_stable_under_unattributed_catalog_changes`：200、跨用户或改条件 400、改可见集 409、无权 403|H 工作台实读；不代表任意规模并发|
|`readNational`|`test_map_matches_snapshot_not_page_and_supports_frozen_request`、`test_v11_rank_paging_comparison_and_revisions`、`test_home_rechecks_session_after_snapshot_before_releasing_response`：同批投影、游标 400/409、中途失权 403|4 个真实源时次，第四窗 335 个有效点|
|`readNationalHourlyShares`|`test_hourly_per_slot_source_roster_and_quality`、`test_hourly_rechecks_session_after_snapshot`：逐槽、缺报、非法及越权、会话失效|24 槽包含 4 个可比时次；未知 E 保留未知|
|`readCity`|`test_city_and_trend_records_are_separate_with_receipt_lineage`、`test_city_standard_filters_only_aqi_and_does_not_duplicate_concentrations`：七槽、锚点、历史、标准筛选与真零|北京 C 两窗 14 个修订；不代表其他城市|
|`readCityTrend`|`test_participant_f_sample` 与前项血缘用例：24 槽、重叠、缺槽。`s06-c6631733abf0` 2 PASS：追加直接请求已解绑来源的 T 返回 403 `use_denied`，对可用 T 请求非整点返回 400 `invalid_request`|北京 T 首包 3/24；负例在隔离 PG 验证|
|`readStationDirectory`|`test_directory_requires_catalog_edition_and_keeps_identity_across_relocation`、`test_directory_implicit_at_is_frozen_across_pages`：身份期、续页时间、游标拒绝|A04、A07 北京目录；真实迁址未见证|
|`readStation`|`test_latest_is_per_indicator_and_history_is_exact`、`test_epoch_pages_sort_only_by_disclosed_starts`：最近有效、历史链接、错参数 400、旧页 409|有值/缺测站与真实产品身份；非实际站址迁移|
|`queryObservations`|`test_window_pages_and_cookies_match_independent_sql`、`test_cursor_rechecks_visible_set_and_request_limits`、`test_detail_cursor_isolated_by_session_account_and_domain`：独立 SQL、签名游标、400/403/409|两窗 C、S 及流程 A；不算 D 范围查询|
|`readExactObservation`|`test_exact_series_and_local_report_date`、`test_exact_version_tracks_only_visible_changes`、`test_original_batch_is_only_readable_by_named_exact_projection`：空日、错误组合、旧批精确边界|深圳 D 五日及空日、旧 L；旧北京只在隔离环境复核|
|`readStatistics`|`test_participant_f_sample`、`test_v06_pearson_threshold_and_variance`：200/422、Pearson 样本和方差、配对、预算|H 有实际 24 次源 CSV/SQL/API 统计对账；不等于 CNEMC 长趋势|
|`compareObservations`|`test_compare_f_sample`、`test_v03_supported_same_layer_shapes_and_incompatibility`：合法 200、错单位/标准/时窗及跨城 S/H 422|H：12 次对账、两站 46 个共同有效小时。[CNEMC A07 两站三时次](live-station-comparison.json)：真实 SQL/认证 API 六个值、三组差值一致，缺 CSRF 返回 403；工作台另验。|
|`readResearchDetails`|`test_pages_source_domain_hidden_rows_and_parent_version`、`test_csrf_shape_cost_and_authorization_precedence`：可见明细、跨人游标、403/409、CSRF 和成本|H：144 次认证下钻及真实分页；不把导出到期记作此操作 410|

|`readNationalRelief`|公开 GET/HEAD 200、POST 405 与文件摘要|M01 实际底图吻合|
|`readLegacyFixture`|匿名 403；`s07-b-0a7c59c4a811/V12/admin.json` 及 `scripts/s07_contract_admin.py::legacy_fixture`：普通账号 GET 200，准确读回同一 F 投递的一条合成观测|仅旧 F 端点，不作正式观测成功|
