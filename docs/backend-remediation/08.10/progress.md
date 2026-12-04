# 08.10 进度

Plan: ./MASTER_TRACKER.md
Status: complete
Last checkpoint: 2026-12-04

恢复时先读本文件，再完整读取上述总表。随后核对工作区、基线与证据。每个有效检查点同步总表、Current 和验证结论。

## Current

- Current plan item: 1–7 与 Overall Acceptance 均已勾选。
- Current state: V4.0 本机研究验收和 09 移交已通过。独立终审六项发现全部关闭。后端业务 `ae11bd76`、核验器 `fa3a5c00`、前端 `7b86b724`。最终文档提交的实际 SHA、树及复测记录见下方 Git 检查点。
- Next action: 无
- Blockers: 无

## Verification

- 北京取样、原库存与清理
  - Result: PASS
  - Evidence: ./evidence/business-receipts.md
  - Code state: 实采用启动工作树，业务路径与 `fa3a5c00` 的对应见收据。库存复验载入 `fa3a5c00`，正式页面产物与 `7b86b724` 一致。四个自然 Run、336 条贡献回执、23 个站址、14 个缺测和两个同城实际配对均已核。21:46:49 北京时间确认资源回收，标准卷离线。

- 实际双仓版本重跑深圳 D、UCI H 的正式页面。D 先保留两日文件引发的四行断言失败，再分别核两个文件的实际 2 日、4 日及缺日。H 的 1,152 个入库键与 48 个配对可从 SQL 复算。四次环境均回收，摘要已随仓。[业务收据](evidence/business-receipts.md#深圳-d-与-uci-h)

- 北京取样启动与交付版本经独立审查者核对。启动清单共 208 个后端文件，`ae11bd76` 匹配 201 个，`fa3a5c00` 匹配 199 个。采集、解析、入库、城市／站点读取和研究查询相关文件匹配。七处登记与治理差异以及稍后新增的 `0029` 按本版独立验证。前端 257 个清单文件及 201 个静态文件全部匹配。
- `fa3a5c00e337f285d7cbe83be8106beb859918a2`，父提交 `ae11bd76`，树 `d6bc5a36`。只改两个对账脚本，暂存与实际提交补丁一致。修正后的混合质量 F/I 有两项独立实库和浏览器收据，真实出站 0。[业务收据](evidence/business-receipts.md)

- 后端本地业务提交 `ae11bd7634e1cf39a4a59aea845b196b7c354a46`，父提交 `22e98ad4`、树 `85b53a33`。50 个路径、暂存及实际补丁、提交后状态已核。含 `0029` 的候选 PG 全仓 `s06-9e307d9d4c66` 744/744 通过。之后的空 L 独立 C/S 首次配置修复通过 21 项，静态 `s07-static-fea48e503068` 通过。未推送。

- 前端本地提交 `7b86b724ba05cf77bb42ed7efae03366c51a30bd`，父提交 `52a294ca`，树 `dab30abe`。13 个路径、暂存及实际补丁一致，提交后干净。直接解包该提交，单测 96/96、类型、lint、F/real 构建及静态 F 加 real 模式的 15/15 浏览器用例通过。后端候选 `s06-0029908b2132` 原治理回读全仓 740/740。默认安装的空 L 目录曾阻止独立 C/S 首次登记，定向 PG 修复后 21/21。见[业务收据](evidence/business-receipts.md)。

- 前端候选单测 96 项、类型、lint、F/real 构建通过。首次四套浏览器 9/15，六项站点 F 用例停在会话检查。该次 `vite preview` 使用共享旧 `dist`，独立生成的 F 包位于另一目录。用同一工作树的 F dev 服务复跑 **15/15 PASS**。提交后再用由该提交生成的 F 静态包验证。

- 北京 A03/A04 初审注入错时报文时，A03 的 `no_new` 及 A04 混时均未阻止后续出站。正式运行器还缺主进程的旧表计数导入。改为全包预核本次时标、在一次性源上自动暂停，验证代码直接执行 PG 计数。定向 40/40，`s06-2b4d1fd5892d`。修复后预检 `s07-b-4add5bd133fa` 零请求。独立错时复验通过。双窗 F/I 浏览器实库对账 `s07-b-18fb23793000` 用 84 个贡献回执核验 C/S 历史及分析，其真实出站数为 0。正式实例已启动单 Beat。
- 真实深圳 D 已在两个同名异源城市间验证正确的 M02 和 M06 入口、四个地方报告日与空日。L、D、H、D/H/F 备份及前一版回归已抽取可随仓移交的汇总。[城市入口](evidence/shenzhen-d-city-entry.md) · [业务收据](evidence/business-receipts.md)

- `04cd4d42` 全仓 **726 PASS / 0 FAIL / 0 跳过**。启动阶段的两次镜像解析分别耗时约 125 秒。按项目已有的 720 秒构建时限复测，标准镜像和私有出口均 **PASS**，隔离资源已回收。[对应收据](VERIFICATION.md)

- 业务冻结：`04cd4d42` 的父提交 `fe0752e0`，整树 `f22244faa68c1904b1e186579e6d5805a62b81cd`；核过 258 个确切路径、暂存与实际提交补丁一致、提交后干净，未推送。最终前端 96/96、类型、lint、real 构建及三份共享文件比对通过。后端静态检查通过，本版全仓与性能单独签收，见[验证](VERIFICATION.md)。

- 预提交全仓 722/724，两项已通过合并后的定向复验。百万 F 的四类热查询均在预算内、各 50/50 正确，另验事务临时表回收及 A01 F 回读整链。前端最终文档 `52a294ca5b2c153b182abca18ea99d5ca4244c16` 仅澄清冻结决策与版本，父提交 `273658f3`、整树 `208afba9`，本地工作树干净。见 [原始收据](VERIFICATION.md)。

- PASS 68/68 读取边界，`0028` 格式定稿后的三路升级、实际还原和 Django 无模型漂移；前端契约 `273658f3fb46ca819e15f6a7953802d0a72c6775` 本地提交，父提交 `fcdfc77c`、经核对的完整树 `75987143`、工作区干净。双仓契约一致、96/96 单测及 real 构建通过。`limited` 下线，定向 PG 与私有出口运行时 PASS，标准镜像构建超时 FAIL。详情和收据见 [验证](VERIFICATION.md)。

- PASS 双仓 HEAD 与工作区盘点。后端 `main@6b76c80fd70df82f509450ef4e660d7e204eca3f`，前端 `main@93b41162858c09fa73ffa1c31a4b0747ca416d6b`。后端启动时仅四份指定候选稿未跟踪，前端和两份 index 干净。
- 标准 `air-quality-platform_pgdata` 所属容器已停止。已有只读库存收据所记北京 C 七键/七修订/七回执、一次已完成 A03 的盘点时刻为 2026-12-04 03:13:52 UTC。另一个运行中隔离 PG 无产品、Run 或 Receipt。真卷本次原位复查与升级 NOT RUN。[原库存](../evidence/CNEMC_DB_INVENTORY.json)
- PASS 深圳 D 零授权行、A01 F 受限同窗和歧义、站点 F 目录以及 UCI H 旧库页面。79 项 PG 研究、个人资源、精确读和站点回归通过。[验证收据](VERIFICATION.md)
- PASS 真实 L 第一自然时次已入临时 PG 并对账。深圳 D 正式 M06 四日与缺日通过。独立本机备份/还原 F 完成。旧 6 路由、运维、账号、契约 49/49，旧签认宿主配置及快照枚举的回归通过。[收据](VERIFICATION.md)
- PASS 真实 L 第二窗自然触发、独立 SQL/认证 API/正式页面对账及实际回收；首窗初次页面超时仍保留原始 FAIL。NOT RUN 本轮真实 C/S 连续积累、最终提交全量回归及性能。
- PASS S01 固定自编样本脱离逐用途批准、空白查询页选择深圳 D、规范化证据页及相邻 24 项 PG 回归。正式质量治理的权限和血缘定向 27 项通过，D/H 治理正向及整仓仍待验。见 [验证记录](VERIFICATION.md)。
- PASS 全国空库初始化两次、认证空列表与两空槽、正式产品不采用旧许可、北京旧批等 36 项定向 PG。初验曾因保留备份表 FK 与已删除模块引用失败，修复后复测。独立 L2 正核迁移与备份边界。

- 读路径切换后首轮隔离 PG 为 **23 PASS / 15 FAIL**。冷启动、北京历史精确读、真实资料类型的证据和 series 检查通过。失败集中在 S04/S07 的旧逐字段断言及用文件导入模拟 HTTP Run 的状态测试。[收据](../../../tmp/s06-evidence/s06-453aa5af518f/pytest.json)

- PASS S07 目录、坐标与 F 实际采集台账 7/7。PASS Compose 冷启动、重复初始化与认证空读。整仓首轮 **643 PASS / 125 FAIL**，含旧制度断言和待修的管理/读模型问题。最终提交回归仍待执行。[验证记录](VERIFICATION.md)
- PASS S04/S06/S07 用户回归 29 项、治理与读取 117 项、全国与 S02 63 项。新迁移已实际冻结旧表。S05→当前保有原会话和历史额度；S06→当前再次迁移无漂移。S06 实际 Worker 文件恢复最初误等失败任务的成功心跳，修复后通过。备份最初错误地清空新库的空归档表，修复后不触碰历史表并实还原。正式卷未启动。最新迁移图与全量回归仍待签收。[验证记录](VERIFICATION.md)

## Reviews

- Level: L3
  - Independence: separate-session; 独立原生审查会话 `/root/final_0810_review`，与主实施会话分离。
  - Scope / baseline: 08.10 完整计划、双仓实现与实证。初审后端 `22e98ad4`、前端 `52a294ca`。
  - Coverage: full
  - Report: ./evidence/final-review.md
  - Conclusion: FAIL，初审发现六项。
  - Findings: L3-0810-01 open, L3-0810-02 open, L3-0810-03 open, L3-0810-04 open, L3-0810-05 open, L3-0810-06 open.
  - Follow-up verification: 初审后的逐项处置与实库、页面及来源证据见同一份报告。
  - Uncovered: 初审时的真实北京连续时次和后续交付版本单独复验。

- L3 `/root/final_0810_review`，Coverage: targeted L3-0810-03。后端 `22e98ad4` 后的治理实现与前端 `7b86b724`。独立定向 12/12 核了代码期切分、缺证、历史保护、原请求回读、权限撤销、正式质量更正和别名，并核对注入 A07 复用后的新旧归属。03 已 resolved。未使用真实迁址材料。[业务收据](evidence/business-receipts.md)

- L2 `/root/a01_boundary_l2`，Coverage: targeted `0029` 三路升级、F 新库还原、两份注入目录证据与治理回执。原有 51 个关联、七组观测血缘与迁移水位保全。旧归档直接跨版本还原会拒绝，匹配旧版恢复后再升级的实库路径已通过。16 张表逐行摘要一致，保有两个账号的收藏归属。收据见[业务收据](evidence/business-receipts.md)。

- L3 `/root/final_0810_review`，Coverage: targeted。04 正式来源说明及深圳 D 城市入口通过。06 的历史交接已核 28/28 份原收据的 SHA-256，原提交回归与性能分别注明源码指纹。03 的丢失响应后按原命令查账及影响回读通过，仍需目录维护和新迁移的实库证据。

- L3 `/root/final_0810_review`，Coverage: targeted。后端 `22e98ad4` 后工作树。01 站址归属、02 全国同一 Batch、05 D/H/F 备份还原 resolved。分别核验隔离 PG 58/58、61/61 及三套实际还原，覆盖与原始指纹见[业务收据](evidence/business-receipts.md)。03 的正式有据更正和别名已有写入测试，原响应丢失后的查账及影响投影仍失败，已回到实现。04 与 06 待复核。
- L2 `/root/a01_boundary_l2`，Coverage: targeted 北京个人取样。注入 A03 错时和 A04 混时、运行器首次回读均有反例（`s07-b-469436929f17`、`s07-b-a9a7e3e697ae`）。正常回执、禁止导出及截止边界在隔离 F/I 上通过。原审查者已独立通过错时 A03 只调用一次、混时 A04 后停止及原启动路径回读，收据列入[业务收据](evidence/business-receipts.md)。

- L3 `/root/final_0810_review`，Coverage: full。后端 `22e98ad4`、前端 `52a294ca` 的独立初审 **FAIL**。L3-0810-01 旧站码缺资料时写读不一致，02 同刻不同 Run 的部分全国响应可能拼接，03 正式 M09 的映射与站址维护缺有据路径，04 来源页和城市日报入口留有旧文案，05 还原仅验证 F，06 收据移交过度依赖忽略目录。初审时六项 open。真实 C/S 实采、对应查询、积累和分析待本次取样复核。

- L2 `/root/archive_followup`，Coverage: targeted: ARCH-L2-01、ARCH-L2-02。**PASS / resolved**：对旧 v1/v2 票、现行票及相关竞争做 72 项 PG 回归；七表的 28 项写操作均返回 `55000`，三种既有库升级及实际还原独立复跑通过。范围不含标准真卷或最终整仓。[复核报告](evidence/archive-upgrade-followup.md)

- L2 `/root/archive_upgrade_review`，Coverage: targeted: ARCH-L2-01、ARCH-L2-02。初核 `0027` 图的三路迁移与还原通过，旧票响应与五张历史表 DB 写保护 FAIL。两项修复与定向独立复核开放。[初审报告](evidence/archive-upgrade-l2.md)

- 实施切换定向审查 `/root/implementation_review`（独立新上下文，基线 `6b76c80`）。IR-01 发现 Compose/host 在 Worker 启动时执行旧清扫，需实测隔离。IR-02 和 IR-03 已在 §2 写明两轮迁移验证与第 4 步 M01 接入。运行时及实源仍待验。

- L2 `/root/implementation_review`，Coverage: targeted: IR-01, L2-0810-01, L2-0810-02, L2-0810-03, L2-0810-04。结论 PASS，五项已修复并独立复核。新增三项迁移指纹及 PG、Worker、宿主证据见[验证记录](VERIFICATION.md)。覆盖暂存提前清理和失败恢复、采集及上传时固定来源版本、产品来源不可变、停止启动清扫与积压消息隔离。标准真卷升级与实际业务采集未覆盖。

- L2 `/root/a01_review`，Coverage: targeted A01 数据及操作链，基线 `fe0752e` 后工作树。初审 FAIL。A01-L2-01 首次排期、02 同源旧处置、03 自由文本无法证明来源适用、04 非法城码牵连合法行、05 地理时态、06 运维发现/账本。修复及复核进行中，适用结果见本目录验证记录。修复后，PG/Worker/单 Beat 的 F 收据覆盖自然触发一次、跨产品处置、地图与精确读。定向独立复核进行中。正式前端 M01 `6c48fa6183bf9799cad33e8bab977200bf8a6346` 已提交。实际 H/D 收据见 VERIFICATION，深圳零授权行迁移和 UCI 正式页面对账进行中。

- A01 定向复核 `/root/a01_review` 已确认 01、02、04、05 的修复。A01-L2-03、06 原复核为部分通过，07、08 为新发现。工作树修复同窗 Run 状态及跨产品歧义，F 反例已通过，独立复核保持开放。
- L2 `/root/sample_boundary_review`，Coverage: targeted A01-L2-03、06、07、08。[复核报告](evidence/a01-l2-followup.md)。07 已复核；03 临时库与截止、06 手动发现与登记、08 纯 A01 台账的 V 计数仍须修复并复验。
- 03、06、08 修复已在独立 PG 测试及 F 运行探针重现，`/root/a01_boundary_l2` 正进行定向独立复审。真实在途实例按其启动快照核验，不套用事后新增的保障。
- L2 `/root/a01_boundary_l2`，Coverage: targeted A01-L2-06、A01-L2-07、A01-L2-08 已明确通过，[报告](evidence/a01-boundary-recheck.md)。A01-L2-03 的原未求值查询反例在监督 PG 会话锁修复后由 `/root/sample_lock_review` 独立定向复核通过（Coverage: targeted A01-L2-03，[报告](evidence/a01-sample-lock-review.md)）。八项 A01 发现均已有处置，未涵盖真实第二次发布、最终工作树或全量回归。

- L2 备份退役初审 FAIL。RET-L2-01~04 涉及账号管理、归档范围、原盘点版本的迁移验证、文件清单及恢复登录。待修复后逐项独立复核。[初审报告](evidence/retirement-l2.md)

- L2 `/root/retirement_followup`，Coverage: targeted RET-L2-01、RET-L2-02、RET-L2-03、RET-L2-04。四项均 resolved，独立复跑原卷盘点结构和另外两条升级路径，核验备份范围、摘要、恢复登录及收藏所有权。[复核报告](evidence/retirement-l2-followup.md)

- Level: L3
  - Independence: separate-session; 独立原生审查会话 `/root/final_0810_review` 延续完整初审与各项定向复核。
  - Scope / baseline: 完整 08.10 验收。在 `22e98ad4` / `52a294ca` 初审及各项修复基础上，签收后端 `fa3a5c00`、前端 `7b86b724`、北京正式双窗及本次交付文稿。
  - Coverage: full
  - Report: ./evidence/final-review.md
  - Conclusion: PASS，六项发现均已独立复核关闭。
  - Findings: L3-0810-01 resolved, L3-0810-02 resolved, L3-0810-03 resolved, L3-0810-04 resolved, L3-0810-05 resolved, L3-0810-06 resolved. No unresolved findings.
  - Follow-up verification: 站码时态、全国同批、治理查账、深圳入口、D/H/F 备份分别实测。北京四次投递、336 条贡献回执、原库浏览器复验与两份清理／采集摘要均已核，双仓契约、本版全仓、性能、标准 Compose 及私有出口通过。
  - Uncovered: 正式 T、A07 全国站点入库、A02/A06 业务导入、A10 补采、真实迁址材料、标准卷升级和 09 完整联调分别按移交所列范围处理。

## Git 检查点

双仓均使用原 `main`。后端起点 `6b76c80f`、前端起点 `93b4116`。前端交付 `7b86b724ba05cf77bb42ed7efae03366c51a30bd`，后端最终业务与对账改动分别为 `ae11bd7634e1cf39a4a59aea845b196b7c354a46`、`fa3a5c00e337f285d7cbe83be8106beb859918a2`。收尾提交只含本阶段记录和原 08 的三条状态说明。实际父提交、提交 SHA、树及补丁一致性记录在本机 `tmp/r0810-release-5QUsXZSg/delivery-docs.commit.json`，对该提交重新运行的验收记录在 `tmp/r0810-release-5QUsXZSg/delivery-head/result.json`。两仓均未推送。
