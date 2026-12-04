# 08.10 验证

## 当前交付版本

**真实北京 C/S 两窗 PASS。** 12 月 4 日北京时间 20:00、21:00 均由自然排期取得，每窗 A03 一次、A04 一次。两个初版库存核验都返回 `api_sql_readings`。停采后，`fa3a5c00` 对原库核到 14 个城市键、23 站 322 个站点键，累计 336 条唯一贡献回执。M02 七项与 C 历史、M03 代表站及全部站址的认证查询、双站分析通过。监督清理于 13:46:49 UTC 完成，全部专用资源回收。标准卷所属容器离线。[业务汇总、质量与版本](evidence/business-receipts.md#北京-cs-两个自然时次) · [原收据](../../../tmp/s07-evidence/s07-b-3ae976dcc252/result.json) · [清理](../../../tmp/s07-evidence/s07-b-3ae976dcc252/supervised-cleanup.json)

- 后端核验器提交 `fa3a5c00e337f285d7cbe83be8106beb859918a2` 在实际 PostgreSQL 16.16 通过全仓 745/745 项，失败、跳过均为零。五认证会话、百万行自编观测的四形状各 50/50 正确，热 P95 为 456、705、1031、1377 ms。静态、标准 Compose、私有出口及离线切换均已通过，整组退出码 0。[同一提交的完整结果](../../../tmp/r0810-release-5QUsXZSg/backend-fa3a5c0/result.json) · [整仓逐项](../../../tmp/s06-evidence/s06-d982b93f90da/pytest.json) · [本版性能](../../../tmp/s07-evidence/s07-b-d6daf3de1be0/performance/result.json) · [静态](../../../tmp/s07-evidence/s07-static-3b5e9fe249af/regression.json)
- 前端 `7b86b724` 从 Git 提交解包后通过 96 项单测、类型检查、lint、F 和 real 构建、15 项定向 Chromium。正式实采实例所用的 201 个静态文件逐个与该提交的 real 构建一致，产物摘要 `634a9d92b80111a059624316b0d187e0043e4c781c24f80e63fd680207f201b2`。[提交回归](../../../tmp/r0810-release-5QUsXZSg/frontend-7b86b72/result.json) · [产物比对](../../../tmp/r0810-release-5QUsXZSg/frontend-live-build-match.json)
- 后端业务提交 `ae11bd76`。百万观测 F、5 个认证会话，明细、续页、30 天比较和统计四项热 P95 为 465、713、762、1391 ms，各 50/50 正确，均在 1000、1000、2000、2000 ms 预算内。对比起点 `6b76c80f`，141 个移除或更名的测试函数逐名能定位处置说明。[性能](../../../tmp/s07-evidence/s07-b-63e0ea73a282/performance/result.json) · [版本和清理](../../../tmp/s07-evidence/s07-b-63e0ea73a282/V01/result.json) · [测试处置索引](evidence/legacy-control-tests.md)

- 后端 `ae11bd76` 的独立 PostgreSQL 全仓 745/745 通过，失败及跳过均为零。静态验证通过。同期 Compose 的 738 项通过、7 项需宿主执行。运行结束时核验脚本已修改，整次 Compose 返回 `a_regression_source_drift`，计 **FAIL**。固定在 `fa3a5c00` 后复测 **PASS**。标准镜像内 738 项通过，7 项卷测试须宿主 socket 隔离。两套的 745 个测试 ID 完全相同，七项均已由该提交的宿主全仓实跑通过。Compose 容器、网络与卷均已回收。[全仓与静态](../../../tmp/r0810-release-5QUsXZSg/backend-ae11bd7/result.json) · [Compose 原收据](../../../tmp/s07-evidence/s07a-7d026a71584a/regression.json)
- 北京 20:00 首窗两次自然出站均成功。首版 SQL 对账计 **FAIL**。用混合质量 F/I 在隔离库重现，城市指定时次的七个指标位仅返回有效读数，站点详情按序列选截至时刻的最近有效值。修正核验器后，两套 PG、Session、Chromium 复验均 **PASS**。每套核对两窗累计城市 14 条、五站 70 条全质量历史，覆盖缺测、删失方向与界限、较早时刻的有效值。真实窗口的原库存复验见本节首段。[首窗原失败](../../../tmp/r0810-release-5QUsXZSg/beijing-first-projection.json) · [混合质量原反例](../../../tmp/s07-evidence/s07-b-0f035f5b746a/result.json) · [首次复验](../../../tmp/s07-evidence/s07-b-ecf039a1e20e/result.json) · [代表站浏览器复验](../../../tmp/s07-evidence/s07-b-bfac1acafb19/result.json)

- **深圳 D、UCI H 的当前双仓页面复验。** 后端 `fa3a5c00` 和前端 `7b86b724` 的 real 构建在隔离 PG 重跑。深圳首次输入仅有两日，四行断言 **FAIL**。按实际两日核对通过，随后用已知指纹的完整输入核到四日和缺日。UCI H 的 1,152 个键、48 个 PM₂.₅ 配对、图表与三页明细核对 **PASS**。四次运行均已清理。见[随仓汇总及四份原始指纹](evidence/business-receipts.md#深圳-d-与-uci-h)。

交付文档提交的本机复测结果写到 `tmp/r0810-release-5QUsXZSg/delivery-head/result.json`。其中 `head`、`tree` 对应实际运行的 Git 提交和树，`checks` 给出每项退出码、运行号及原始日志摘要。业务冻结版 `fa3a5c00` 的具体计数和时延单独保留在本节及[随仓汇总](evidence/business-receipts.md)。

在仓库根目录可用以下命令复验后端。第一条在专用 PostgreSQL 中运行现行 `tests`。将收据中的运行号交给 `--reconcile` 可逐项核对覆盖。性能命令使用独立 PostgreSQL、百万行自编数据和五个认证会话。

```sh
.venv/bin/python -B scripts/verify_s06.py pytest
.venv/bin/python -B scripts/verify_s07_regression.py --reconcile "$S06_RUN_ID"
.venv/bin/python -B scripts/verify_s07_host.py performance
```

## 此前版本与修复过程

**候选前端浏览器复验（12 月 4 日）**。四套 15 个用例包括全国、城市 C/T 与 D 入口、来源说明和站点页。首次 9 PASS / 6 FAIL。六个 F 站点用例均停在会话检查，Playwright 的预览指向工作区旧 `dist`，本轮 F 和 real 构建分别写在独立目录。指定 `PLAYWRIGHT_F_DEV=1` 后同组 15/15 通过。正式静态包随前端提交复验。[首次运行](../../../tmp/r0810-release-5QUsXZSg/ui-final/browser.log) · [F dev 复验](../../../tmp/r0810-release-5QUsXZSg/ui-final/browser-f-dev.log)


第 09 阶段可直接查阅随仓保存的[业务收据、范围及原始指纹](evidence/business-receipts.md)。[深圳日报城市入口](evidence/shenzhen-d-city-entry.md)记录同名异源城市及四日报告的正式页面复验。下列较早检查的结论保留其当时的代码状态。

## 业务提交 `04cd4d42` / 前端 `52a294ca`

- **PASS，版本与静态检查**：后端 `04cd4d426b41f3a4b26ff3e0cb70f675aa69fb65`、前端 `52a294ca5b2c153b182abca18ea99d5ca4244c16`，均为本地提交。后端 [Ruff、格式、mypy、离线锁和 Git 检查](../../../tmp/s07-evidence/s07-static-5c14a6a9b266/regression.json)通过。前端在该 HEAD 重跑 [96/96 单测](../../../tmp/r0810-release-5QUsXZSg/frontend-unit.log)、[类型检查](../../../tmp/r0810-release-5QUsXZSg/frontend-type.log)、[lint](../../../tmp/r0810-release-5QUsXZSg/frontend-lint.log)、[real 构建](../../../tmp/r0810-release-5QUsXZSg/frontend-build.log)。图表包 505.01 kB 的构建提示仍在。OpenAPI、共享契约和产品决策书逐字节相同。
- **PASS，业务提交全仓回归**。`verify_s06.py pytest` 在独立 PostgreSQL 16.16 上运行 `tests` 的全部 726 项，726 通过，0 失败，0 跳过。`--reconcile s06-28458f8e9c69` 核对单份明细、隔离和回收。只读源码快照为 `8305619ae35b8cc90dccd61c66e1fad50025d80d28f658b2b1781036e77135f0`。运行期间工作树的出口验证工具改了镜像构建等待时间，这份收据对应 `04cd4d42`。[逐项结果](../../../tmp/s06-evidence/s06-28458f8e9c69/pytest.json) · [核对结果](../../../tmp/r0810-release-5QUsXZSg/regression-04cd4d42.json)
- **FAIL，标准镜像首次复测**。固定 Python 镜像的元数据和内容解析分别耗时 124.5、124.0 秒，验证工具在 240 秒结束构建。修正只对 `compose build migrate` 使用同仓既有的 720 秒预算，采集请求、私有出口和运行检查的时限不变。[BuildKit 记录](../../../tmp/r0810-release-5QUsXZSg/standard-build-original.log)
- **PASS，标准镜像和私有出口复测**。标准 Dockerfile 在 4 分 13 秒内完成。`egressf5ef3e6c1359b` 的专用 Worker 经 TLS 1.3 访问私有测试源。错误 SNI、端口、明文和测试 CA 的反例均通过。网关停止及 NXDOMAIN 时通路关闭，恢复 `off` 后原测试 PG/Redis 可用，项目已回收，真实站点请求数为 0。[构建](../../../tmp/r0810-release-5QUsXZSg/standard-build-fixed.log) · [完整出口检查](../../../tmp/r0810-release-5QUsXZSg/standard-egress-recheck.log)

## 归档复核与现行候选

- **候选全仓与修复**：隔离 PG 快照 `321dd532` [722 PASS / 2 FAIL / 0 跳过](../../../tmp/s06-evidence/s06-b9f7493281cb/pytest.json)。一个自编迁站记录未注明新站址来源，另一个 9,999 行 CSV 前置查询超时。显式指明该迁站用例的来源，并合入下面的按修订查回执后，[原失败及 A10 反例 3/3](../../../tmp/s06-evidence/s06-18d2b2cdebca/pytest.json)。A01 替换当前资料、原批署名、混合窗口和贡献冲突均通过[回环 F 全链复验](../../../tmp/s07-evidence/s07-b-eecc3daf76c3/V01/result.json)，未对真实站点发出请求。
- **PASS，性能修复定向**：按已选修订查询唯一贡献；事务提交或回滚即清除临时结果。百万 F、五认证会话，R1/R2/R3/R4 热 P95 为 **514/780/869/1561 ms**，每形状 50/50 正确，零错误。[四形状原始收据](../../../tmp/s07-evidence/s07-b-d96c70b13ca9/V01/) · [相邻 PG 136 项](../../../tmp/s06-evidence/s06-d3f2106f9f3c/pytest.json) · [事务清理 2 项](../../../tmp/s06-evidence/s06-6c018b34c220/pytest.json)。最终提交须单独验证。
- **PASS，前端最终文档 `52a294ca`**：更正共享基线中一处旧版自称现行，并注明 Phase 02 的许可控制不再生效。机器规格未变，两仓 `CONTRACT_BASELINE.md` 摘要 `0b930c5ff692eaa025545c77ac07dc2b8975410bfec58bffa75e419aa1b483db`，`PRODUCT_DECISIONS.md` 摘要 `ecf736b99e4f556fd8cfcb5980954d9fa5e1fc54e2dc70baf78b37cc31c734b6`。

- **PASS，最近读路径**：隔离 PG 首次 [67/68](../../../tmp/s06-evidence/s06-00dd019b15aa/pytest.json)，失败发生于测试夹具把 UTC 当作 A04 的来源时区；校正为 `Asia/Shanghai` 后 [68/68](../../../tmp/s06-evidence/s06-c913bec028d5/pytest.json)。站址和站码均有来源时才可精确读；目录未核、当前指针移除、北京旧批、A01 失效不连带深圳 D 均有定向回归。
- **PASS，迁移格式定稿**：[原盘点形态](../../../tmp/r0810-format-recheck-xah5at4f/inventory.json)、[原设计末端](../../../tmp/r0810-format-recheck-xah5at4f/original.json)、[退役前](../../../tmp/r0810-format-recheck-xah5at4f/pre-retirement.json)、[实备实还原与重新登录](../../../tmp/r0810-format-recheck-xah5at4f/restore.json)，以及[隔离库 Django 检查与无待生成迁移](../../../tmp/r0810-django-check-ciy12zq5/result.json)。五个临时实例均已回收，标准卷未启动。
- **PASS，前端 `273658f3`**：OpenAPI（51 路径、68 操作；SHA-256 `ef77731310d9f82c16fbe925b5d768ea7b127c22a14021ae1183c42805d2afef`）与共享契约（`b3c7e7868a5c882375faeed9670744e2adc1d5962d9734f41845e072709f7052`）双仓对应副本字节相同。96/96 单测、类型、lint、构建 real 包、后端 OpenAPI 校验均通过。Vite 对 505 kB 未压缩图表包有大小提示；构建不是浏览器验收。
- **采集出口**：`limited` 及一次性 Compose 入口已退役，默认 `off`。[隔离 PG 38/38](../../../tmp/s06-evidence/s06-b3e2b3b1c589/pytest.json)；本机诊断镜像实测专用 Worker 固定端点、TLS 和出口失效关闭。**FAIL**：标准 Compose 镜像构建在 240 秒超时，不能以诊断镜像的运行结果签收该构建或连接真实站点。

- **PASS，`0028`**：[原盘点库形](../../../tmp/r0810-0028-inventory.json)、[S08 原末端](../../../tmp/r0810-0028-original.json)、[退役前](../../../tmp/r0810-0028-pre-retirement.json)、[本机还原](../../../tmp/r0810-0028-restore.json)。[独立 L2](evidence/archive-upgrade-followup.md)另验七张历史表 28 个语句和旧签名票；[冻结 S05→当前](../../../tmp/s06-evidence/s06-4111fe4d1ee5/upgrade.json)、[冻结 S07→当前](../../../tmp/s06-evidence/s06-f2a57aa23918/upgrade.json)分别核对旧会话、个人资源、任务和新旧读写边界。均为隔离 PG 自编数据。
- **FAIL，最终提交前的全仓**：快照 `307b0550` 为 [712 通过 / 8 失败 / 0 跳过](../../../tmp/s06-evidence/s06-8998a873d63a/pytest.json)。来源版本切换修复后的 [19 通过 / 2 失败](../../../tmp/s06-evidence/s06-7b1beb0d31ed/pytest.json) 所余是将不可用研究误当为出错的两条断言。现行聚合不返回来源样本的任何观测、署名或覆盖；定向 [32 项通过](../../../tmp/s06-evidence/s06-e87b258bc7f0/pytest.json)，含七个原失败所在文件及深圳 D 不受已失效的 A01 牵连。不是最终全仓。
- **FAIL，百万行 F、五认证会话，修复前快照**：[R1](../../../tmp/s07-evidence/s07-b-0dd8757eedd6/performance/1-R1.json) 24 小时明细 P95 4073 ms 和 [R2](../../../tmp/s07-evidence/s07-b-0dd8757eedd6/performance/2-R2.json) 续页 4125 ms，均 50/50 正确，预算 1000 ms；[R3](../../../tmp/s07-evidence/s07-b-0dd8757eedd6/performance/3-R3.json) 30 天比较 P95 20019 ms、44/50 正确，预算 2000 ms。全国地图是独立工作负载，不引用这组时间。
- **PASS，R1/R2 定向**：相同百万行 F 和五认证会话，修复后 [R1](../../../tmp/s07-evidence/s07-b-29bda5c21788/V01/http-R1.json) P95 490 ms、[R2](../../../tmp/s07-evidence/s07-b-29bda5c21788/V01/http-R2.json) 743 ms，各 50/50 正确、零错误。两项不代表全部四个查询形状，也不等同最终提交结果。

## 隔离迁移与运行时（2026-12-04）

| 范围 | 结论 | 证据 |
|---|---|---|
| 空库、`6395e394` 标准卷旧结构、`6b76c80` 末端前向升级 | PASS · PostgreSQL 16.16。两条 F 升级路径逐列核对原数据、七条修订血缘和暂存归属。原行的新增资料引用为空，重复运行计划为空 | [迁移收据](evidence/migration-rehearsal.json) |
| 残留排期与已投递旧消息 | PASS · 停用 `observations.dispose` 的持久排期。真实 Redis 与 Worker 丢弃旧消息，随后在同队列处理票据到期任务 | [Worker 收据](evidence/worker-isolation.json) |
| 来源归属、暂存、启动 | PASS · 22 项定向 PG 测试，覆盖获取后切换资料版本、暂存提前失去留存依据、单个文件清理失败。19 项宿主启动检查通过，到期的旧处置记录保留 | [运行收据](evidence/source-and-startup-tests.json) |
| 正式原卷升级 | NOT RUN | 标准卷离线保全；真实 L 的自然调度与回收另见下方双窗收据。 |

## 原测试变更

对照 `6b76c80f` 与现行 `tests/`，从 Python AST 核对 141 个移除或更名的测试函数。各旧函数名均可在本目录定位。制度断言和对应保护见[逐项处置](evidence/legacy-control-tests.md)、[研究](evidence/research-test-changes.md)、[目录](evidence/catalog-tests.md)及[入库](evidence/fixture-write-test-changes.md)。

| 既有断言 | 处理与依据 |
|---|---|
| `test_observation_disposition` 中登记变更会自动安排清扫的断言 | V4 已停用普通 Worker 的旧处置任务。保留显式清理的数据口径断言，改验运行时没有自动排期。 |
| `test_old_stage_registration_cannot_read_stream_after_disposition_and_regrant` | 仍需验证登记后跨越留存边界，输入流不能被读取。将同步点由已废止的处置排期移至暂存记录提交。 |
| `s07_startup_checks` 中 `s02_dispose_due_failure` | 启动器已移除该命令。改为验证启动后到期旧任务保持待处理，保留对 `s03_reconcile_due` 失败和队列配置错误的真实注入。 |

## 真实端点与外部适用范围（2026-12-04，自然调度前的结构核对）

中国环境监测总站[法律声明](https://www.cnemc.cn/flsm/)第二项涉及个人使用、数据库和第三方内容，第三项约束镜像，第五项要求保持服务正常。官方[发布说明](https://air.cnemc.cn:18007/About/Index)给出小时发布节律与标准。已核资料尚未明确全国小时整包持续获取、跨时留存和校内展示的适用范围。可向总站公开的 `webmaster@cnemc.cn` 核实这三个具体用途。

| 产品或目录 | 本次直接 HTTPS 观察 | 已实测边界 |
|---|---|---|
| A01 · 全国 L | 05:38:41 UTC 返回 338 行、338 城码和同一发布时标，含 `CityCode/Area/TimePoint/AQI`。05:48:24 UTC 对 338 个身份独立核对地理资料 | 内存读取。真实 PG 入库、自然时次和页面对账 NOT RUN |
| A03 · 北京 C | 05:43:28 UTC 返回匹配的 `110000`、时标及七个指标键 | 内存结构核对。既有北京一次精确读沿原批次范围 |
| A11/A12 · 目录 | A11 返回 34 条，使用河北 A11 `Id` 调 A12 返回 13 个唯一城码 | 河北目录，覆盖及坐标各自核实 |
| A07 · 全国站点 S | 官方站点脚本仍调用相同固定端点 | 本次实库 NOT RUN |

## A01 空目录与来源对账（2026-12-04）

| 范围 | 结论与收据 |
|---|---|
| 初次 F 手动投递，实名 Session、Redis、Worker、PG | PASS。两次来源请求、两 Run、三个有效观测、重复投递额外抓取 0。首包同码异名第 3/4 行及非对象第 5 行有质量记录。两页与 SQL 一致，逐时 1/2、缺槽、1/1，应报名册未知。[收据](../../../tmp/s07-evidence/s07-b-892d907eacf9/V01/result.json) |
| 过渡回归 | 初轮 40 PASS / 1 FAIL。原 `test_split_manifests_sharing_validation_ceiling_cannot_reallocate_spent_shares` 用 A01 作为第三个旧式配额产品。A01 已退役该 manifest 语义，改用仍属旧分支的按城站点产品，保留原配额跨登记和标签变更断言。A01 的旧 manifest 单独明确拒绝。[初轮结果](../../../tmp/s06-evidence/s06-c71821cbced2/pytest.json) |
| 全国地理资料 | 单包内存核对 338 个唯一源城码。317 个与行政码及全称直接一致，20 个有同省对应，五家渠另有已核驻地点。340 个可供比对的代表点，21 条显式绑定。来源含 Natural Earth 和 GeoNames，坐标系 CRS84。正式统计待真实入库。[来源与署名](../../../backend/observations/data/city_places_2026_12_04.json) |
| 修复后定向 PG 与可交付资产 | PASS。42 项覆盖地图时期、快照分页、逐时、线协议、历史配额产品及批次水位。A01 另两项验证来源或范围不符的登记及出站被拒、早期 GeoNames 与直接点不会跨期出现。[定向 PG](../../../tmp/s06-evidence/s06-4acf05b3a01c/pytest.json) · [来源和时态](../../../tmp/s06-evidence/s06-987823bd38a2/pytest.json) |
| F 数据库到 API 与清扫隔离 | PASS。两个快照的列表、精确读和目录与直接 SQL 一致，首槽 2 城、1 定位、1 未定位、0 截断。旧 C 同源处置实际完成，3 个 A01 键、回执、归属、21 条质量记录与 Run 保全。[复验收据](../../../tmp/s07-evidence/s07-b-1c8d4351dc0b/V01/result.json) |
| 单 Beat 与管理入口 | PASS。墙钟 06:37 UTC，单 Beat、Redis、Worker、PG 由启用的计划自然触发一次 F 采集，1 个 Run、1 次来源请求。管理 Session 可排期、复查收据和查账，普通用户的隔离通过。59 项 PG 控制面检查通过。[运行](../../../tmp/s07-evidence/s07-b-769bdece6937/V01/result.json) · [回归](../../../tmp/s06-evidence/s06-5c33f584eeeb/pytest.json) |
| 前端 M01 | PASS。正式客户端使用 `points-v1`、400 点、同源底图和逐时真实分母。95 项单测、43 项定向浏览器回归、类型、lint 及双模式构建通过。浏览器输入为受控响应。前端提交 `6c48fa6183bf9799cad33e8bab977200bf8a6346`。 |

## 已取得的补充真数据

- **H PASS**。在本轮隔离 PG、Redis、Worker 中，UCI 501 原包两站、两个 48 小时窗、六污染物合计 1,152 个键和贡献回执，与 CSV 对账。CO 配对为 47/48、44/48。此轮发现、比较与统计使用历史 UseGrant 路径。[H 收据](../../../tmp/r0810-hd-MTuu8x/h-result.json)
- **D PASS**。深圳官方预览 2026-11-29 至 12-02 四个全市报告日的 AQI、源等级及日窗与 PG、Session 一致。标准保留 unknown，12-03 精确读零行。本次回执记录切换前写、读，零 UseGrant 切换另验。[D 收据](../../../tmp/r0810-hd-MTuu8x/d-result.json) · [来源核对](../../../tmp/r0810-hd-MTuu8x/source-check.json)

## 来源切换后的验证（2026-12-04）

| 范围 | 数据、结果与收据 |
|---|---|
| A01 来源归属 | PASS · F Worker、Redis 和 PG 复现同窗两个 Run。只公开可读 Run 的新鲜度，原始回执在同产品或跨产品有歧义时退出读模型，重复送达保留最初署名。[F 收据](../../../tmp/s07-evidence/s07-b-e8e430dba4e7/V01/result.json) |
| 本机有限事实取样 | 本轮资料记录 2026-12-04 北京时间 15:00、16:00 两个时次，局限于城市身份、发布时刻、AQI 和本地认证核对。这里的时次与回收时间是本次研究的选择，未据此推断总站规定机器配额或授予长期存储与发布许可。3 项 PG 检查 PASS，真实入库单列。[边界收据](../../../tmp/s06-evidence/s06-0a873db28150/pytest.json) |
| 深圳 D | PASS · 仅具历史导入权限的操作员在零 UseGrant 库导入，2026-11-29 至 12-02 四日与 SQL、认证精确读一致，12-03 空。相同输入重放保留原始批次，无资料的旧批仍受原边界约束。[D 收据](../../../tmp/s07-evidence/s07-b-51e500826acf/V01/result.json) |
| CNEMC 站点目录 | PASS · A07 以源城码和站码建档，A04 以所选城市核对 `Area`。隔离 F Worker 两个端点各两项，E 未知，此轮有六条旧 F 准入记录。[站点收据](../../../tmp/s07-evidence/s07-b-2e5597afcd58/V01/station-chain.json) · [实源结构核对](evidence/cnemc-source-scope.md) |
| UCI H 正式页面 | PASS · 旧库有 103 条 UseGrant，正式页面从空白选择器进入双站比较，48 组 PM2.5、图和三页表与 SQL 对账。零授权预跑已完成导入，发现与分析尚需复验。[旧库页面](../../../tmp/r0810-page-smoke/manual-station-city-baseline.json) · [零授权预跑](../../../tmp/r0810-page-smoke/manual-station-city-zero-preintegration.json) |
| H 研究实现的相邻回归 | PASS · 79 项 PG 测试覆盖研究选择、统计、个人保存资源、精确观测和站点。实包与页面单列。[回归收据](../../../tmp/s06-evidence/s06-af1876bdb26d/pytest.json) |
| UCI H 零 UseGrant | PASS · 全新 PG、Redis、Worker 首次导入成功，重放 duplicate。1,152 个键与源 CSV 一一相符。12 组比较及明细通过；CO 两窗有效配对分别 47/48、44/48。默认 PG 统计信息、未预热，首次比较 153 ms；180 次请求最长 261 ms。[接口收据](../../../tmp/s06-evidence/s06-95e8dd7f3d2d/V01/uci-history.json) · [SQL 诊断](../../../tmp/s06-evidence/s06-f35ca4508941/V01/uci-history.json) |
| UCI H 零 UseGrant 正式页面 | PASS · 空白表单选择 H、Beijing、Aotizhongxin、Changping 与 PM2.5 后首次一个 POST 返回 200（约 338 ms），图表和三页 48 个逐时差值与 SQL 一致。真实会话及 CSRF、no-store、同源与资源清理均有收据。此项不含保存/导出或 09 全站联调。[页面收据](../../../tmp/r0810-page-smoke/manual-station-city-zero-final.json) |
| A03/A04/A05/A07 零 UseGrant | PASS · 仅 F。实际 Worker/Redis/PG 分别接受 A03 2 项、A04 2 项、A05 4 项、A07 2 项，核对源行质量和站址期。[收据](../../../tmp/s07-evidence/s07-b-85a9040aee01/V01/station-chain.json) |
| 真实 A01 第一自然时次 | PASS · 北京时间 2026-12-04 15:00，338 个已到报城市、338 条可追溯 AQI、原始字段 0。映射 338、未定位 0、截断 0；正式列表 4 页、地图点选与 24 槽图同 SQL。优良/可比为 232/338，前一缺槽分母 0、比例 null。只核此时次，不证明长期留存或两窗均通过。[存量复核收据](../../../tmp/s07-evidence/s07-b-f1cbfb78e3d5/first-slot-stored-recheck.json) |
| 北京旧批精确读 | PASS · 仅 F 反例。15 项 PG 测试含原 Run、同城同时错误 Run、抓取时间错配、无回执及多原始贡献；重复送达不改原归属。匿名不能读，具名精确读仅规范化值；普通目录、研究、CSV 均不开放。未触碰标准卷。[PG 收据](../../../tmp/s06-evidence/s06-49a972358255/pytest.json) |
| UCI H 保存、跨账号及下载 | PASS · 零 UseGrant 实包，96 行明细及 6 行汇总逐项与归档、署名、方法和版本对账。重复下载字节与票据 SHA-256 一致。另一个账号不可取本人资源，缺 CSRF 的写请求拒绝。注入竞争回执令旧票返回 409，新的 CO 有效配对从 44/48 变为 43/48；不作实源错误解释。[两账号收据](../../../tmp/s06-evidence/s06-4d009c3748c2/V01/uci-history.json) |
| 深圳 D 正式查询页 | PASS · `M06` 从目录的精确条件进入后，四个源地方报告日、AQI、源描述、署名和缺日与 SQL/Session 对账，浏览器异地时区未改日。不能代替从空表单选择或 M02 的 C/T 消费。[正式页面](../../../tmp/r0810-page-smoke/shenzhen-d-final-r4.json) |
| A01 操作、有效数与临时边界 | PASS · F 隔离：纯 A01 台账 V 与全国同用唯一贡献、限制手动登记及发现，18 项 PG 与 Worker/认证 HTTP 通过。[PG](../../../tmp/s06-evidence/s06-b288bb954896/pytest.json) · [Worker](../../../tmp/s07-evidence/s07-b-cb519158d9b4/V01/result.json)。普通实例拒绝有限卡，监督实例的库标记、数据库时钟截止、撤销标记分别受测；17 项 PG 和有数据的隔离探针通过。[PG](../../../tmp/s06-evidence/s06-01b761c25226/pytest.json) · [监督探针](../../../tmp/s07-evidence/s07-b-c2d878136291/result.json)。并非真实双窗收据；独立 L2 在途。 |
| 旧控制面退出 API / 宿主 | PASS · 已移除六条撤权、处置、备份签认及恢复路径和窗口旧链接。取代 33/34 的失败收据：49/49 项操作、账号、回执、审计和实际 URL/OpenAPI 一致性通过。[PG](../../../tmp/s06-evidence/s06-64bf2c5ef4e4/pytest.json)。`s07-b-f8dc8d085352` 因旧快照枚举包含工作树已删除命令，在启动前失败。修复工作树文件清单后 13 项打包检查和 [实际宿主启动](../../../tmp/s07-evidence/s07-b-955492f1827b/V02/startup.json) 通过，旧签认参数被拒；不代表所有活动业务已摆脱 UseGrant。 |
| 本机备份／隔离恢复 | PASS · 仅限已核对的自编 F，同一 PG 快照内判定可复制并导出。实还原 2 个用户、1 个完整观测血缘、1 组作业账本及 1 条质量记录，不复制活动 Session。并发插入不进入快照，混有未核批、临时 L、北京旧批、未知表的库在生成归档前被拒绝。旧卷未读写，H 整库未验。[演练](../../../tmp/r0810-local-backup-probe-20261204.json) |
| 深圳地方 D：从空白查询页选报表 | PASS · 零 UseGrant 的正式 M06；四个报告日与源/SQL/API 对齐，缺日不残留旧行。在洛杉矶浏览器时区源地方日不移位。C/T 端点拒绝 D。[正式页面](../../../tmp/r0810-page-smoke/shenzhen-d-manual-diagnostic.json) |
| S01 固定自编样本 | PASS · 空批准表的实 Worker、单 Beat、Redis、PG、认证精确读；拒绝无权限、失活、错误键，验证去重、事务回滚、故障恢复及保卷。替代 seed 后的新库无批准，旧库三行/Run/用户/观测完整行保全。39 项 S01 pytest 及 lint/type/migration 检查。[运行结果](../../../tmp/s01-evidence/s01vc0d5e2a4ae01/result.json) · [各检查](../../../tmp/s01-evidence/s01vc0d5e2a4ae01/checks.json)。原 S01 “撤 F 处理/保留批准”断言分别换为撤具名操作者权限、账号失活及失败不得写入；原 S02 的 S01 跨域断言改为固定 F 操作权限不能授予另一数据域。 |
| 规范化管理员证据页及相邻回归 | PASS · F 在隔离 PG 中重建新日报 102 行的关系；稳定两页、跨产品竞争回执、错误批次问题、普通账号、失效来源与历史北京审阅拒绝均通过。本次为自编值，不是新抓取的日报或真实北京旧批。[24/24](../../../tmp/s06-evidence/s06-760c027873a5/pytest.json) |
| A01 监督边界复核 | PASS · 03 已在同一 REPEATABLE READ 事务内复验旧 QuerySet 的撤销、断开和注入的截止；06、07、08 定向复核通过。[03 终次](evidence/a01-sample-lock-review.md) · [06–08](evidence/a01-boundary-recheck.md)。不能把修复后 F 监督能力算为在途旧实例的保障。 |
| 两次真实自然调度与 M01 | PASS · 同一个 Beat、Worker、Redis、PG，分别于 07:44:03 和 08:44:03 UTC 出站，每窗 1 次、1 投递、Run 均 `finished/responded`。两窗各 338 个 AQI 键、338 个有来源的贡献，原始字段 0。4 页列表、338 点、24 槽正式页面与 SQL/认证 API 一致；北京时间 15:00 优良/可比 232/338，16:00 为 233/338，14:00 分母 0、比例 null。两窗未定位和截断均为 0，独立应报名册未知。原运行器保留第一窗页面超时的整体 FAIL，不改写；首窗存量复验 PASS，第二窗直接 PASS。[原收据](../../../tmp/s07-evidence/s07-b-f1cbfb78e3d5/result.json) · [首窗](../../../tmp/s07-evidence/s07-b-f1cbfb78e3d5/first-slot-stored-recheck.json) |
| 有限样本回收 | PASS · 08:44:36 UTC 独立检查本次实例进程、端口、Docker 资源、私有浏览器目录全部清退；仅保留不含观测行的验证计数。旧实例不是新版监督启动，未生成名为 `supervised-cleanup.json` 的回执；不以其他实例替代。[实际回收](../../../tmp/s07-evidence/s07-b-f1cbfb78e3d5/cleanup-recheck.json) |
| 空库初始化及隔离迁移修复 | PASS · 36 项真实 PG，包含两次初始化仅一个 L 产品、无作业/批准/来源版本/观测，认证空列表及两个逐时空槽。初轮在测试清理时发现历史备份 FK 仍牵住活动表，旧辅助路径引用退役模块；两处修复后复测。[初验](../../../tmp/s06-evidence/s06-d8b93a6f5747/pytest.json) · [复验](../../../tmp/s06-evidence/s06-c5f76e0b68a3/pytest.json) |
| 本地备份控制面与历史表 | PASS · 四张历史表保留且退出活动 ORM，两条隔离迁移路径对账十五张非空表，历史意图保留原会话键，活动会话可清除。同快照 pg_dump/pg_restore 保留用户、任务、观测和质量，拒绝旧备份记录及未核批。[原结构](../../../tmp/r0810-backup-retirement-original-20261204.json) · [当前结构](../../../tmp/r0810-backup-retirement-current-20261204.json) · [实还原](../../../tmp/r0810-local-backup-post-retirement-20261204.json) |
| M02 的 C 历史降级 | PASS · 自编 F 结构经正式后端/Session/页面，C 两个值（含零）、22 空槽；不取不同标准的值。T 恢复后 C 请求为零。真实 CNEMC C/S 定时积累和展示 NOT RUN。[隔离实库页面](../../../tmp/r0810-page-smoke/c-history-final.json) |

| 备份退役四项复核 | PASS · RET-L2-01 至 04 独立通过。隔离真 PG 保全原 `0010/0008` 形态的七组观测和在途 Run。恢复后两个账户重新登录，各自只能读自己的收藏，旧会话拒绝。四种 F 探针及未覆盖范围见[独立复核](evidence/retirement-l2-followup.md)。 |
| 读路径切换及零批准 S03 | 初验 23/38。全国首页、认证空库、原始贡献、归属、北京旧批、精确/窗口、锁与游标等经修复后 36/36；S07 状态组另行迁移。S03 认证操作、实 Worker 和 Redis/PG 以固定作业及贡献凭据读出真零，暂停后保护生效。[初验](../../../tmp/s06-evidence/s06-453aa5af518f/pytest.json) · [定向复验](../../../tmp/s06-evidence/s06-71dfbee7cece/pytest.json) · [S03 收据](../../../tmp/s06-evidence/s06-04d145d80da2/runtime.json) |
| S07 与冷启动 | PASS · S07 目录、坐标和来源状态 7/7。独立 Compose 执行全新迁移、重复初始化、匿名拒绝、登录空列表与两空槽，作业数保持零。[S07](../../../tmp/s06-evidence/s06-e55fe737679e/pytest.json) · [Compose](../../../tmp/s01-evidence/s01v56d212c76dc7/checks.json) |
| 首次全仓隔离回归 | FAIL · 快照 `d515c6b0`，643 PASS / 125 FAIL。隔离网络与资源回收通过。全国、收藏、管理回执和旧制度测试的失败正在按原用例迁移及复验。[逐项结果](../../../tmp/s06-evidence/s06-a3b6e4335222/pytest.json) |
| 治理、目录、研究、收藏及用户合同 | PASS · 工作树上的 PG 定向结果：[治理与血缘 117 项](../../../tmp/s06-evidence/s06-3fcdc6d97795/pytest.json)、[研究侧更换制度断言](evidence/research-test-changes.md)、[用户 HTTP 和私有资源 29 项](../../../tmp/s06-evidence/s06-44ddc455d472/pytest.json)、[全国与目录 63 项](../../../tmp/s06-evidence/s06-cb5c6d24b7ff/pytest.json)。9 组宿主 HTTP/SQL 检查含 187 条 UCI CO。[收据](../../../tmp/s05-evidence/s05-ceb9560d0d/s04-host-checks.json)。相同 S04 Compose 缓存镜像缺 `whitenoise`，该运行 FAIL，不计为容器通过。 |
| 归档后升级、Worker 和实际还原 | PASS · `0026` 的 [旧库形态](../../../tmp/r0810-inventory-use-archive.json)、[原设计末端](../../../tmp/r0810-original-use-archive.json)、[退役前](../../../tmp/r0810-pre-retirement-use-archive.json)。S05 旧会话 HTTP 200、管理操作 403。[S05→当前](../../../tmp/s06-evidence/s06-6de1239545f7/upgrade.json) · [S06→当前](../../../tmp/s06-evidence/s06-ba42ab45e92b/upgrade.json)。恢复器曾错误截断只读归档，修复后[实际还原](../../../tmp/r0810-restore-use-archive.json)。过期清理最初[误将失败任务当作成功心跳](../../../tmp/s06-evidence/s06-9b4ff31f08e5/runtime.json)；[实际 Worker 复验](../../../tmp/s06-evidence/s06-c76bccf4e0c3/runtime.json)覆盖持锁文件、unlink 后 PG 回滚、二次清理和独立文件。 |
