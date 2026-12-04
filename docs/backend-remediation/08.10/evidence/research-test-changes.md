# 08.10 研究查询、系列目录与导出测试迁移

| 既有覆盖 | 现行验证 |
| --- | --- |
| `test_s05_selection` 的字段审批和日期审批切分 | 由固定来源、唯一贡献回执、批次遮蔽、对象身份期和请求域确定读取边界。保留独立 SQL 对账、输入版本、分页、CSRF、单位、整地方日报和历史日历断言。 |
| `test_s08_series` 的 `analyze` 许可和拒绝条款 | 自编 F 与 UCI 在空许可表中按实际批次发现系列。无回执、未知批次和双贡献均无法作为锚点。UCI 仅展示登记窗口。保存站点的同源所属城市，校验目录变动和跨域游标。 |
| `test_s05_statistics` 的范围审批、Pearson 展示 deny 和异常权限 | 以空槽、未知分母、零共同对和批次遮蔽验证限制。保留 E/O/V、共同分母、成对 UTC 时刻、统计和明细一致性、热图、异常、DST 及有效样本断言。长字符串在输出边界注入，保留真实 HTTP 内容协商及 JSON 字节上限。 |
| `test_s05_private` 的审批字段和伪正式 F 下载 | 保存查询基线仍保留统计内容版本，许可清单为空。自编 F 保留明细和聚合，署名来自贡献批次。UCI 使用登记历史批模式验证正式域明细和聚合的字节列宽、归属、跨域拒绝及署名。S03 目录身份可读，CSV 申请拒绝。保留双组、所有权、历史票据重检、过期回收及公式转义的真实 CSV 往返。 |
| `test_s05_revisions` 的修订写入许可 | 保留可信版本冲突、数据资格和旧票据。自编 F 的映射修订使用原贡献回执的署名和抓取时刻。等均值但不同行组成仍触发保存查询与附件版本冲突，遮蔽原批则派生行退出统计。 |
| `test_s05_races` 的撤回和 deny 竞争 | 以批次遮蔽和固定来源解除绑定替代。保留独立数据库连接、`pg_blocking_pids`、双顺序、时限、会话、本人资源、原子提交和反向产品次序。独立 SQL、固定列、来源署名、空许可清单、SHA-256 和 HMAC 对账冻结快照。旧 grant 生效/到期、临时 deny 及按 grant 清除私有对象的断言退役，最后一次数据库时钟的票据 TTL 检查继续运行。 |
| `test_s05_cost` 的许可查询顺序与旧产品署名输入 | 查询计划断言验证固定来源原始贡献进入 SQL、SQL 不访问许可表。保持 9,999/10,000/10,001 行、4 MiB、响应大小、真实等待、SQL 次数和 EXPLAIN 检查。行数测试用紧凑 F 编码让行数和字节边界能独立触发。 |

## 验证

- **PASS**。目标代码及测试的 Ruff lint、format 检查和 `git diff --check`。
- **PASS**。`s06-da1ea5ac5b05` 对研究范围七个测试文件执行全部 127 项，守卫和回收通过。检验 9,999 和 10,000 行可下载，10,001 行拒绝，首个输入版本约 594 ms。小、大样本的 CSV 准备均为 29 条 SQL，下载为 24 条。票据过期清理用例 `test_v18_cleanup_expired_metadata` 通过。
- **PASS**。`s06-7d612bf3dbb0` 使用守卫的隔离 PostgreSQL 完成映射修订和系列目录回归，12 通过，回收通过。正式 UCI 使用本地构造的登记批模式。
- **FAIL（修复前）**。`s06-b8681d97f17d` 的整组回归 126 通过，CSV 行数用例的首个明细请求在 12 秒超时。隔离复跑单例 `s06-c044ea940053` 通过，首个明细约 347 ms。整组 `s06-f797608aa5b3` 复现超时，`pg_stat_activity` 显示研究关系 SQL 持续占用 CPU，未观察到锁等待。常规 F 选择现通过依赖锁保护的范围查询判定是否存在映射修订，只有存在时才加入派生来源分支。
- **FAIL（修复前）**。`s06-91ee89e578b3` 的行数边界用例通过。CSV 下载需要 26 条 SQL，高于既有上限 25。研究上下文现随产品读取其来源资料，消除重复获取。
- **NOT RUN**。本证据范围的实际 UCI 包导入、真实业务卷、实源请求及阶段 09 页面回归。北京旧批与深圳 D 的专项结果由其验收记录提供。

## 剩余旧许可回归退役

| 退役测试 | 对应现行覆盖 |
| --- | --- |
| `test_registration_and_decision_share_the_audience_matrix` | 旧许可创建、受众选择和角色矩阵退出。现行普通账户用 Session 查询，管理入口的具名权限由账户和治理测试覆盖。 |
| `test_derived_fields_require_one_complete_explicit_allow` | 指标、统计、明细和 CSV 列退出许可矩阵。系列和明细检查批次血缘，导出仍执行公开列白名单与 JSON/CSV 预算。 |
| `test_scope_and_deny_preserve_authorized_basis` | 逐字段准许和拒绝条款退出。系列测试校验对象、时间、域、固定来源和唯一贡献。 |
| `test_analyze_and_export_grants_do_not_cross_products_or_operator_use` | 旧 operator 分析与普通用户许可表退出。自编 F 和登记 UCI 的普通账户可读取及按产品导出。S03 读不含 CSV 权限。 |
| `test_read_context_rechecks_time_and_separates_purposes_and_audiences` | 许可时钟和受众重检退出。会话、票据 TTL 与最后一次 PostgreSQL 时钟检查继续验证。 |
| `test_current_allow_retires_ticket_in_registration_transaction` | 旧许可登记触发票据失效的路径退出。双顺序并发验证来源解除绑定、批次遮蔽、事实版本变化与私有资源归属。 |
| `test_future_grant_shortens_only_intersecting_ticket_at_activation` | 未来许可生效缩短票据期限的行为退出。票据使用固定 TTL，保留已有到期值。 |
| `test_ticket_born_before_scheduled_allow_never_revives_after_grant_expires` | 未来许可生效后拒领的行为退出。保留过期与清理、当前输入变化和旧票据拒领。 |
| `test_cnemc_disposition_locks_union_in_pk_order_across_sources` | 跨源旧处置任务退出。当前双产品导出以反向输入次序运行，验证固定加锁顺序；独立切断批次读取与正常写入的并发覆盖继续运行。 |

`observations.expire_research` 继续通过 Beat 向历史队列投递。清理测试覆盖过期前后 HTTP 状态、另一张仍可用的票据以及已到期旧基线的元数据清除，保留保存意图和归属。

- **PASS**。V16 使用现有 UCI 内层包运行 `verify_s05.py -- scripts/s05_v16.py`。隔离 Redis/Worker 发送一次，暂存清除，PostgreSQL 计 1 批、192 个站时、1,152 个键/修订/回执、1,130 个有效值和 22 个缺测。12 组双站比较对账通过，窗外为空，旧版本被拒。正式明细和聚合 CSV 包含批次署名，跨域领取返回 404。历史许可表计数为零。收据 `tmp/s05-evidence/s05-db00e51ce6/V16/h-reconcile.json`。
- **PASS**。`verify_s05.py -- scripts/s05_runtime_checks.py restart` 使用同一数据库 Session 跨 Web 重启，下载返回 200。到期返回 410，运行清理后返回 404。已到期的旧基线元数据清除，保存意图仍在。收据 `tmp/s05-evidence/s05-70f539ac2c/V18/restart.json`。
- **PASS**。剩余研究许可代码移除后，复跑七个研究文件的 127 项隔离 PostgreSQL 回归。守卫和资源回收通过。收据 `tmp/s06-evidence/s06-44e1cbaa95e5/pytest.json`。

### ARCH-L2-01 旧 CSV 票

V3 的 `s05.csv.v2` 签名包含非空许可依据，现行同格式票的依据恒为空。使用已存字段识别须退役的 v2 签名及 v1 票，无需修改库结构、CSV 字节或 HTTP 结构。旧票在确认账户、请求域和有效 Session 后，未到期返回 `409/method_changed`，到期返回 `410/expired`；不解析旧查询、不重检旧许可、不生成附件。当前票继续检查资料是否可用，无法使用时仍返回 `403/use_denied`。

- **FAIL（修复前）**。隔离 PostgreSQL 保有四张跨迁移票和旧会话，首次下载进入旧查询解析，未走预期的元数据拒绝路径。收据 `tmp/s06-evidence/s06-7fadcaadd5a6/pytest.json`。
- **PASS**。隔离 PostgreSQL 用历史 ORM 在退役迁移前写入已过期和未过期的 v1/v2 票，迁移后票据元数据不变。真实 Session 请求验证 `410/expired`、`409/method_changed`、异账户或域 `404/not_found`、作废旧 Session `403/not_authenticated`，所有拒绝均无附件。`test_s05_private.py`、`test_s05_races.py`、`test_s05_revisions.py`、`test_s07_contract_user_http.py` 共 85 项通过，守卫和回收通过。收据 `tmp/s06-evidence/s06-5f35fdaac557/pytest.json`。

## S04、S06、S07 读路径

| 既有覆盖 | 现行验证 |
| --- | --- |
| `test_s04_city` 按字段撤回展示许可 | C、L、T、S 保持分离，污染物及抓取时刻来自唯一原贡献；迟到回执不改当前投影。未知资料版本不进入导航，遮蔽贡献批次后读数为空、原回执仍在。 |
| `test_s04_station` 按许可日期及字段隐藏目录 | 用站码有效期与目录版本区分身份可用性，校验跨搬迁身份、右标时窗、目录游标时钟和已不可见锚点。 |
| `test_s04_favorites` 旧撤回和旧处置任务 | 资料或目录身份不再可用时仅返回本人占位收藏，不删除站点、城市、任务或收藏。保留异用户 404、跨域、并发新增、分页和换产品。反迁移再迁移保留 Session、旧修订及窗口，不为无资料旧行补造出处。 |
| `test_s04_noninterference` 以撤回分对象许可模拟隐藏行 | 遮蔽批次内的已提交修订不改变可见卡片、趋势、站点、明细、收藏和两类分页，失去资料绑定后保持私有占位。 |
| `test_s07_exact` 以逐字段许可变化检验精确版本 | 不同账号读取同一修订有不同令牌；非贡献批次及可变产品署名不影响原投影。新修订更换令牌，重复贡献或批次遮蔽时不返回读数。 |
| `test_s06_pending_http` 旧处置、重发许可及清除 | 保持被遮蔽批次和修订在 PostgreSQL，普通账户不能复核证据。精确读取为空、样本数减少、旧明细和 CSV 返回 409；独立批次的统计、保存、CSV 字节和数据库回执不变。S07 合同继续校验 HTTP 状态与错误结构。 |

- **PASS**。七个测试文件 29 项隔离 PostgreSQL 回归通过，守卫和资源回收通过。收据 `tmp/s06-evidence/s06-44ddc455d472/pytest.json`。
- **PASS**。现行项目虚拟环境和隔离 PostgreSQL 执行独立 `s04_checks` 的 9 组 HTTP/SQL 检查。归档迁移前后同一 Session、库快照和读取相符；UCI 两站两窗逐行对账 187 条有效 CO，窗外为空且不推断坐标；F 导航、收藏的域隔离和权限撤回通过。实际 SQL 计划覆盖小库和扩展到 320 城、1,438 个站点观测键的 F 库，注入数据库连接故障后恢复。收据 `tmp/s05-evidence/s05-ceb9560d0d/s04-host-checks.json`。
- **FAIL（容器环境）**。`verify_s04.py` 的既有缓存镜像导入 UCI 后启动 Web 失败，原因为镜像缺少 `whitenoise`。无残留容器。收据 `tmp/s04-evidence/s04-verify-24660fbd7d63/checks.json`。此检查的宿主机复跑见上；Worker 异步实际导入另见上节 V16。
