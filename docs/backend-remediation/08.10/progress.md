# 08.10 进度

Plan: ./MASTER_TRACKER.md
Status: in_progress
Last checkpoint: 2026-12-04

恢复时先读本文件，再完整读取上述总表。随后核对工作区、基线与证据。每个有效检查点同步总表、Current 和验证结论。

## Current

- Current plan item: 5、6、7。
- Current state: 后端业务已冻结在 `04cd4d426b41f3a4b26ff3e0cb70f675aa69fb65`，前端 `52a294ca5b2c153b182abca18ea99d5ca4244c16`。真实全国 L 两时次、深圳 D 四日、UCI H 两站有正式页面对账；真实 C/S 连续观测仍缺。
- Next action: 在包含构建探针修正的提交复验四种性能负载及全仓测试，处理独立终审 `/root/final_0810_review` 的发现。来源复核聚焦一个城市两时次的个人、当日研究取样。
- Blockers: 现有来源材料不明确覆盖选定城市和站点的连续机器留存、分析与校内答辩展示。标准卷仍离线保全；不需要为验证软件而启动它。

## Verification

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
