# 第 08 阶段后端整改总表

恢复入口为本目录 `progress.md`，随后完整阅读本表。BG 源自相邻工作区 `audit/BACKEND_GAPS.md` 的最终交接与历史 43 行对账。原优先级取 `docs/frontend/BACKEND_GAPS.md` 第 7 节，专项优先级沿用最终工作单。`BACKEND-001…007` 只作聚合索引。新发现使用 `R08-` 编号。分册记录实现与证据，本表维护任务状态。

## 实施顺序

| 步骤 | 前提与交付 | 完成标准与验证 |
|---|---|---|
| 08.1 基线 | 封版的双仓树、审计和当前工作区。复核全部 BG、七组工单、路由/请求/DTO/模型/测试 | 基线记录提交、契约摘要、整改前完整 pytest 收据及未覆盖节点。每项能找到代码或缺失条件 |
| 08.2 公共层 | 基于同源 Session、CSRF、对象与用途授权、既有序列化/错误边界 | 普通/具名权会话、失权、非法输入、分页游标、时间边界及请求重放分别有正反证据。涉及授权或版本的变更独立 L2 |
| 08.3 数据 | 核对采集与历史、质量、修订、目录、L/C/S/T/D/H/F 及 E/O/V/E-common/P 实装 | 比较隔离数据库账本与实际结果，合法空、零、删失、系列和窗口皆可区分。逐个登记真实来源及公开协议前置 |
| 08.4 用户业务 | 按已冻结的页面调用验证身份和 M01–M07，优先同刻 L、全窗汇总与分页 | 权限裁剪、筛选、研究父版本、保存/导出、附件字节、本人归属与异常在实际 HTTP/PG 上成立 |
| 08.5 管理业务 | 从既有 Job 或登记模板发起，使用独立 PG、Redis、Worker、Beat | 验同窗/同 Run 去重、状态与版本、本人命令回执、质量动作及诊断。对照真实异步消费与 PG，事务/并发改动独立 L2 |
| 08.6 工程与性能 | 正确性回归、同负载且隔离运行的采样 | 实测四类查询与首页，记录数据规模、并发、结果对账及分位数。若超预算，按实际瓶颈整改，同负载复测。核对启动、配置和异常恢复 |
| 08.7 全量回归 | 当前任务代码定版、专属隔离实例 | 跑全套 pytest、各专用节点、Django 系统/迁移、Ruff/mypy/锁文件，真实 HTTP/服务和适用的专项检查。每个未跑项记录具体原因 |
| 08.8 验收移交 | 上述证据、前端树与正式契约 | 对照每个原 ID 及目标，复核 OpenAPI/接口文档与验收者独立 L3，解决 Findings，输出报告和九阶段具体联调条件 |

## 原始缺口

各行列出当前已确认的验收内容、修改或核对位置与前置依赖。测试名相对 `tests/`，服务名相对 `backend/`。`07_VERIFICATION.md` 维护运行编号对应的实际证据，`08_INTEGRATION_HANDOFF.md` 维护正式样本及客户端签收条件。

| ID | 原优先级 | 范围与处置 | 依赖 | 验收标准 | 代码/验证入口 | 本次状态 |
|---|---|---|---|---|---|---|
| BG-001 | P1 | 前端缺口，接现行同刻列表 | 同刻 L、展示权 | 真 L 同刻两批能检索、续批和下钻，变筛选清游标，未知标准保留城市序，已核标准下并列名次正确。 | observations/s04_national → test_s08_national_home | IN_PROGRESS |
| BG-002 | P1 | 双方及素材权利方，正式地图缺投影和许可 | BG-027、版本化位置/素材、CRS、合同 | 有许可的同刻城市落位可追溯，部分可见及撤权正确裁剪。缺素材时正式列表仍作为 S09-01 基本路径。 | observations/s04_national、前端 types/national | BLOCKED |
| BG-003 | P1 | 双方及数据权利方，正式全国趋势缺时序 | BG-027、分时用途和合同 | 检查缺槽、未知标准、部分授权、分母变化，F 与正式趋势可辨，S09-01 列表可单独通过。 | observations/s04_national、PD-04 | BLOCKED |
| BG-004 | P2 | 前端文案错误，说明公开、展示按权 | PD-03 | 游客可读说明。仅展示获权的同批 AQI 与等级，未知分母可辨，浓度、IAQI 和分发另有依据。 | observations/projection、test_s04_national | IN_PROGRESS |
| BG-005 | P1 | 后端补仅 S 权的合法发现，前端沿返回链接读取 | S 目录权 | 仅 S 权且无近时观测仍可到合法目录，空目录与受限可区分，撤权后入口和旧结果收回。 | observations/discovery、test_s07_catalog | IN_PROGRESS |
| BG-006 | P1 | 前端请求错误，后端接口已支持 | BG-005 | 省略和显式 `at` 两条链均能续批。改变原条件配旧 token 返回 `400/invalid_cursor`，主界面改条件回首批。 | observations/s04_station、test_s04_station | IN_PROGRESS |
| BG-007 | P2 | 前端可接现行精确读，权利方提供正式 D | BG-027，地方日报 | 有权显示地方日与署名，合法无报保留空分支，失权收回，小时均值始终单列。 | observations/queries、test_s07_exact | IMPLEMENTED / 正式样本 BLOCKED |
| BG-008 | P2 | 前端接已有时效，双方延期增强目录及研究 | PD-05、站型/应到名录 | 当前批与全量标明，缺年龄或阈值显示未知，有时标能解释年龄。新增能力以获权站型、日历、时区和分母独立验收。 | observations/s04_station、test_s04_station | IMPLEMENTED / 增强 DEFERRED |
| BG-009 | P1 | 普通页与研究/精确版本各自独立 | 同一会话与授权快照 | `detail.v3` 同账号换 Session、旧 v2 或不同主体的既有可读请求返回 400/invalid_cursor；目标域不可读优先 403/use_denied。同会话非末行修订或部分撤权改变投影返回 409/page_changed；仅隐藏行变化不失效。 | observations/detail、s04_http、test_s04_selection | IN_PROGRESS |
| BG-010 | P2 | 后端非法选择器误空，前端保留错误与空态 | 产品、报告类型、标准 | 获权对象 C+日报、D+小时、错误标准拒绝 `400/invalid_request`，合法 D 空日返回 `200/count=0`，无权请求保留原授权边界。 | observations/normalization、queries、test_s07_exact | IN_PROGRESS |
| BG-011 | P2 | 前端模型与说明，未证实正式页面误链 | BG-010 | 同一逻辑观测两版显示不同修订，未披露键时没有治理跳转，精确读版本不进入研究父版本参数。 | observations/queries、test_s07_exact | IN_PROGRESS |
| BG-012 | P1 | 双方缺口，图点缺可核的支撑范围 | 父查询与明细用途 | exact 单槽、range 尾段截在父窗 end、不同列及缺槽分别核明细，父版变化重读，缺目标/权限时关闭该入口。 | observations/research_statistics、test_s05_statistics | IN_PROGRESS |
| BG-013 | P1 | 双方缺口，后端提供同父版同口径真实配对 | BG-012、共同有效 P | 用同父版真实 x/y 对照共同分母，未知日历下区分实际配对及入算集合。跨页无错配，P<30/零方差原因明确，截断不改变服务系数，撤权清除。 | observations/analysis_query、test_s05_statistics | IN_PROGRESS |
| BG-014 | P2 | 已有部分能力，前端按权接入，其余增强单验 | PD-05，共同覆盖 | 各站 18/24、共同 12/24 时无全天排名，部分窗单标。零 IQR、缺月、无明细权不虚构异常点或补齐缺段。 | observations/research_statistics、test_s05_statistics | IMPLEMENTED / 跨期 DEFERRED |
| BG-015 | P1 | 仅文档枚举错误，映射已订正 | 受控父组 | 断言正式请求体和 `summary` 拒绝，`200/no_data` 无票，获权有数据分别签两种票。 | accounts/research_exports、test_s05_private | IN_PROGRESS |
| BG-016 | P1 | 前端确认窗缺口，受控默认列，附加选择延期 | PD-06、字段权 | 核申请前展示的产品、来源、时区、窗口、质量及列与请求和 CSV 一致，含非 valid 行时标明。签票/下载各自复权，测试空数据。 | accounts/research_exports、test_s05_private | IMPLEMENTED / 附加列 DEFERRED |
| BG-017 | P1 | 后端文件协议缺口，前端分开验两域附件 | CSV v2、签发/下载重核 | 中性来源名的正式及 F、detail 及 aggregate 四种文件脱离页面仍可识别。旧格式到期或安全失效后重申，新版附件核字节与摘要，撤权禁下载。 | accounts/research_exports、test_s05_cost | IN_PROGRESS |
| BG-018 | P2 | 前端沿现行入口，持久来源反查延期 | PD-07、本人票据 | 两会话分别读票、复访、下载，核过期、清理后 404、撤权。元数据成功不提示保证可下载。 | accounts/research_exports、test_s05_private | IMPLEMENTED / 长期票源 DEFERRED |
| BG-019 | P2 | 仅规格错误，后端修收藏顺序及裁剪描述 | 本人、同域 | 同创建时间跨两页按 ID 降序，锚失效冲突，撤权最小形状可解码，前端不推全量顺序或总数。 | accounts/favorites、test_s04_favorites | IN_PROGRESS |
| BG-020 | P2 | 前端拒绝后清理缺口，映射已澄清 | BG-019 | 他人/异域 404，本人目标失权 200 仅 id/kind/state，保留删除 204；从首选产品和普通复访两入口拒绝后均清旧摘要。 | accounts/favorites、test_s04_favorites | IN_PROGRESS |
| BG-021 | P2 | 前端保留待核对；任意目标直查为延期增强 | PD-07，稳定目标反查 | 第 301 项不误报未收藏，重复同偏好请求复用既有记录，异偏好返回冲突，跨人/域不可发现。 | accounts/favorites、test_s04_favorites | DEFERRED（现行列表另验） |
| BG-022 | P2 | 仅规格错误，后端收窄保存方法 | BG-012、本人意图版本 | 新建/编辑的 statistics、compare、pearson 按既有权限和修订处理，detail 保存拒绝，研究明细仍可请求。 | accounts/research_saved、test_s05_private | IN_PROGRESS |
| BG-023 | P1 | 现行角色模型成立，前端按目标具名权回跳 | PD-01、会话 | 覆盖无 next、获权/未获权 M08–10 深链、会话失效与公共兜底。注入角色和真实可产生账户分列。 | accounts/profile、test_s08_capabilities | IN_PROGRESS |
| BG-024 | P1 | 现行权限分工成立，前端守卫与治理方分别验权 | PD-02、辖属目标 | 非 staff 具名权、仅 staff、可/不可管理目标及仅诊断角色分测 HTML/REST/SPA，不能从拥有一项权限推导另一项。 | accounts/restricted_admin、governance、test_s06_accounts | IN_PROGRESS |
| BG-025 | P1 | 集成取证，宿主交付方及前端负责 | 集成宿主，第09阶段 | 浏览器首达/刷新根、受保护深链、三旧址及未知 `/app`，记录实际 HTTP 状态、页面与回跳。API、Admin、探针各自按现有协议。 | config/urls、前端 SPA 分流 | DEFERRED |
| BG-026 | P1 | 集成取证，双方与隔离服务负责人 | 隔离 PG/Redis/Worker/Beat，09 同版页面 | 在本地 PostgreSQL、Redis、Worker、单 Beat 与同源浏览器跑观察/治理/研究三链。留两会话撤权、原回执、同窗并发唯一、真实下载字节及各自版本。 | scripts/verify_s06、verify_s07_host、tests/test_s07_contract_user_http | IN_PROGRESS / 页面待09 |
| BG-027 | P1 | 数据/素材权利方及集成方提供正式证据 | 各来源、用途、受众及有效期的证据 | 分项登记授权对象、许可操作、时区/标准/位置及验证批次。D、H、L/C/S/T 在线、地图各留收据，缺哪项即该项待验。 | observations/policy、collection/admission | BLOCKED |
| BG-028 | P1 | 后端缺独建/首挂，双方保留两项独立交付 | PD-08，S09-02 新建/首挂 | 基本链用获权 Job/模板验。扩展单独验停用创建、首挂保持原 Job、重复/并发不新建第二项，激活逐项核准。 | collection/s08_schedule、test_s08_schedule | DEFERRED（既有模板另验） |
| BG-029 | P1 | 后端与正式来源签发责任方，有证 A，否则 B | PD-09、正式签发方及版本 | 正式有据样本能签发、核验、推进版本，只影响相关组。过期、撤权、无据或错对象拒绝；F 演练单独留证。 缺合法证据或签发责任时验获权审阅、隔离和 F 演练。 | observations/quality_governance、test_s06_quality | BLOCKED（受控审阅另验） |
| BG-030 | P1 | 双方缺口，后端逐事件资格、前端消费 | 逐事件当前资格 | 两名审阅者测 open、本人/他人 in_review、resolved、只读、过期证据。资格与 POST 同规则裁决，页间失权或版本竞争仍能拒绝。 | observations/quality_governance、test_s06_quality | IN_PROGRESS |
| BG-031 | P1 | 双方缺口，后端提供获权键或批次链接 | BG-030、证据展示权 | 城市/站点有键无批次、仅结构事件、无原值许可和随后撤权均核详情及跳转。修订 ID 不用作观测键。 | observations/quality_governance、queries、test_s06_quality | IN_PROGRESS |
| BG-032 | P1 | 后端资源级隐匿缺口，前端拒绝后清理 | BG-030、对象权 | 对缺对象和隐匿对象比较读、写及关联的响应状态/体，旧证据清空。区分未认证、CSRF、全局权限，获权版本冲突仍可恢复。 | observations/quality_urls、test_s06_quality | IN_PROGRESS |
| BG-033 | P2 | 前端先对齐已实现读回与资格，后端补规格 | 运行、目标版本 | 暂停、源恢复读回共享目标的状态/版本；计划 GET 允许没有写回执，重投返回原 Run/Window，不能仅凭 pending 重投。缺关联与已知空集合分别呈现。 | collection/s07_admin、accounts/s08_receipts、test_s06_collection | IN_PROGRESS |
| BG-034 | P1 | 双方缺口，后端按原回执投影当前可见影响 | BG-030、原信封、本人 | 首包丢失后原信封定位同一动作，跨键新旧受影响组失效、无关组保持，随后撤权不返敏感详情。查无回执仍标未证实。 | accounts/s08_receipts、test_s08_receipts_session | IN_PROGRESS |
| BG-035 | P1 | 双方缺口，后端补原导入只读查账 | 原 stage、授权、导入代际 | 本人两份同期 stage、丢首包、并发及另一账号下只确认原 attempt，过期/撤权无泄漏。重复只读查证不创建、调度或重投业务尝试。 | observations/history_status、test_s06_history_generation | IN_PROGRESS |
| BG-036 | P2 | 前端沿获权链接或原账本；额外关联投影后端另排 | PD-08、部分可见 Window | 如开启，Run 只链接获权 Job，Window 上只列可见关联。独立深链、共同窗、部分可见及撤权均复测，人员字段逐项授权。 | collection/s07_admin、test_s06_collection | IMPLEMENTED / 多 Job 增强 DEFERRED |
| BG-037 | P2 | 后端动作与理由未逐对校验，前端消费资格 | 动作/理由配对、锁内版本 | 例如 claim 配 claim_review、correct_source 配 verified_correction，合法单值错配须受控拒绝。兼测陈旧版本，确认状态/版本未推进、无成功动作事实。 | collection/control、observations/quality_governance、test_s06_quality | IN_PROGRESS |
| BG-038 | P2 | 限定现行窗口/源地方日，新增全局指标独立延期 | PD-10、指标责任/受众 | 探针过期、未知发时、仅部分授权各自呈现。新增指标逐项对照时间、样本和权利；抓取时刻不能充作源发布时间。 | accounts/operations、collection/s07_admin、test_s08_operations | DEFERRED（窗口诊断另验） |
| BG-039 | P2 | 后端已有诊断，前端按权使用 | PD-10、源地方日 | 空日、零/未知分母、部分授权、截断分别显示，在同一获权窗口中与后端证据一致。 | accounts/operations_first_write、test_s07_operations | IN_PROGRESS |
| BG-040 | P2 | 未调本身不构成缺陷，治理/运维及前端验交接 | PD-11、主机保管人 | 按操作区分意图受理、原生治理与主机执行。F-only 不进入正式域，失权入口收回，备份/恢复验收仅用隔离临时数据。 | accounts/restricted_admin、observations/backup_urls、test_s06_backup | IMPLEMENTED / 生产交接待09 |
| BG-041 | P2 | 旧规格与 DTO 差异，现行后端已订正，前端按分支核验 | 当前两仓版本 | 校验三研究方法、裁剪/空结果、质量首次/重放/回执的 required/null/缺省、ID 与日期解码。以 1、2、3 组请求核对组数上限及跨组约束与实际 HTTP 一致。 | api/openapi.v1.json、test_s07_contract、test_s07_contract_user_http | IN_PROGRESS |
| BG-042 | P2 | 双方保留跨期、空间、批量及主机扩展的原目标 | PD-05/10/11、逐专项定义 | 若推进，对照窗口径、授权边界、分母、批量逐项结果/冲突、主机执行凭据分别有可复核用例，现有单对象链可独立验收。 | observations/research_spec、quality_governance、backup_restore | DEFERRED |
| BG-043 | P2 | 正式 D 导出延期，后端修地方日语义，前端按许可开放 | PD-06、正式 D 日期及字段用途 | 非 UTC 跨日样本逐字节核表头、地方日、空瞬时时刻与署名。无导出权拒绝，已有精确阅读路径单独成立。 | accounts/research_exports、observations/analysis_query | DEFERRED |

BG-009 的最终版本已确定同账号独立 Session 之间的普通游标失效。BG-041 以 `v1-phase07-contract` 验证。原表中曾待决定的措辞留作来源追溯。

| 旧工单 | 本次归口 |
|---|---|
| BACKEND-001 | BG-001/002/003/004/027 |
| BACKEND-002 | BG-005/006/007/008/010/027 |
| BACKEND-003 | BG-009/011 |
| BACKEND-004 | BG-012/013/014，RS-03/07 |
| BACKEND-005 | BG-015/016/017/018/043 |
| BACKEND-006 | BG-028～037，正式签证与调度按专项取证 |
| BACKEND-007 | BG-038/039 |

## 本次新增

| ID | 来源 / 范围 / 优先级 | 依赖与整改 | 验收标准 / 位置 / 证据 | 状态 |
|---|---|---|---|---|
| R08-01 | BG-033 投递与本人回执，P1 | 发送确认晚于 Worker；同 Run 认领时收敛投递状态 | `collection/services.py`；真实 Redis/Worker，单次登记和业务处理，待核失败不提前置 sent。旧消息复验 `s06-df398c3c164e` | PASS |
| R08-02 | BG-033/036 暂停的计划换段，P1 | 区分下次扫描游标和本段末槽的右边界 | `collection/services.py`；`s08_schedule_runtime.py pause-source`、`pause-product`，旧新两段均有真实跳过账本且无多余窗 | PASS |
| R08-03 | BG-014/016/017 部分覆盖的共同样本 CSV，P1 | 当期获权部分均值与整期结论分开 | `accounts/research_exports.py`；部分均值仅在共同有效样本上计算，保留 `partial_coverage`；下载字节与旧票摘要复核 | PASS |
| R08-04 | BG-012/013、RS-07 空配对的入口，P2 | 按明细用途和实际配对数给描述 | `research_statistics.py`；无配对、未知分母有配对、仅汇总、方案复跑；保留直接明细端点独立核权 | PASS |
| R08-05 | BG-041 机器规范，P2 | 用条件 schema 描述已存在的详情及导出方法限制；无新路径/字段 | OpenAPI 正反例与真实 HTTP 拒绝相符；兼容冻结客户端；09 同步副本 | PASS |
| R08-06 | BG-039 获权空日与不可见日期，P1 | 核对冻结的源地方日日桶与实际语义 | 三天（有数、获权空、无权）及无权长窗。现有 `window_count` 只表示可见窗口，同产品 Job、目录身份、指标和结束时再核权。`s06-452100f9dd5c`；已有窗的 Job 指标按冻结选择裁剪 `s06-3d3910d8a873` | PASS |
| R08-07 | BG-003 / PD-04 核心汇总，P1 | 按源时区、单个已知标准、逐槽真实 L 聚合，现有单时刻汇总权不可推定跨时发布权 | 共享同刻分析口径，隔离 F/PG 复算授权集合、零/未知分母、真零和缺槽；正式用途及 HTTP 合同仍以 BG-003 的确认作前置 | PASS（F 核心） |

## 已确认边界与具体检验

- 现行基本软件、正式地图、正式趋势以及 T11 在线分别签收。仅在软件和所有必需整改均获证时，才能有条件交接已冻结的基本链；BG-002/003 正式输入或协议未获确认时，不宣布整个阶段无条件完成。BG-027 含 L/C/S/T、D 地方日及 H 同集同城双站的各用途许可；BG-029 的签发责任由来源方确认。地图按同快照稳定 ID、几何版、CRS、无权/撤权/截断裁剪验，站址不能代替城市点。逐时 L 按 PD-04；分母限当槽授权、有效、可比和可判的城市，分子只计优良，零分母留缺。
- 最终工作单分项优先级优先于历史列：地图/趋势和正式来源、D/H 及目录空间专项、签证 P1；独立建 Job 与首次挂计划、多 Job 投影、附加列与票源、收藏反查、全局诊断和额外主机治理 P2。原始编号不重计。旧报告的权限和页面注入不算真实源。
- T05 用 `verify_s06.py collection` 和 `s08_schedule_runtime.py` 比对原 Run/Window/Worker；T06 验 `v1=10 → v3=10 → v2=20` 水位及兄弟组，含 `test_s06_quality.py::test_v06_watermark_content_and_precise_ticket`、`test_s05_private.py::test_v13_same_content_watermark_and_later_correction` 的精确读、统计和旧票字节。T08 用 `test_observation_disposition.py`、`test_s06_disposition.py` 核展示权与留存撤回在源库的不同结果，再用 `s06_restore_verify.py` 独立临时恢复目标与保管人验数据不复活。T10 用 `verify_s07_host.py startup/offline`，外采关闭。T11 有权试运行与自然 168h 单列。RS-07 的统计桶、成对支撑、热图、方案复跑和直接明细 POST 以 `test_s05_statistics.py`、`test_s07_contract_user_http.py` 核对。
- 性能依 V3 §10.2 和 `docs/verification/S07_T09.md`：百万 F 小时行、Compose、5 个已登录并发会话。24h 单对象和 100 行明细热 P95 ≤1s，5 对象 30 日及单对象一年月聚合 ≤2s；`verify_s07.py performance heat` 采冷热与正确率，`diagnose` 记录执行计划。`verify_s07_host.py national-profile` 为首页 51 城诊断，没有独立批准的首页 SLO。仅有实测瓶颈才优化。
- 后端行为与现行合同优先，规格勘误只补足原规则；对冻结前端副本记录差异，由 09 维护方同步。对破坏性变更与尚未定版的新路径/DTO 先取得决策。

## Overall Acceptance

- [ ] 原 43 项逐项核对，所有当前必需 P0/P1 通过，正式地图、趋势及其他专项各有如实判定和下一责任方。
- [ ] 封版页面必需操作有真实后端服务、数据语义、权限和错误分支的证据。核心正确性、安全与可靠性缺陷已处理。
- [ ] 运行说明可启动必要服务、迁移通过、实测性能可复核、必需测试和全量回归通过，跳过项逐项解释并在专用环境补证。
- [ ] 实现、OpenAPI、接口说明与前端适配计划一致，封版前端提交及工作区已复核。
- [ ] 最终整改报告和第 09 阶段移交包含统计、代码变更、运行证据、外部专项、遗留风险和明确准入结论。
- [ ] 独立终审覆盖最终任务，全部 Finding 已复验处理或取得用户明确的具体风险接受。
