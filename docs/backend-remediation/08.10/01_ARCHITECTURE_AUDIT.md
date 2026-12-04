# 08.10 后端架构审计

2026-12-04 · 已审计的整改前基线。后端 `main@6b76c80fd70df82f509450ef4e660d7e204eca3f`，相邻封版前端 `air-quality-frontend/main@93b41162858c09fa73ffa1c31a4b0747ca416d6b`。按本轮产品决定，以本地取得真实观测、解释数据、复算图表和完成答辩的需要判定各项职责。

**首要问题在采集、写入和读取三处同时存在。** 北京一次真实 C 采集已经证明 HTTPX → Worker → PostgreSQL → 登录回读可行。全国 L 的处理代码和两个逐时窗口已有 F 证据，但既有标准库盘点中全国 L 的产品、观测、运行都是零。即使以后取得适用的实际来源依据，按当前代码只打开 Worker 也不能打通全国页。登记、预留、落库、聚合和地图坐标分别要求内部许可，封版首页还只请求旧地图协议。解决这个问题要同时改入口、数据选择和客户端消费。

## 1. 审计口径与证据边界

| 核对面 | 本次读到的证据 | 能得出的结论 |
|---|---|---|
| 正式需求与实施 | 根 `AGENTS.md`、`PRODUCT.md`、V3.0 §§2–3、5–10、12–14、`docs/design/总体实施方案.md` 的 S01–S09 和验收矩阵 | 十模块、同刻同源、单体架构仍有用。D07、D13 及其衍生的生产验收与新定位冲突。`PRODUCT.md` 写着新前端尚待实现，根指向的 `frontend/` 不在本检出，实际交付物在相邻仓库。 |
| 源码与数据库结构 | `backend/{observations,collection,accounts,config,samples}`，各 app 迁移，`backend/config/urls.py`，`compose*.yaml`、`docker/`、`main.py`、`Dockerfile`、锁文件、测试和验证脚本 | 仓内分别有 observations 20、collection 10、accounts 7、samples 2 个编号迁移。跨 app 外键、SQL 触发器、回调和数据清理任务都属于改动面。 |
| 横向依赖 | 在 `backend/` 非 migrations 的非空 Python 文件中逐文件检索 `UseGrant` 或 `usegrant_set`，命中 32 个。再沿 `applicable`、`ReadContext.scope`、`Access`、`SessionCheck`、定时任务和 SQL 展开 | 32 只是显式引用数。`policy.py` 同时提供普通异常、时钟、用户检查和产品锁。把所有引用这个模块的文件删除会破坏登录、时态身份和并发控制。 |
| 封版客户端与规格 | 两仓 `docs/api/openapi.v1.json`，后端 `docs/api/v1.md`、`docs/frontend/`、`docs/operations/`，前端 `AGENTS.md`、`DESIGN.md`、`src/router.ts`、`src/api/` 及各页面 | 正本 57 路径 / 76 操作，冻结副本 55 / 74，二者的版本字符串同为 `v1-phase07-contract`。只比较版本字符串会漏掉全国逐时读、地形资源及既有响应形状的差异。 |
| 运行证据 | 旧整改总表、移交、`REAL_DATA_SOURCE_AUDIT.md` 与下列带数据域的回执。对照端点矩阵、适配器和消费代码 | 本轮是仓库只读审计。历史 PASS 均有其环境和输入范围。本轮运行、联网、实库复盘及浏览器联调均为 **NOT RUN**。 |

**实物盘点影响设计优先级。** 2026-12-04 03:13:52 UTC 的历史库存收据对应旧标准卷，`observations.0010`、`collection.0008`，不是仓库迁移末端。已有 CNEMC 北京一城一小时的 7 个键、7 个当前修订、7 个 Receipt、一个已完成的 A03 Run，唯一 Job 已禁用，当次采集配额已用。原值、原单位字段在该批均无值。11 月 22 日的历史机器端点核验、12 月 4 日的网页可达性、正式入库是三种证据。深圳两个正式报告日和 UCI 501 历史双站导出出自独立的隔离运行，不在上述标准卷。F 的 A01 两时次证明处理链，Natural Earth 的 39 个候选城市点和同源地形证明地图资产可用。真实 L 时次、它们的点位绑定和正式前端使用仍缺证据。[库存](../evidence/CNEMC_DB_INVENTORY.json) · [来源复核](../REAL_DATA_SOURCE_AUDIT.md) · [F 全国链](../evidence/L_CHAIN.md) · [正式 D](../evidence/SHENZHEN_D.md) · [真实 H](../evidence/H_EXPORT.md) · [地图](../evidence/GEO_NATURAL_EARTH_HTTP.md)

## 2. 沿一条真实请求定位耦合

下文 Python 路径均相对于 `backend/`。下列调用串起管理员启用 A01 到普通用户打开全国页的过程。

1. `collection/registration.py::install` 同时登记来源、产品、目录、grants 和任务。没有众多逐项许可，登记目录本身也可能失败。`collection/cnemc_jobs.py::configure` 中的产品、选择集、独立名册、标准依据、回看范围则是采集本身所需的配置。
2. `collection/services.py::scheduled` 登记业务窗和 Run，`enqueue` 在事务提交后调用 `publish`。Worker 的 `tasks.execute_run → services.execute` 再 `claim/reserve`，成功后取数。`admission.admission`、`cnemc_jobs.endpoint_grants/check_total` 将整包获取、加工、目录、留存及累计配额反复与同一 Job 绑定。窗口行锁、代次和请求预留同时承担防重复出站的职责。
3. `collection/adapters/cnemc.py::fetch/parse`、`writer.manifest/commit_chunk` 将请求展开成对象、时刻、指标。`observations/revisions.py::apply_observation` 写观测键、版本与回执，`WriteContext.grants` 却使正常写入、描述字段和质量明细又走一次许可判断。`writer.manifest` 已能跳过部分未知身份并记录问题，单城 C 身份不符则失败。应区分可定位的坏行与不可信的整包。
4. `observations/selection.py::ReadContext.scope` 遍历身份、指标和由许可日期切出的区间。`s04_national._read_national/_hourly_shares/_roster` 分别选择同刻 L、算优良比例、查独立应到名册，再对 `overview_summary`、`national_hourly_share`、`collection_ledger` 另取许可。`national_places.map_points` 对同一修订还要求目录和坐标。选择、聚合和坐标配对要留下，许可区间求交要退出。
5. 前端 `src/api/national.ts::readNational` 正式请求 `home=1&page_size=100&map_limit=100`，`src/types/national.ts::NationalHome` 把地图写死为 `unavailable/never[]`。后端 `s04_national._read_national` 专为旧协议返回空形状。`src/national/snapshot.ts` 使用 F 点位及趋势。故即使库内有真 L，原样部署也不能签收正式地图或逐时曲线。

反向从研究导出查依赖，`accounts/research_exports.py::materialize/download_export` 通过 `research_session`、`observations/research_access.py` 构造可用集合，再由 `analysis_query` 生成数据版本。`loss.py` 及 `research_disposition.py` 将许可变动传播到票据和私有意图。申请人/下载人、统计输入、字节大小与 CSV 安全值得保留，跨时连续许可证据不值得保留。具体的调用者和切换顺序见[整改计划](04_REFACTOR_PLAN.md)。

## 3. 按实际职责处理

每行单独判定。一个文件出现两次，表示其中两项职责有不同去向。

### REMOVE · 删除的业务职责

| 职责与源码入口 | 现状、复杂度与毕设价值 | 整改建议及必须交接的责任 |
|---|---|---|
| 用途审批账本。`observations/models.py::UseGrant`、`policy._grant_basis/applicable/register_grant/revoke_grant`、`selection.grant_bins` | allow/deny、完整字段集、受众、对象、地域、数据日期、生效及留存期、显式字段、撤回和注册时间见证共同决定同一行是否可读。为跨受众经营设计，复杂度高。 | 删除模型、公管动作和判定路径。将真实适用范围、署名与限制归回来源资料和批次。登录与对象所有权另立边界。 |
| 单次验证许可与累计额度。`UseGrant.validation_allocation/max_total_requests`、`collection/models.py::Job.validation_grant/Run.validation_grant`、`cnemc_jobs.check_total`、`compose.cnemc.once.yaml` | 有效保护了北京一次性试验，但重用该流程使下一次小时采集依赖一份新的内部许可。 | 原许可事实随原批次只读保全，禁止重用。下线一次额度运行分支。上游明确的一次性范围按事实终止，下次接入按来源当前实际范围决定。保留共用间隔、并发数和滑动窗口预算。 |
| 许可撤回与追溯处置。`observations/loss.py`、`disposition.py`、`disposition_control.py`、`collection/retention.py`、`DispositionJob.boundary_*` | 按历史时点重构有效许可，继而对观测、候选、目录、任务、私人输出和备份分段处置。维护成本高，误触可损失真数据。 | 取消 grant 生命周期、回溯判定及连锁清扫。把暂存/过期票据清理迁出。实际来源停止供数或条款改变时，停对应入口，按已发生的外部要求单独识别受影响批次并处理。 |
| 许可权威服务与一次性恢复许可。`backup_models.py` 的四模型，`backup_{authority,projection,restore,import,urls}.py`、`scripts/s06_restore_*` | 权限变更摘要链、备份段、操作者身份、会话签发 RestoreIntent、包外签认与受控恢复共同构成第二套控制面。对单机灾备收益小。 | 退役相关 HTTP/CLI 与权限链。以可备份范围、私有介质和隔离还原核数承担灾备责任。旧段及其外部保管义务先清点。 |
| 将发布方正式签发更正设为必过项。`quality_governance.correction_evidence/mapping_candidate/sign_ref`、`catalog_governance.registered`、`tests/test_r08_quality_governance.py` | `sign_ref` 签的是本地短时动作引用。现有 `correction_evidence` 与 `mapping_candidate` 只接纳 F 序列或已编写的特定映射规则。正式域已有认领、隔离、结案实证。没有正式发行方签发接入证据。 | 退役 F 专用签发规则在正式流程中的要求及 BG-029 A 的强制验收。管理员有证可修平台映射、可撤销有效资格，正式源修订仍须可核的源证。 |
| 纯许可管理 UI/API 能力及生产准入。`accounts/profile.py` 的 `manage_grants`，`s08_receipts.grant_withdraw`、`s08_object_audit_scope.GrantTarget`，V3.0 §12.4 / T08、T11 | 已知 grant ID 回执/审计和“三地区跨期、自然 168h、复审”检验的是原运营目标。 | 退役对应类型/动作，改验真实抓取到图表的本地闭环。通用管理回执和命令幂等照常工作。已发布旧证据注明基线，历史状态原样保留。 |

### SIMPLIFY · 保留业务，缩短实现路径

| 职责与源码入口 | 复杂度的实际来源 | 整改后业务行为 |
|---|---|---|
| 来源接入。`collection/registration.py::grant/catalog/install`、`observations/{uci_catalog,shenzhen_catalog}.py` | 一个源登记同时派生大量字段、用途、日期及受众行。UCI 按站和窗生成多个 grant，深圳 AQI 导入也拆成五项确认。 | 来源/数据集资料一次表达真实依据、数据产品、署名及例外。任务和导入只引用版本。用固定适配器限制域名及处理范围，转入规范化链无需再审批。 |
| 统一读取。`selection.ReadContext`、`discovery.candidates/entry`、`queries.read_current`、`detail.read_detail`、`s08_series_selection._authorized_days`、`research_access.Access` | “身份在哪一段有效”与“哪条 grant 覆盖这一天”现在共用分段。遗漏 grant 既可屏蔽真行，又会让合法空结果变成 `403/use_denied`。 | 按产品、对象期、时窗、质量、数据域选择。只在实际受限来源/批次边界裁剪。合法空窗回 200 并说明原因。保存同源链接、稳定分页和跨版本 `409`。 |
| 个人与研究。`accounts/{favorites,research_saved,research_exports,research_session}.py`、`observations/research_disposition.py` | 所有者过滤、Session 版本及数据版本与逐字段 `csv_*`、`statistics_baseline`、许可连续性纠缠。 | 保存选择意图，复访重算。票据保持本人、限时限行、输入版本和安全序列化。来源只读时关闭下载。删 grant 清单及按许可逐字段签票。 |
| 治理与审计。`quality_governance.act`、`catalog_governance.station_change`、`accounts/governance.py`、`s08_object_audit*.py`、`s08_receipts.py` | 普通隔离也需查 review/retain。按对象跨表倒推曾经的授权和签证。 | 管理员具名动作、理由、对象、原版本、结果与 request_id 足以复查。保留 `expected_version`、幂等和权限隔离。按受影响修订重算，下游不能把内部认领当成官方改值。 |
| 排程计划。`collection/s08_schedule.py::preview/perform`、`schedule_segments.check_no_overlap`、`ScheduleTemplateRevision`、前端 `src/api/collection.ts` | 模板、草稿、前驱/后继、交接、生效时段共存。兼有防重叠和支撑封版编辑器的价值，但正常运行一条小时任务不需要操作者手工铺设版本链。 | 常用入口为配置/预览、生效、暂停/恢复。记录配置版本与生效点，历史 Run 引用旧配置。先兼容封版交互，再以重叠窗和在途任务测试决定可合并的内部状态。 |
| Beat、宿主和出口。`config/{celery,scheduler,beat_guard,host_boot,host_config,offline_wsgi}.py`、`main.py`、Compose 与 `docker/cnemc-egress.cfg` | 进程管理、双宿主交接、文件身份、PG advisory lock、Redis 标记、逐次发布见证是为多种验收拓扑叠加的。TLS/固定出口和单 Beat 有直接价值。 | 一个首选本地启动说明、一套数据库/队列归属、一把可检测丢失的锁及业务窗去重。现有隔离出口可复用。主路径验证后再退出冗余宿主交接证明，保留真实离线检查。 |
| 健康证明与验证脚手架。`accounts/operations_first_write.py::FirstWrite`、`operations.health`、`scripts/{s06_*,s07_*,s08_*}` | 首次有效时间靠回溯 Receipt/修订/许可，来源异常、授权失败、服务离线并存。验证器还协调独立签发/恢复实例。 | 观测端只需年龄、最后成功、缺口。管理端留 PG/Redis/Worker/Beat 分项、延迟、积压与 Run 钻取。仅从可查证事实给首次成功时间。大型 F 压测与故障演练留作回归，移出每日启动和业务准入。 |
| 演示样本与历史阶段命名。`samples/{policy,models,normalization}.py`、`config/urls.py` 的 `fixtures/`、`observations/normalization.py` | S01 仍有 `FixtureGrant`、独立 Task/Run/表和公开在规格内的两个 F 路由。正式规范化实际从 `samples.normalization` 导入 `Rejected/parse_time`。 | F 保持可重现且显式隔离。先搬共享解析、盘点 S01 命令和旧路由消费者，再收缩演示授权/重复账本。阶段前缀只作导航，不为改名而改 API/迁移。 |

### KEEP · 对正确性或安全有直接价值的能力

| 能力与证据 | 判定理由 | 整改保护项 |
|---|---|---|
| Django/DRF、PostgreSQL、Redis、Celery、HTTPX。`pyproject.toml`、`uv.lock`、`config/settings.py`、`compose.yaml` | 一个模块化单体，PG 记录事实，Broker 仅送任务。安全边界和本地运维成本匹配。 | 复用 Web、Worker、单 Beat。页面请求只读存储，禁止触发临时外抓。 |
| 事务性工作窗。`collection/models.py::WorkWindow/Run/RunItem`、`services.claim/fence/reconcile_due`、`migrations/0002_ledger_guards.py` | 唯一窗、幂等手工请求、重试前驱、代次栅栏和收据与批次约束处理进程崩溃及重复投递。 | 保留手动/定时共窗、已接收子项、旧 Worker 失效、重投使用原业务身份。HTTP 200、Redis 成功都不足以记业务完成。 |
| 产品与时态目录。`models.py::Product/CityIdentifier/StationIdentifier/SiteEpoch`、`catalog.resolve`、`normalization.valid_selector` | L/C/S/T/D/H/F 隔离，站码按来源及站址有效期定位，排除约束防有效期重叠。同名同码不一定是同站。 | 保护已有主键/外键、地方日、单位、未知标准、合成标识和目录证据。保留 `CitySearchAlias` 的本地检索价值，别名不能改变源身份。 |
| 清洗与版本。`normalization.normalize`、`revisions.decide/apply_observation`、`quality_events.py`、`models.py::CityRevision/StationRevision/Receipt/Change` | 区分缺键、缺测、左删失、零、无效、可疑和争议。可信版本同值也要推进水位，无序冲突需保留候选。 | 独立于来源审批保存字段意义、最小血缘和审计。保护当前键及历史修订、原始高值、输入版本和下游失效。 |
| 用户安全。`accounts/{api,views,profile,session_generation,assigned_permissions,restricted_admin,limits}.py` | 同源 Session/CSRF、限速、权限分配、会话失效、本人资源和受限 Django Admin 保护真实用户。 | 删 `manage_grants` 不等于给普通人采集/改站址。写入、回执与文件下载均在服务端复核所属用户和具名权限。 |
| 分析、性能与一致性。`research_spec.parse_spec`、`analysis_query.relation_sql`、`research_statistics.paired_summary/summarize`、`accounts/research_exports.py` | 同一关系驱动图、表、配对支撑和 CSV。已有 5 用户、百万 F 行时的 4 种负载收据。年度月聚合热 P95 正序约 1.82 s，需盯住锁与聚合成本。 | 保留 SQL、索引、按父版本的明细、有界导出和正确性 oracle。取消许可后仍须测并发和写读一致性。不可把 51 城 F 首页诊断解释为全国实测。[旧性能收据](../06_PERFORMANCE.md) |

### ENHANCE · 直接补足采集和可视化

| 业务缺口 | 现有实现能做到哪里 | 下一步及可见指标 |
|---|---|---|
| 全国积累、城市及站点覆盖 | `adapters/cnemc.py::ENDPOINTS` 仅 A01/03/04/05/07/10，`PRODUCTS` 五个主产品，A10 属同窗补采候选。A02/06 和 A11/12 在矩阵有资料，未列入生产适配。`recovery.scan_gaps` 只对有明确回看策略的任务。 | 优先完成 A01 写入、读取及统计，实源核实同步进行。利用 A11/A12、可信目录或 A01/A07 中无歧义的源标识自动建当期身份，逐行隔离冲突。随后覆盖 C、S 和可用的 T。城市批次轮转受全源限频约束。确有历史接口才补历史窗，报告不可补、漏抓和迟到数。[逐端点方案](03_CNEMC_COLLECTION_PLAN.md) |
| 全国地图 BG-002 | `national_places.verified_place/map_points` 按城码、名称、时段及 `map_place_id` 配准，`data/` 有地形与 39 候选点。旧客户端仅列表/聚焦可正式消费。 | 在同一时次核对真实 L 的稳定 ID 和目录。前端消费 `points-v1`，使用实际图片内容框投影。对真实 A01 全部到报城逐一对照，扩充有依据的点位，显式请求 `map_limit=400`，报告观测、映射、未定位和截断数量。未落点城市仍在列表，点和表点击同一对象。 |
| 全国逐时 BG-003 | `s04_national.national_hourly/_hourly_shares` 已按真实形状提供独立 API。F 在两个槽有验证。封版前端 `src/national/charts.ts` 所在演示路径不能证明正式趋势。 | 真 L 按小时累计，同标准、同窗口逐槽计优良/可比，空分母画断点。快照覆盖分母单列。至少两个源时次，SQL、HTTP、图上数一致。 |
| 日历、观测历史和质量解释 | `research_coverage.evidence_calendar` 只识别特定 UCI H 与 F 日历。对真实 C/S 即便已有时序，E 仍可能未知。`s04_city.read_city/read_city_trend`、`s04_station.read_station` 已区分产品及锚点。 | 记录有独立依据的名册/报送日历及适用期。E 未知仍显示实到 O、有效 V、实际配对 `actual_pairs` 和样本序列。E-common 未知时 P 也为 `null`。日图用 D 自然日报，长序列用 PG 自积累。H 的数据集身份保持独立。 |
| 对象发现与页面局部降级 | 默认 L 产品不存在时 `s04_national._selection` 抛 `Denied`，`src/national/store.ts` 遇 403 清页面。冻结城市/站点页通过后端链接和目录发现对象。 | 区分未配置、合法空窗、部分覆盖、上游不可用和授权拒绝。会话失效或整体确实禁止时清除敏感内容。某子面板无数据时其他块照常读，允许直接从独立目录进入已有 C/S/H/D。 |
| 本地答辩交付 | 后端 `Dockerfile`/`.dockerignore` 构建后端资产，前端独立源码和 Mock 已封版。设计、截图和同源 API 各自有证据，但不足以证明完整联调。 | 复用前端页面、主题、键盘行为和响应式布局，增加正式数据绑定及同源宿主深链。按每个页面实测“来源、时次、样本、图表与明细”，分别报告数据范围、前后端整合与定时运行。 |

## 4. 决策落点

| 原阻塞 | 内部可消除项 | 外部或数据事实 | 解除条件 |
|---|---|---|---|
| BG-002 | 坐标/目录/图层分别索要 grant，旧 DTO 固定空数组 | 已交付合法资产，真 L 对应城码期尚未验证，候选点不能代表全量 | 真实 L 行到同版地图、列表、下钻逐条可复核，报告覆盖与未定位。 |
| BG-003 | 另设分时加工/展示权，客户端只演示 F | 标准卷没有 L。官方城市 T、单次 C 都不能构成全国分时 | 自动取得不同源时次，逐槽 SQL → HTTP → 正式图表对账。 |
| BG-027 | 逐字段/用途/受众审批和旧一次性额度 | 一次北京 C 只据原范围可用，不能据此扩为全国或展示给评委。深圳原始行转让有限制，UCI H 有署名条件。CNEMC 连续整包的适用范围未有相应证据 | 按真实来源条件接入，当范围支持本地链时自动贯通。逐项验 L/C/S/T、独立 D/H、地图素材及页面。未证实的单项标待验。 |

审计结论支持先保住原数据和旧 API 对照样本，立即打通 A01 纵向链。后续导出、备份和授权专用模型清理不构成 A01 实采的前置条件。禁止以清空重建、填万能 grant、用 F 接管正式页面来完成整改。正式设计目标及每一阶段的退出条件分别见[系统设计](02_SYSTEM_DESIGN_V4.md)和[整改计划](04_REFACTOR_PLAN.md)。
