# 08.10 目录与来源状态测试迁移

| 用例 | 迁移依据与断言 |
|---|---|
| `test_catalog_discovers_only_attributable_references` | 以 `s03.fixture` 的有效贡献替代旧展示许可。分页只返回唯一来源可追溯的站点，详情和历史链接可读。已遮蔽批次、重复原始贡献和正式范围分别验证隐藏。 |
| `test_coordinates_require_confirmed_crs_and_attributable_source` | 自编站点具备 CRS、位置证据与确认等级时可显示点位。逐项破坏这三项证据并验证点位消失。A04 自编连接器站点的坐标缺乏当前来源证据时也保持未知。 |
| `test_source_status_follows_only_the_visible_window_cell` | 用已落库的 F 采集贡献支撑结果行，用同窗失败和待重试 Run 投影来源状态。检查观测时次与状态新鲜度独立、过期失败保留事件、非选中单元无事件和配额等待到期。 |
| `test_source_status_uses_the_receipt_key_before_ordering_events` | 同刻 O₃ 小时与滚动八小时各保留原始回执，后者加入较新的读取重送。独立验证 `responded`、`no_new` 以及选中单元不匹配时两条序列均为 `unknown`。 |
| `test_source_status_without_receipt_requires_frozen_series[report-period]` | O₃ 小时与滚动八小时均有在途 Run 的原始贡献。另一 Run 在无批次、无项目时失败，状态只投影到与请求窗匹配的小时序列。清空窗口名册后两条序列均为 `unknown`。 |
| `test_source_status_without_receipt_requires_frozen_series[frozen-standard]` | A04 固定来源下的 AQI 两个标准各有原始贡献。预先冻结的窗口配置与 Job 配置不同，失败状态仍按窗口标准投影。非法标准证据、观测日在半开区间之外和空名册均返回 `unknown`。 |
| `test_city_station_discovery_requires_a_source_identity_without_observations` | 认证会话验证同源站点目录在零观测时可发现。无站码和有效期外返回空目录，异源城市与不存在城市同样不可发现，正式范围排除自编产品，退出后拒绝旧链接。 |

`tests/v4_collection_f.py` 提供 `collection_product(shape="S", connector=False)`、`collection_window(actor, product, city, at, expected=None, standard=None)`、`collection_run(job, window, **fields)` 和 `collect(job, window, contributions, fetched_at, finished=True)`。`contributions` 为 `(站址或城市, Candidate)` 对，`collect` 使用项目的修订写入函数并记录 Run、Batch、Item 与 Receipt。全国 L 使用 `collection_product("L", connector=True)` 和 `city=None`，并由调用方提供城市身份及已归一化的读数。

`.venv/bin/python -B scripts/verify_s06.py pytest tests/test_s07_catalog.py` 在无出站的隔离 PostgreSQL 和实际回环登录会话中 **PASS 7/7**。七项均断言没有旧授权记录。首轮失败源于夹具在已有 Run 后更改 Job 标准，触发数据库冻结约束。最终用例在窗口创建后、首个 Run 前形成配置差异。[首轮收据](../../../../tmp/s06-evidence/s06-11a4335555e6/pytest.json) · [最终收据](../../../../tmp/s06-evidence/s06-e55fe737679e/pytest.json)

## 全国页 S04

| 旧用例 | 断言处置 |
|---|---|
| `test_v07_overview_requires_explicit_full_grants_in_both_operations` | 用同刻有效贡献与已遮蔽批次替换 `display`、`process_local` 和 veto。仅有效贡献计入排名与汇总。显式 F 产品在正式范围返回 `use_denied`，旧授权表为零行。 |
| `test_hourly_fixture_shares_follow_source_days_and_one_standard` | 用跨上海日期的批次、同刻两种已知标准及未知标准验证逐时结果。隐藏来源贡献替换撤销逐日审批。保留零 AQI、重复读取、空槽、时间和标准校验，以及正式产品不能走 F 入口。 |
| `test_v08_anchor_then_filter_and_ties` | 保留同刻排名并列、污染物等级单位、先选时次再筛城市以及无数据响应。C 仅为同城链接提供读数，C 独占城市不进入 L。 |
| `test_v08_newest_visible_same_standard_even_when_summary_is_missing` | 用最新已遮蔽的同标准批次替换审批边界。显式标准忽略该批次并锚定上一时次，未固定标准选择较新的另一个可读标准。 |
| `test_v08_national_domain_allows_empty_reads_without_city_identifiers` | 保留回环 HTTP 的未登录拒绝和登录后私有、不可缓存的空结果。覆盖最新、`as_of`、显式时次和筛选，逐用途 veto 随控制面退役。 |
| `test_v08_roster_is_disclosed_only_with_independent_field_authority` | 用独立名册证据和匹配的原始城市代码验证分母。冻结名册的代码无法与实际来源单元匹配时，分母仍未知。 |
| `test_v09_hidden_rows_do_not_change_anchors_aggregates_or_next_page` | 用后续已遮蔽批次替换城市范围撤权，检查原时次、聚合和后续页稳定。 |
| `test_v10_partial_summary_excludes_unknown_standard_from_rank` | 保留未知标准可出现在列表且不参与排序与分布的断言。汇总的可比较性取决于来源数据和所选标准。 |
| `test_v10_filtered_summary_requires_permission_in_the_matching_directory_scope` | 用地理目录范围和可追溯贡献验证筛选后的汇总。旧目录范围审批随控制面退役。 |
| `test_v11_rank_paging_comparison_and_revisions` | 保留独立 SQL 排名对照、同刻分页、参数及会话绑定、锚点变化、当前修订和 `page_changed`。测试中的未排序内容冲突会改变公开投影。 |
| `test_v11_validation_and_constant_query_count_with_page_size` | 保留非法参数、重复时间参数、SQL 投影及改变每页大小后的查询数上界。 |
| `test_v09_other_codes_of_one_city_do_not_supply_unlicensed_names` | 用同城邻代码缺失来源贡献验证其不能提供第二标准序列，保留主代码的名称和区域断言。 |
| `test_v08_accepts_hour_labels_in_the_product_timezone` | 使用 Kolkata 整点对应的 UTC 半点输入，保留同一时次两种等价时间标签共用 cursor，以及产品本地非整点负例。 |

## 全国首页 S08

| 旧用例 | 断言处置 |
|---|---|
| `test_home_low_ranking_focus_map_and_stable_cursor` | 保留低值和零值并列、榜单方向、焦点、地图缺省态及分页。可见的非尾城市发生内容冲突后，旧 cursor 得到 `page_changed`。 |
| `test_home_grade_filter_requires_known_series_and_keeps_denominator_unknown` | 保留等级筛选必须指定已知标准，排名数量和未知分母随筛选保留。 |
| `test_home_alias_matches_only_authorized_catalog_and_never_replaces_name` | 以可读来源贡献支撑别名搜索。保留别名仅匹配首页搜索，响应使用规范名称。 |
| `test_home_only_ranks_permitted_subset_and_ignores_hidden_revision` | 用已遮蔽的批次及后续重读替换未获批城市，检查隐藏焦点、榜单、汇总、时次、下一页和不同会话 cursor。 |
| `test_home_rechecks_access_after_snapshot_before_releasing_response[session]` | 保留真实会话及事务提交后会话代数变更，返回 `not_authenticated`。 |
| `test_home_rechecks_access_after_snapshot_before_releasing_response[display]` | 退役逐用途撤权参数。隐藏来源贡献及 cursor 负例由本表的可见子集测试保留。 |
| `test_only_disclosed_trend_links_depend_on_trend_rights` | 将 T 切换到不适用的来源合同，保留当前页焦点和后续页两个变体中的趋势链接隐藏，以及 L 榜单、摘要和 cursor 稳定性。 |

## R08 地图与逐时发布

| 旧用例 | 断言处置 |
|---|---|
| `test_point_registration_matches_code_name_and_source_epoch` | 以现行点位目录实际生效日起点验证注册。保留代码与地名错配、重复注册，补充现行目录不能用于历史起点。历史地图读取夹具使用自编身份关联至旧版 Natural Earth 点位。 |
| `test_map_matches_snapshot_not_page_and_supports_frozen_request` | 保留地图开关、完整快照与当前页区分、坐标、近邻时次、滤选、截断、unlocated 和同刻 cursor。以贡献的固定版本署名替换用途审批署名。点位变化使旧 cursor 得到 `page_changed`。 |
| `test_hourly_per_slot_scope_roster_and_quality[False]` | 保留一个标准、独立完整分母与未知分母、零值、部分结果、两类空槽、非法标准、窗口和字段。已遮蔽贡献替代作用域审批。 |
| `test_hourly_per_slot_scope_roster_and_quality[True]` | 正式范围拒绝显式 F 产品。另建真实登记材料对应的空 CNEMC 取样产品，普通测试实例返回 `outside_source_sample`。F 标记保持原值。 |
| `test_hourly_rechecks_committed_withdrawal` | 退役事务后的逐用途撤权。保留逐时响应的事务后会话检查，读出可比较结果后注销会话仍拒绝发布。 |
| `test_hourly_partial_roster_and_per_slot_attributions` | 同一来源版本的两个时次各自署名，空槽无署名。遮蔽一个城市形成独立名册分母下的部分覆盖。保留分子、分母与公式。 |
| `test_hourly_rechecks_derived_processing_credits` | 固定署名来自已提交批次引用。更换 Product 来源指针后，早先批次仍返回原署名与原计数。 |
| `test_hourly_schema_rejects_impossible_slot_disclosures` | 保留槽位状态、比率、分母、覆盖状态和署名组合的合同负例。 |
| `test_formal_map_does_not_inherit_same_name_or_expired_identifier` | 同名城市或有效期不同的代码无权继承点位。保留地图版本变化使 cursor 失效及正式范围拒绝 F，正式取样产品仍受实际取样边界约束。 |
| `test_credits_only_for_contributors_to_mixed_quality_slot` | 有效可比较项和不可分级槽按固定批次来源署名。同槽未注册来源贡献只用于验证署名和计数排除。 |
| `test_legacy_registration_requires_coordinate_retention_for_whole_epoch` | 固定来源版本、点位时效与身份期合同替换坐标 `retain` 和 `display` 控制。保留期冲突、证据冲突和幂等，补充未登记来源版本拒绝且旧授权表为零行。 |
| `test_coordinate_disposition_preserves_observations_and_identity` | 坐标审批驱动的擦除、续订与恢复链随控制面退役。改测错误点位重绑定被拒时原身份、有效期、证据、观测、当前修订与 Receipt 保留，重试固定点位绑定幂等。 |
| `test_logical_backup_keeps_directory_whitelist_without_map_binding` | 旧逻辑备份的 wire 字段白名单、额外 `map_place_id` 拒绝和恢复后无点位断言随旧导入器退役。当前目录使用注册输入合同。 |

首轮联合验证在隔离 PostgreSQL 得到 **30 PASS / 7 FAIL**。其中两项 R08 正式范围预期已改为 `outside_source_sample` 和 `use_denied`，其余五项来自相邻合同套件仍依赖 `s02_support.allow`。加入归档迁移后的再次验证遇到 PostgreSQL `55000`。`0026_archive_use_grants` 冻结旧表，当时 ORM 快照仍包含旧模型，测试清理失败后留下的行影响了后续用例。五个受本轮修订影响的 R08 用例各自在新实例中通过 setup 和 call，均在 teardown 得到 `55000`。[首轮联合](../../../../tmp/s06-evidence/s06-eb9a7f99f5b9/pytest.json) · [归档迁移快照](../../../../tmp/s06-evidence/s06-49a2439bd944/pytest.json)

旧模型从运行时移除后，S04、首页 S08、R08 发布、点位绑定和回环地图资产联合复跑 **PASS 32/32**。隔离守卫和测试资源清理均通过。[最终收据](../../../../tmp/s06-evidence/s06-a0a35dd2270d/pytest.json)

## S08 全国页合同补验

| 用例 | 断言处置 |
|---|---|
| `test_catalog_link_reopens_the_same_l_snapshot` | 两种时次定义和已知／未知标准保留，固定 F 批次贡献替代过程、保留和展示审批。 |
| `test_l_catalog_links_to_the_readable_indicator_and_its_standard` | 对比同刻 AQI 可读和 AQI 批次已遮蔽。保留首选 AQI 链接及仅等级可读时的独立历史链接，两者均回读同城时刻和标准。 |
| `test_legacy_and_home_national_responses_match_openapi` | 保留旧接口与首页 DTO、焦点、地图缺省态及禁止额外字段。用来源全遮蔽后空列表和零覆盖替代审批驱动的汇总不可用，保留正式范围拒绝 F 的 403 和非法字段 400。核对旧许可表零行。 |

## S02 运行验证

| 原检查 | 处置 |
|---|---|
| V01 S01 升级、重复迁移、隔离回退 | 继续核对 S01 自编数据、原会话及重复迁移。不应新增旧审批行，冷库不存在 `observations.manage_grants`。 |
| V06 水位按新旧版本推进 | 继续通过原 CLI 写 F，通过独立 SQL 核水位、值、当前修订、回执结果、源版本和资格代数，并通过已登录 HTTP 核同一修订保持不变。F 从已登记的自编来源贡献取得可读性。 |
| V08 实际 UCI 归档和样本回读 | 保留本地授权 ZIP 的固定指纹、成员计数、时间、缺测和数值精度；SQL 与 HTTP 核对固定来源账本。不再要求保留原始值、原始单位或行定位。区间内无观测的时次不再额外登记展示许可。 |
| V09–V11 并发导入、重复投递和写入回滚 | 保留同一批次成功／重复的对账、Worker 终态重投、无效归档与请求拒绝、数据库注入失败后无部分写入。 |
| V12–V13 上传、读取和证据身份 | 保留会话、CSRF、导入权限、未登录和正式／自编边界。增核另一个超级用户不能提交非本人暂存文件。退役展示撤销、旧权限版本和逐用途分析断言，改核三个已认证角色按同一正式来源可读，证据入口仍需具名权限，批次只留已归属规范化证据、旧授权表为零行。 |
| V14 定时失效、坐标与混合批次处置 | 逐用途审批驱动的清理退出活动矩阵。历史上传过期、清理和待处理尝试仍由 `test_history_policy.py`、`test_s06_history_generation.py` 验证。 |
| V15 S01 回归 | 原回归入口不变。 |
| V16 Broker 恢复、排队撤权 | 保留 Redis 恢复后重投原尝试和无重复写入。保留排队期间撤销 `import_history`、重复投递仍同一终态，退役针对采集或保留 Grant 的两个分支。F 对账选择器改指向具名权限在持锁写入前重检的现行用例。 |

全国页合同、归档解析、导入权限、精确读、修订水位、历史暂存与重复导入的隔离 PostgreSQL 联合测试 **PASS 63/63**，守卫和清理通过。[收据](../../../../tmp/s06-evidence/s06-cb5c6d24b7ff/pytest.json) `verify_s02.py --help` **PASS**。完整 Compose 验证 **NOT RUN**，本机未缓存 Dockerfile 固定的构建基础镜像，也未提供获准用于本轮的本地 UCI ZIP。未拉取镜像、未访问外部服务，未使用真实卷。该结果不替代真实 ZIP、Worker 重投与 Redis 故障恢复的运行验收。

## S07 启动与 A01 F 归档保护

| 原检查 | 处置和验证 |
|---|---|
| S07 启动后旧到期处置任务仍待处理 | 不再通过已退役 ORM 创建旧任务。隔离 Redis 在默认启动前保留一条旧 `observations.dispose` 消息。实际 Worker 启动后三队列订阅正常，注册表不含旧任务，队列和待确认消息清空，已登录 S01 F 任务仍成功落库并回读。真实 PostgreSQL 的 Beat 排它锁、脉冲、启动故障注入和进程清理继续核对。两张归档表 INSERT、UPDATE、DELETE 均返回 `55000`，行数及摘要启动前后相同。**PASS 21/21**。[宿主收据](../../../../tmp/s07-evidence/s07-b-6c021af9b7ef/V02/startup.json) |
| A01 共用来源的旧处置删除目录 | 改为实际 Worker 日志明确拒绝发往它的同源旧 C 产品消息，保留其目录身份。两张归档表均拒绝写入，独立 SQL 确认三个 A01 观测、对应回执、时次计数以及 21 条质量记录不变。**PASS**，隔离服务均已清理。[定向字段 `cleanup_isolation`](../../../../tmp/s07-evidence/s07-b-aafc810c09a1/V01/result.json) |

S07 首轮未取得拒绝日志，因为默认宿主启动器静默运行 Worker。最终复验依据为已入队消息的实际清空、Worker 注册表、后续任务及独立数据库对账，不改变默认启动配置。A01 演练早期快照全链 **PASS**，[收据](../../../../tmp/s07-evidence/s07-b-09f9040649b4/V01/result.json)。后续工作树快照中，归档、数据保全、地图和逐时等步骤仍通过，但末尾来源切换检查收到 `GET /api/v1/overview/national/` 的 `403 use_denied`，故全链 **FAIL**。固定批次署名定向回归也失败，见 [回归收据](../../../../tmp/s06-evidence/s06-3174055468c8/pytest.json)。当前 `Product.current_publication` 校验当前来源指针，既有来源切换探针则要求读取仍由原批次证明。没有调整业务代码或放宽该断言。未运行实源或使用真实卷。
