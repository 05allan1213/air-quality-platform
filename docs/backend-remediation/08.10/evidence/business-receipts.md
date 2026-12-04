# 可随仓移交的业务验证收据

以下计数、时间、构建指纹和原始收据 SHA-256 于 2026 年 12 月 4 日从隔离运行结果核对。可在第 09 阶段直接阅读本页。持有原收据的操作者可用 `sha256sum` 复查文件完整性。

## CNEMC 全国 L

`s07-b-f1cbfb78e3d5` 使用单个 Beat、Redis、Worker 和临时 PostgreSQL。Beat 在两个预定时刻前启动，同一发布者共执行 920 次扫描。北京时间 15:00、16:00 的两个时次各出站一次，两次 Run 均为 `scheduled/finished/responded`，各投递一次。匿名读取返回 403。

| 源时次（北京时间） | 贡献回执 / AQI 键 | 已到 / 地图点 / 未定位 / 截断 | 正式列表页 / 图表槽 | 优良 / 可比 |
|---|---:|---:|---:|---:|
| 15:00 | 338 / 338 | 338 / 338 / 0 / 0 | 4 / 24 | 232 / 338 |
| 16:00 | 338 / 338 | 338 / 338 / 0 / 0 | 4 / 24 | 233 / 338 |

数据库按源时刻与同批次独立统计，登录 API 和 Chromium 逐页核对列表、点选、图表与缺槽。14:00 可比分母为零，比例为 `null`。首窗初次页面超时，整次原收据记 **FAIL**。07:49 UTC 对同一库存复核首窗 **PASS**，第二窗直接 **PASS**。08:44:36 UTC 清点该实例的容器、卷、网络、进程、监听和浏览器目录，残留均为零。后端取样发生在 `fe0752e0041330423e84874385bfeacaebc29255` 后工作树，前端 M01 实现可定位到 `6c48fa6183bf9799cad33e8bab977200bf8a6346`。该历史运行仅保留汇总，缺少两个时次的逐文件代码指纹。

## 北京 C/S 两个自然时次

2026 年 12 月 4 日的同一北京实例 `s07-b-3ae976dcc252` 由一个 Beat 经 Redis 投递四项计划任务。A03 以 `110000` 识别北京，A04 以北京市与源站码定位当期站址。四个窗口、四个 Run 均为 `scheduled/finished/responded`，各投递一次。下表列独立时次，时间列均为北京时间。

| 源时次 | A03 抓取 / 城市键 | A04 抓取 / 站点键 | 当期站数 | C 有效 | S 有效 / 缺测 |
|---|---|---|---:|---:|---:|
| 20:00 | 20:44:02 / 7 | 20:46:01 / 161 | 23 | 7 | 154 / 7 |
| 21:00 | 21:44:04 / 7 | 21:46:04 / 161 | 23 | 7 | 154 / 7 |

- **库存对账 PASS。** 两窗累计 14 个城市键、322 个站点键。直接 SQL 从当前修订追到 336 条唯一贡献回执、批次、来源版本与调度窗口。归档的 UseGrant 行数为零。原始值、原始单位与采集元数据字段按本次资料范围留空。普通会话用 `quality=all` 对上全部 336 项、14 个站点缺测及其单位、时间与来源。`missing_na` 共 14 项。匿名请求返回 403。
- **页面 PASS。** M02 核对城市七项、标为 C 的 AQI 历史和 24 槽，其中两个槽有读数。M02 的目录翻页覆盖 23 个站址。M03 核对代表站的七项 API 读数，页面列出六个污染物和两小时 PM₂.₅ 趋势。逐站认证接口另核全部 23 个站址的最近有效值和全质量历史。
- **研究 API PASS。** 北京 C 的 PM₂.₅ 有两个逐时点，O/V 为 2/2。两站同产品 S 的四个点和两个逐时差值与 SQL 一致，双方 O/V 各为 2/2。独立应报名册未知，E、E-common、P 及全期排名均留空。
- **失败与清理。** 两窗首次对账各留下 `FAIL / api_sql_readings`。停止 Beat 和 Worker 后，重新载入 `fa3a5c00` 的核验器，以同一库复核两个时次，额外请求数为零。监督服务于 21:46:49 完成清理，早于本次 23:30 的回收期限。容器、卷、网络、服务进程、锁助手及私有目录的残留均为零。标准卷所属容器仍为 `exited`。仓库仅保留汇总、时次与指纹。

### 北京核验器与版本

北京 A03、A04 的首窗分别在 12:44:02、12:46:01 UTC 取得响应，清单 7、161 项。首版核验器返回 `api_sql_readings`。独立隔离的混合质量样本重现了城市快照和站点详情两处口径差异。提交 `fa3a5c00` 按同刻有效、截至时刻最近有效及显式窗口全部质量分别比对。两套 F/I 的真实端点调用均为零。每套核到两窗城市 14 条、五站 70 条全质量历史，覆盖缺测、删失及单位。Chromium 检查七个城市指标位、24 个小时槽和代表站历史，其中一套另核两项污染物沿用首窗的有效读数和时间。

启动时代码清单包含 208 个后端文件。其中 201 个与业务提交 `ae11bd76` 一致，199 个与核验提交 `fa3a5c00` 一致。独立复核确认采集调度、解析、入库、城市与站点读取及分析相关文件匹配。登记与治理的七处变化、稍后的目录材料入口及迁移 `0029` 分别用交付版本测试。前端启动清单 257 项和部署的 201 个静态文件均与 `7b86b724` 对应。

## 深圳 D 与 UCI H

- **D · PASS**。以深圳市政府数据开放平台提供的地方日报样本重导独立 PG，两条深圳身份分别使用 CNEMC `440300` 和地方 `440300000000`。跨源错误城市请求返回 403。2026-11-29 至 12-02 四个地方报告日及 12-03 缺日，经原资料、SQL、认证 API、M02→M06 正式页面与返回导航核对。本次目录仅有一个正式 D 对象。CNEMC 城市由试验离线登记，从该城市页可进入独立查找，再选择 D 产品和城市。临时库已回收。[城市入口细节](shenzhen-d-city-entry.md)
- **H · PASS**。UCI 501 的 CC BY 4.0 历史资料选取 Aotizhongxin、Changping 两站，各取 2013-03-01 和 2017-02-27 起的 48 小时、六污染物。实 Worker 导入与源 CSV、SQL 共核 1,152 个键及 1,152 条回执，12 组比较，CO 有效配对各 47、44。普通会话在正式页面核 48 个逐时差、两条站点覆盖及三页配对明细。两个账户验证私有资源归属、CSRF、导出与过期票。两项验收的临时库均已回收。源版本 `d1b9261c54132f04c374f762f1e5e512af19f95c95fd6bfa1e8ac7e927e3b0b8`，页面运行的后端源码快照 `61292860606d250741fb06a4d6582cc369aa43b3ea40aaec4e74591014d25a4a`，前端产物 `dc24b18845ba45f7709e71039055a604fe68f0be9505be234beb60989bae9164`。出处为 Chen, S. (2017), Beijing Multi-Site Air Quality, UCI, DOI `10.24432/C5RK5G`。平台选取站点及时段并转换 CO 单位。

后端 `fa3a5c00`、前端 `7b86b724` 的正式包再次验证了两个入口。在空 PostgreSQL 16.16、仅回环网络的环境中，深圳 D 首次输入只有 12 月 1 日、2 日，四日断言 **FAIL**。这份输入按两日复验 **PASS**。换用与原四日收据摘要相同的文件，M02 → M06 的四个地方日、12 月 3 日空槽、同名异源城市选择及返回导航均 **PASS**。UCI H 由 Worker 一次投递导入，CSV 与库存对齐 1,152 个键。在 M04 选两站后，SQL、普通会话和 Chromium 核到 48 个 PM₂.₅ 逐时配对、两行覆盖、图和三页明细。两站在该窗口的 E/O/V 各为 48/48/48。四次运行的容器和暂存均已清理。双账户导出使用上一段所列的独立收据。

## 隔离恢复与回归

- **D/H/F 备份与还原 · PASS**。三项分别从隔离数据库导出，并在三个新实例重新登录和读取。D 保留四条城市修订和回执，H 保留 1,152 条站点修订和回执、22 个质量事件及完成的导入。各自的混入受限北京批次反例拒绝写档。F 核对采集 Job/Window/Run/Item、修订、质量事件和回执各一条。归档排除活动 Session，六个临时库均回收。
- **修复前版本**。后端 `22e98ad44da313e444e64673ef60cdfa157bc692`，前端 `52a294ca5b2c153b182abca18ea99d5ca4244c16`。独立 PG 全仓 `s06-83c6699f11eb` 通过 726 项，失败和跳过均为零。该全仓源码指纹为 `837045800cda9c677822188abeeb316dd5213ab6f72e2023bbd8abd98366e3d6`。同一 HEAD 上另行实测的性能工作树快照为 `e4611db8c1ef1a173feb2de53f67cd50b9cf0964e806e6fb82127af3e742e7f5`，私有实例清理通过。百万 F 行、五个并发登录会话的 R1–R4 热 P95 依次为 466, 713, 983, 1453 ms，预算依次为 1,000、1,000、2,000、2,000 ms，各有 50 次正确响应。最终提交另行签收。

## 修复反例与复核范围

- **站码时间归属**。旧版在 A04、A07 同码同名重见时将首次有据的正式发布归入了旧站址期。两项旧版反例均已复现。修复后保全旧时段，遇跨边界旧观测则拒绝切分。独立 PG 58/58，覆盖站址、查读和相邻治理行为。
- **全国同刻多次响应**。旧版在同小时取得两个互不相交的小包时拼出两城，目标批次实际只有一城。修复后 61/61 项 PG 测试核对批次、地图、榜单、逐时比例、名册和翻页失效。338 城 × 24 小时 F 规模另做 44 次检查。定向独立复核已通过。
- **北京样本错误时次**。修复前，A03 的前一小时响应和 A04 的混时包均未阻止后续出站。修复后，隔离 F/I 的旧时 A03 只调用一次，源暂停，观测与 RunItem 均为零。A04 混时在先前 A03 成功后停止，共调用两个端点各一次，只保留 A03 的七项。原启动路径验证主进程用 SQL 计数，实库回读七项城市、十四项站点并计算统计与比较。三套注入探针的真实端点调用均为零，监督清理通过。
- **候选回归**。`s06-238b31a277a1` 的隔离 PG 运行通过 737/737，包含站址、全国单批次及初版北京接入。其后严格发布时标和主进程修复的线协议、采集及边界实库回归为 40/40，零出站预检通过。两者各按其运行时工作树计数。

- **前端交付提交 `7b86b724`**。从该提交解包，使用 Node 24.19.0、npm 12.0.2，分别构建 real 与 F。96 项单测、类型、lint 和 15 项 Chromium 定向用例全部通过。四组覆盖全国发布、城市历史与日报、来源说明和站点页。Playwright 的 F 预览指向本次静态构建。
- **新库 C/S 独立登记**。默认初始化会登记空的全国 L 身份。原登记器要求再提供 A01 资料才能配置来源限频，导致独立 C/S 首次配置失败。修复后，先有空 L、先直接登记 C/S 两种路径均可建立 C/S 作业，空 L 继续没有来源版本或作业。真实 PostgreSQL 的采集、站点、空目录和资料边界回归 21/21。
- **`0029` 数据保护**。独立复核三种旧结构前向升级、F 备份及新库实际还原。另用同一采集 F 产品注入两条目录证据，对账还原的 JSON、治理回执、标识期及操作者。目录命令支持的 `test.s05.*` 自编 F 未列入整库归档范围，工具拒绝打包。旧版归档直还到新迁移图返回 `archive_migration_version_mismatch`。在匹配的 `0028` 新库实还原后，在同一目标迁到 `0029`，16 张业务表的完整行摘要与源库一致。两个账号新登录、收藏所有权和重复迁移通过。

- **L3-0810-03 · PASS**。在新建 PG 以 F/I 分别验证城市代码期、迁址与站码复用。原观测保有历史站址归属，复用后采集归入新站址期。缺独立资料进入待核，可由原操作者查账。正式质量更正及别名、异人及失权访问和北京受限目录一并复核，12/12 通过。

`fa3a5c00` 的百万行 F、五认证会话性能复测四项各返回 50 个正确响应，错误率均为零。明细首批、续页、30 天双对象比较、年度统计的热 P95 依次为 456、705、1031、1377 ms。对应预算依次为 1000、1000、2000、2000 ms。两仓 OpenAPI 的 51 条路径、68 个操作，以及共享契约和产品决策书逐字节一致。相对 `6b76c80f` 移除或改名的 141 个测试函数逐项复核了处置说明。 `fa3a5c00` 的隔离 PG 全仓为 745 PASS，0 FAIL，0 跳过。标准镜像 738 项通过，仅宿主可执行的七项卷测试已逐个匹配该次宿主 PASS。私有测试出口验了 TLS、固定目标、网关停机和关闭采集后的离线 Web。真实请求数为零，试验资源已回收，整组驱动退出码为 0。

## 原始收据指纹

目录相对本机忽略的 `tmp/`。摘要针对验证收据文件。归档只收录方法、汇总及版本。

| 检查 | 原收据 | SHA-256 |
|---|---|---|
| 全国两窗原始运行 | `s07-evidence/s07-b-f1cbfb78e3d5/result.json` | `508387e47eec40c023b7e9ee62d5d5058f75b1351e93f5b1f39eb785c2a75733` |
| 首窗存量复验 | `s07-evidence/s07-b-f1cbfb78e3d5/first-slot-stored-recheck.json` | `7aa52dfa7f1d9acfb30615074e178d44cc40ed3356d49ed92756857d5a6ede34` |
| 全国样本清理 | `s07-evidence/s07-b-f1cbfb78e3d5/cleanup-recheck.json` | `cf2703c9ce2213724e9f01b6d6a02373d83664134d503620e53410d77f247fd2` |
| 深圳日报同名异源城市入口 | `r0810-page-smoke/shenzhen-d-city-first.json` | `9fdeaeae3e111d9464a9cf8a31877091cf78d6e5fea4faaac76abb955ea0d315` |
| UCI 两账户研究与导出 | `s06-evidence/s06-4d009c3748c2/V01/uci-history.json` | `ff23ee861054d3e6f14e7cd5193845a984fd4bacc83ff530f753beeb3cb4125f` |
| UCI 正式页面 | `r0810-page-smoke/manual-station-city-zero-final.json` | `e69809984429897d306040259d3e386881452ab1d6a1d315490c8cb9de76b448` |
| D 独立备份还原 | `r0810-hd-backup-final-stijowjm/D.json` | `a3ec316f343b7a6e6fc93ee162183e2467fbcd8ddaf30e18d6839899a5380569` |
| H 独立备份还原 | `r0810-hd-backup-final-stijowjm/H.json` | `a0562c9798914e11a72b852de8b55a98048ab03c1864883300833ef351b987da` |
| F 独立备份还原 | `r0810-hd-backup-final-stijowjm/F.json` | `9bfdf19eefb98dc00ab3a663a7aa6dc31e2f646c1da40db7984bafdecf306560` |
| 整仓 22e98ad4 | `r0810-release-5QUsXZSg/regression-22e98ad4.json` | `b07aab98b7ffb6d7c7c64123d2fb1c44f074ada37a4e2c5be5019836148ab22a` |
| 百万行 F 全形状验收 | `s07-evidence/s07-b-80b65e3ca8fe/performance/result.json` | `16cfa67caa4a6c6e90e3b3cda3dea19510146bd538bfa070c87e31366b0bb151` |
| 热查询 R1 | `s07-evidence/s07-b-80b65e3ca8fe/performance/1-R1.json` | `4ae20b086ac4ec81916b898b1f4b8b84faec1475d421bd3c65bd6f6649f9fd00` |
| 热查询 R2 | `s07-evidence/s07-b-80b65e3ca8fe/performance/2-R2.json` | `cbafe750db2ef1d3033eadd61fc47b0a251fe57213d280bc2e90e339fcfc499d` |
| 热查询 R3 | `s07-evidence/s07-b-80b65e3ca8fe/performance/3-R3.json` | `436f87eda8fcf44fa1c5942511ed50c1f64003bad9578772193f9d54e488ebc3` |
| 热查询 R4 | `s07-evidence/s07-b-80b65e3ca8fe/performance/4-R4.json` | `6210f5c780d2ff3ad638e997624d1fbcb2ef20c8f73cc7d436271df3a7bd730a` |
| 站码归属旧版反例 | `/tmp/aq0810-station-governance.mOtO4C/station-baseline.xml` | `3f0696f8237e9f847f59becffa1e67a5a86b6169575ef1aadbc5fc8707ecb309` |
| 站址与治理定向 | `/tmp/aq0810-station-governance.mOtO4C/station-governance.xml` | `73c109ce0ab5a379180555d583eb4e6f98d4814982a60d4b078dadd5407b5135` |
| 同刻不同全国响应旧版反例 | `l3-0810-02-i7aZEC/baseline-coverage.log` | `6e46191d3609a5cd031f38cd394974635426aaae8c6e421cfc90444cc64305b9` |
| 全国定向 PG | `l3-0810-02-i7aZEC/final-pg.log` | `c1d5282ed081c5123cfdea9a56a5c62b8c259220da83bc2ae1faa63cf8a66311` |
| 全国 338 城 × 24 时 F | `l3-0810-02-i7aZEC/profile.json` | `ed79dcdef4331180e5b015a2acefeb3283b5b45a2c6ee67db2bc8ca6f54162a3` |
| 修复后注入 A03 错时 | `s07-evidence/s07-b-d63c287ada71/result.json` | `a070ce840063d17353057f8c2cc136adf159c4800f8ac726568db4f6d13cc0b6` |
| 修复后注入 A04 混时 | `s07-evidence/s07-b-483bba0b9982/result.json` | `b913f54dadcb88e23083f39be2317fbbdb53ac73f101ab8187e8e6430e36e54f` |
| 原进程路径注入 C/S 回读 | `s07-evidence/s07-b-aa0d70ea1d8d/result.json` | `bb7012c89b6cef82550f996db703f83cdaf9e8787b33dffbee776ef4db88a4af` |
| 修复后预检 | `s07-evidence/s07-b-4add5bd133fa/result.json` | `074d6aa0a4d8b45de90258b737907f84536fb08039a83669bdef945ea8da55c6` |
| 预检清理 | `s07-evidence/s07-b-4add5bd133fa/supervised-cleanup.json` | `3fd116e852ca3f22e15617d64affd757a085735b0230813ba40fd430661e056e` |
| 读取及治理候选回归 | `s06-evidence/s06-238b31a277a1/pytest.json` | `9fcdfb7febea09a64c3088508164924ccc16730f93c0e15a6acb0ff7fe67a428` |
| 北京采集边界与线协议 | `s06-evidence/s06-2b4d1fd5892d/pytest.json` | `dc374eac388aa9c51a7a21582bb5780c1c557ed2247cb517ab499bfe3b02c576` |
| 22e98ad4 性能环境、源码及清理 | `s07-evidence/s07-b-80b65e3ca8fe/V01/result.json` | `1e92a4bfd4dd0f6b4e909dc138847c195ea368469386ea1b76da9d787f446675` |
| 治理查账修复候选全仓 740 项 | `r0810-release-5QUsXZSg/regression-governance-candidate.json` | `4da958a1bc2a9b198dfaf28b6a46429cf2eff1d9219d3fdd9ca911688f6e5db7` |
| 空全国目录与 C/S 首次登记原失败 | `s06-evidence/s06-b6c92b05816c/pytest.json` | `beff95915e27ab1824b50e97d98497906e8f7fd7417625c705296f3b80bf8fb2` |
| 独立登记及相邻回归 | `s06-evidence/s06-d0bf6113a796/pytest.json` | `e724a8880a127c2faa38689a8bf8115aea5c027a0f4afeed7b88c6efcd31c19b` |
| 前端 7b86b724 提交回归 | `r0810-release-5QUsXZSg/frontend-7b86b72/result.json` | `62ea4089d03e2468b4029c00cfef3ad3184a293022b3e2c314d35dbe828b5112` |
| 0029 旧库存形态 | `/tmp/aq-r0810-0029-l2-Ljf71H/inventory.json` | `886df2a670fcac020b09ce7f81399a18a9e38a3a2b6961d6c1a5c24b9561ffe6` |
| 0029 原末端 | `/tmp/aq-r0810-0029-l2-Ljf71H/original.json` | `66971ce7d29bb80553709b359300af39fa65403b0136dc34abcc1a18e8b75999` |
| 0029 退役前 | `/tmp/aq-r0810-0029-l2-Ljf71H/pre-retirement.json` | `40fcb6b613a1006b76584ff476a5418404378ddef0cfa84fe4ce4cbe7a979359` |
| 0029 新库 F 还原 | `/tmp/aq-r0810-0029-l2-Ljf71H/restore.json` | `79975f750b2f5685405eec9d5c24d8aa9e7664c2a7f55ad9c2b7eaf15fd4dc73` |
| 0029 两条目录证据实还原与范围 | `/tmp/aq-r0810-0029-l2-Ljf71H/populated-rerun.json` | `813dde44fa21fa4b8b6f98d0ae2e443a4e1fd74a72c64f183230ad743e87fa3f` |
| 0028 归档直接向不同版本还原 | `/tmp/aq-r0810-0029-l2-Ljf71H/0028-into-0029.json` | `64a1c2302fbbefa2e7d8e398904095e297f23823ae8e036eab711119567a56fc` |
| 0028 先还原再升至 0029 | `/tmp/aq-r0810-0029-l2-Ljf71H/recovery-path.json` | `8928a707d65de64410a77a7fa5141f369911470fe401fa17685125dbec6e39ec` |
| 目录维护和查账 | `/tmp/aq0810-directory-review.esQrb3/review.xml` | `0f21107251961f686e85ecc8ad6fc021f4c68555c6488c642a43754d8b41e222` |
| 受限北京目录 | `/tmp/aq0810-directory-review.esQrb3/restricted.xml` | `0159ec42aea0173b892337e5b4cc5706ab9468591ee30f473d11ea170abbb4ba` |
| 站码复用后采写 | `/tmp/aq0810-directory-review.esQrb3/reuse.xml` | `147fbc7522a69831234acb0855c75cebb275033b8ea8ca873d59db585fa97c7c` |
| 北京首窗原失败 | `r0810-release-5QUsXZSg/beijing-first-projection.json` | `52b60accb7e4c5be871cf4486b83ca29c038ddf0274c39c9a3b52c4303d9fe1f` |
| 混合质量原反例 | `s07-evidence/s07-b-0f035f5b746a/result.json` | `431687a3f1f5e3cb1dfd25ad6d4fefc8898da74489b89cc5cc196b0534c5add4` |
| 修正核验器与混合质量 | `s07-evidence/s07-b-ecf039a1e20e/result.json` | `8609a3a5beb26f764c3abfdb5571bb32f0328053d80598201c866199c96a9b1a` |
| 站点较早有效值及正式浏览器 | `s07-evidence/s07-b-bfac1acafb19/result.json` | `30c1bf6f53eed12759f340041d4176ccc2068b12a4aec734c09f12e3c112d6ff` |
| 北京实采启动双仓代码摘要 | `r0810-release-5QUsXZSg/city-live-code.json` | `0319610cc1c2c6f2b1d0b1dbe73806ead1d07a6522910b9d1c2953f5a20d8c04` |
| 北京实例页面产物与前端提交 | `r0810-release-5QUsXZSg/frontend-live-build-match.json` | `146cb2ce402c2e93d3aaa1d988f6289f7f5919893ce62e2a96d22a965d6e7f00` |
| ae11bd76 全仓、性能与静态 | `r0810-release-5QUsXZSg/backend-ae11bd7/result.json` | `fae724da4f3abc8f615bdb4e0c87a55d3bb699ba7094ca1bfae3dfaf44c9fc19` |
| ae11bd76 全仓 745 项 | `s06-evidence/s06-40606e263dc7/pytest.json` | `8b6f3e12e651d31ce5dcf1d8bea3f11b6142fbac42c665354b14cf61cfedc8e9` |
| 原 Compose 结束时源码漂移 | `s07-evidence/s07a-7d026a71584a/regression.json` | `5c5ebf07a879d261d791d99146a45f2bfa144ad6365de4e2c17371e20a9bee93` |
| 核验器提交四类热查询 | `s07-evidence/s07-b-d6daf3de1be0/performance/result.json` | `525c9ee3a8ac9966d87b2ac47c9c9deec2ccb0fd6dfcc5cd44b801f8506d65c2` |
| 核验器提交性能隔离与清理 | `s07-evidence/s07-b-d6daf3de1be0/V01/result.json` | `d9d7c23d315bc8175b47876036e0a52088f45a3162538283642e07a497a2a2c9` |
| 核验器提交的双仓契约 | `r0810-release-5QUsXZSg/backend-fa3a5c0/shared-contracts.json` | `b7956e0c7cea51fbb0e20ddf3a5b36e82154436636330a98f9ca1a7bfd8ffec7` |
| 核验器提交的测试逐名核对 | `r0810-release-5QUsXZSg/backend-fa3a5c0/retired-tests.json` | `30069edfb9bf2ce1a4a7d99e5d507c6e23a0d0f60e080838a150d1d5b6a6dc83` |
| 最新深圳 D 两日输入触发四行断言 | `r0810-release-5QUsXZSg/backend-fa3a5c0/shenzhen-d-m02-m06.json` | `b441c00c335b67d92d622a007ed468fb34c8d2cce5e623ea20791de309252c32` |
| 同一两日输入复验 | `r0810-release-5QUsXZSg/backend-fa3a5c0/shenzhen-d-m02-m06-two-days.json` | `b691c3276cbe634d705338bcef51ac1d64ede632b1e7966d93747fcefc6a004c` |
| 完整四日报告、缺日与浏览器 | `r0810-release-5QUsXZSg/backend-fa3a5c0/shenzhen-d-m02-m06-four-days.json` | `7df26dc3b33cc1e2ae1f3e3a784a2ebb1e6b328954376e102b258af765370cc0` |
| UCI H 两站比较、SQL 和正式页面 | `r0810-release-5QUsXZSg/backend-fa3a5c0/uci-h-station-comparison.json` | `81560ef631c945cc0b37b60022cf776be898c853294a9e33638e860e63410428` |
| 核验器提交 PG 全仓 745 项 | `s06-evidence/s06-d982b93f90da/pytest.json` | `38b962de12973c535656dcb01953be6435a9255b247938ff04a1347adce2c646` |
| 核验器提交 Compose 738 项与七项执行边界 | `s07-evidence/s07a-ab307fee84e2/regression.json` | `f023cf4a7334a63ec737c3b3f12849b7c6ea6460614ed29537dc4cdeb87e9f13` |
| 同次标准镜像、源码与清理 | `s07-evidence/s07a-ab307fee84e2/environment.json` | `1c724c01b16b0b84c11c77cd4a6679f51b6fdbe1669ddcbc657331f8a5fec85a` |
| 核验器提交全部检查与退出码 | `r0810-release-5QUsXZSg/backend-fa3a5c0/result.json` | `1b492e010c2b5a390da662d460d9da231676cd1c840e9c6e6579ed50cd0b6b87` |
| 私有出口与离线切换 | `r0810-release-5QUsXZSg/backend-fa3a5c0/egress.log` | `1569926832ec0387ba23acd12e50e8b2555cb2f4158916ecad01858ada1c3b39` |
| 北京两次自然发布、SQL、认证 API、正式页面 | `s07-evidence/s07-b-3ae976dcc252/result.json` | `111491f95194adce0b1832afa583cf0968d0c9aadc69373e25f1575e286611f0` |
| 同一北京实例监督清理 | `s07-evidence/s07-b-3ae976dcc252/supervised-cleanup.json` | `57593b77e33e05410231edfb402a29a088831e012da2d14228cafa7b2e17d68f` |
