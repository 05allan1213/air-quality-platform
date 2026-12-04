# 08.10 备份退役与迁移 L2

- 日期：2026-12-04；独立上下文 `/root/retirement_l2`。
- 基线：`fe0752e0041330423e84874385bfeacaebc29255` 及当时工作树。覆盖 `0025_retire_backup_authority`、`0003_retire_fixture_grant`、本机备份和隔离演练、相关 HTTP/CLI/宿主/账号权限入口。
- Coverage: targeted: RET-L2-01, RET-L2-02, RET-L2-03, RET-L2-04。
- 结论：**FAIL，四项开放**。F 的行值保全、备份恢复和已纳入探针的拒绝场景均通过，但不能据此签收第 6 步完整退役及恢复合同。

## Findings

### RET-L2-01 · 备份权限的创建及旧授予仍在（P1）

[`AccountState.Meta.permissions`](../../../../backend/accounts/models.py#L145) 仍声明 `accounts.manage_backups`、`accounts.restore_backup`，空库迁移会创建。[`0025`](../../../../backend/observations/migrations/0025_retire_backup_authority.py#L5) 只处理备份业务表，未处理 `auth_permission` 或用户/组 M2M。两项权限虽已退出治理 API 的可授撤名单，但 [`permission_names()` / `subordinate()`](../../../../backend/accounts/governance.py#L116) 仍将旧授予作为当前权限纳入管理范围判断。这样，原本可管理该用户的管理员可能只因目标持有一项已退役权限而被拒绝，也无法通过现有 API 撤销该项。无证据表明旧权限仍可启动备份；问题是权限及其运行时影响尚未退役。

建议按 `accounts/accountstate` 和两个 codename 精确移除声明、已有权限与关联，保全历史 `GovernanceAction` 和其它权限。空库核无重新生成；升级从包含直接授予和组授予的 F 库验证，保全非备份授予、历史收据、合法管理及会话。

### RET-L2-02 · 整库归档范围大于前置审查范围（P1）

[`current_schema()`](../../../../scripts/r0810_local_backup.py#L115) 查迁移历史、表列及若干对象类型，但未核 `pg_proc` 和 `pg_trigger`。例如一个位于 `public` 的额外函数或附在已知表上的额外触发器，不产生这组检查所检测的表列和关系；[`pg_dump`](../../../../scripts/r0810_local_backup.py#L262) 仍会复制这些定义。仅通过当前检查不能推出「整库内容都已核定可复制」。同样，[`check_sources()`](../../../../scripts/r0810_local_backup.py#L247) 拒绝四张归档表等残留，但不检查仍会被导出的 [`UseGrant.terms/restrictions`](../../../../backend/observations/models.py#L110) 和旧处置记录；即使 Product 通过 F 血缘核对，也不能由此推出旧审批正文可复制。这里是静态确认的覆盖缺口，未在本轮复制未知内容。

建议让导出清单与审查范围闭合：校验已知迁移定义和允许的额外对象，或选择明确审过的逻辑导出范围；对不在当前 F 复制范围的旧条款、处置等默认拒绝非空。用独立 F 验未知对象、非空残留均在生成归档前拒绝，并确认现有账本触发器和正向 F 恢复不受影响。

### RET-L2-03 · 最终迁移图缺少盘点原卷结构的升级收据（P1，验收缺口）

[`ORIGINAL` 探针](../../../../tests/r0810_local_backup_probe.py#L345) 实际从 `observations.0019`/`collection.0010`/`accounts.0007`/`samples.0002` 起步；它能验证包含历史备份表的数据升级，但不是 [原卷库存](../../evidence/CNEMC_DB_INVENTORY.json) 确认的 `observations.0010`/`collection.0008` 起点。后者走过一组不同的数据回填、旧触发器替换与约束变更。`pre-retirement` 则是 `observations.0024` 等起点。两份报告不覆盖 [整改计划 §3](../04_REFACTOR_PLAN.md#3-postgresql-迁移与既有数据保护) 要求的、以原卷盘点结构跑到最终迁移图的路径。

建议保留现有两个退役专项探针，另在独立 F 从盘点的迁移头和原卷事实模式出发，记录迁移图、约束/触发器和逐键血缘，验已有的受限北京批模式、在途 Run、两账户私有对象及迁移重跑。无需接触真实卷。就本次提交范围，该路径 `NOT RUN`，不意味着迁移已复现失败。

### RET-L2-04 · 私有备份清单及恢复登录对账未落地（P2）

[V4 §9](../02_SYSTEM_DESIGN_V4.md#9-运维备份与演进成本) 要求备份包括版本、结构、批次范围和校验摘要；[`main()`](../../../../scripts/r0810_local_backup.py#L416) 备份输出只有字节数和是否含会话。没有与同一审查快照和最终归档字节对应的版本/批次清单和 SHA-256。恢复只接收操作者确认可信的私有 `PGDMP` 文件，并核少量表计数；这个输入边界是有用的，但不是完整性或范围校验。[`restore_probe()`](../../../../tests/r0810_local_backup_probe.py#L159) 额外核一条实际观测与账本、用户、质量记录的 SQL 血缘，未验证恢复环境新登录、旧 Session 不可重放或私有资源归属。

建议保留私有文件边界，记录可核验的结构和版本、同快照的产品/批次范围及归档摘要，演练确认正确归档与换包/损坏归档的区别，并用 F 两账户实际登录、对账私有资源所有权及匿名/旧会话拒绝。不引入旧签认权威或对在用数据库开放恢复。

## 独立验证及边界

| 证据 | 结果与限定 |
|---|---|
| `env PYTHONDONTWRITEBYTECODE=1 .venv/bin/python tests/r0810_local_backup_probe.py` | **PASS**，独立复跑。归档 324237 字节，恢复两账户、零会话、1 条修订及完整 Run/Item/Batch/Receipt/Quality SQL 关联。没有归档晚到的未核批；拒绝未核原字段、未知表、退役表非空、受限旧 C 与临时 L、非空目标、非私有/损坏文件，并核失败不遗留半包。[原收据](../../../../tmp/r0810-local-backup-post-retirement-20261204.json) 为同场景独立样本。 |
| 上述脚本 `--upgrade-from original` 与 `--upgrade-from pre-retirement` | **PASS**，各独立复跑。15 张表既有列逐值相等；四张已退役表仅保留 intent→segment 的内部 FK；删除真实 Session 行后其余快照仍相同，叶节点无待迁移项。[旧应用结构](../../../../tmp/r0810-backup-retirement-original-20261204.json) · [退役前结构](../../../../tmp/r0810-backup-retirement-current-20261204.json)。这里验证的是 Session 删除与历史指针保全，不是用户原会话登录有效。 |
| S01 `0003` 升级 | **PASS（收据复核）**。[`verify_s01.py`](../../../../scripts/verify_s01.py#L82) 在同一守卫 PG 的单独库应用未替换的 `0002`，逐行校验三条批准及用户/Run/观测；空库断言替换迁移后的表零批准。交付方既有 [收据](../../../../tmp/s01-evidence/s01vc0d5e2a4ae01/result.json)，本轮未重跑完整 S01。 |
| 路由、命令、宿主及运行时代码 | **PASS（狭义下线）**：删除备份专用 HTTP/CLI 和 ORM 类型，现行宿主拒旧目录参数，暂存与 Worker 队列保留。历史手册标注不可运行。**不等于 RET-L2-01 已退役**。[36/36 读路径回归收据](../../../../tmp/s06-evidence/s06-c5f76e0b68a3/pytest.json) 核对为目录、观测证据、旧北京范围和选择等测试，不包含旧权限清理、真实卷或恢复登录。 |
| 原卷、H/D/真实来源整库、最终提交全量回归 | **NOT RUN**。仅使用 `verify_s06` 守卫临时 F：镜像不自动拉取，PG 数据为 tmpfs、私有 Unix socket、容器无网络，未使用真实卷或外源。业务代码、测试和 Git 均未改。 |
