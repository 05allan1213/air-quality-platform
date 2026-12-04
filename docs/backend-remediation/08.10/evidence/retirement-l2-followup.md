# 08.10 备份退役 L2 定向复核

- 2026-12-04，独立上下文 `/root/retirement_followup`，基线 `fe0752e0041330423e84874385bfeacaebc29255` 加复核时工作树。备份脚本和探针 SHA-256 分别为 `3a764ac5add3ace21a4c302d49eff28f461bd2965231b16773782ddc5f1febae`、`6de0734c6d1ee948593e8ebc1d966e5f90a61332996cb27d7ee2ed2cfda8d2ed`。
- **PASS · RET-L2-01、RET-L2-02、RET-L2-03、RET-L2-04 在本次定向范围内均通过。** 第 6 步整体的剩余调用退役和最终迁移图复验仍按总表跟踪。[初审报告](retirement-l2.md) · [总表](../MASTER_TRACKER.md)

## RET-L2-01 · 备份权限退役 · PASS

`0008` 同步移除 `AccountState` 历史迁移状态和现行模型中的两项权限声明，并按数据库别名、`accounts/accountstate` 和两个 codename 精确删除权限。治理仍用用户和组的实际权限判断管理范围。F 空库 `migrate` 后两项权限均不存在。`original` 和 `pre-retirement` 用同一反例分别验证用户直授、组授予随权限行移除，同名 `auth/group` 权限、其余组权限、组成员关系、治理收据和已经登录的会话均保留。非超级管理员对该用户的 `subordinate()` 判定由拒绝转为通过，无权方向仍拒绝。[迁移](../../../../backend/accounts/migrations/0008_retire_backup_permissions.py#L4) · [现行声明](../../../../backend/accounts/models.py#L145) · [权限及会话断言](../../../../tests/r0810_local_backup_probe.py#L845)

两条升级路径同时逐值比较 15 张业务及保留表的既有列。四张已退役备份表仅保留 intent→segment 的内部 FK，删除被历史 intent 引用的会话后，历史行逐值一致。此处已覆盖备份权限造成的治理阻断及向前迁移的会话保持。`observations.manage_grants` 及其他授权退役归第 6 步全量切换。[备份表迁移](../../../../backend/observations/migrations/0025_retire_backup_authority.py#L11) · [升级对账](../../../../tests/r0810_local_backup_probe.py#L976)

## RET-L2-02 · 逻辑备份范围 · PASS

备份改为按现行项目迁移推导的表、列写出 `COPY` 数据条目。迁移记录、Session、旧授权和处置、暂存及导入原件、旧 fixture 表和四张备份历史表均在导出范围之外。函数、触发器及其他 DDL 由目标从项目迁移生成。源库的表列、额外函数或触发器、产品/来源引用、批次和回执血缘先在同一只读 `REPEATABLE READ` 事务内复核。任何已列出的旧授权、处置或原件残留行均使准入失败，之后才创建归档并导出。[表与对象检查](../../../../scripts/r0810_local_backup.py#L143) · [来源和残留检查](../../../../scripts/r0810_local_backup.py#L220) · [导出范围及事务](../../../../scripts/r0810_local_backup.py#L378)

独立 F 复跑中，未知表、函数和触发器，非空历史备份、旧授权条款和处置记录，来源未通过校验的批次、原始值，以及模拟的北京受限 C 和临时全国 L 均在导出回调调用前被拒绝，目录保持为空。采集归档期间另一个连接插入晚到批次，源库最终两批，归档范围与还原结果均为一批。导出中断清掉临时件，合法账本和质量链正常还原。源库函数和触发器比较覆盖名字、绑定及启用状态，定义本体由恢复目标的迁移重建。本结论适用于操作者确认的项目自编 F、审定 F 观测血缘和本机私有文件边界。真实 C/L、H/D 以及真实账户数据的备份适用性仍无本次证据。[拒绝与并发断言](../../../../tests/r0810_local_backup_probe.py#L286) · [恢复路径](../../../../scripts/r0810_local_backup.py#L490)

## RET-L2-03 · 原卷盘点结构的迁移路径 · PASS

原卷收据确认 `observations.0010_online_endpoint_grants` 和 `collection.0008_skipped_schedule_range`。新增 `inventory` 探针停在这两个头，以现有历史迁移构建 F 结构，明确断言这个起点。`samples.0002`、`sessions.0001` 是探针选定的节点，账号字段以历史 auth 表造样。加入一条完成的 A03 Run 和一条待派发 Run、两账户、模拟北京旧批的一批七键七修订七回执、质量记录及旧授权。独立复跑升级到工作树叶节点 `observations.0025`、`collection.0012`、`accounts.0008`、`samples.0003` 等。15 张表既有列逐值相等，51 项既有 PK/FK 目录项和 5 个既有触发器名与启用标志保留，七条逐键 JOIN 和水位相等。对已接收 RunItem 的非法更新返回 `23514`，再次 `migrate` 后快照相同。认证精确读返回自编旧批值并清空私有来源说明，匿名拒绝，研究分析不返回该批。[原卷盘点](../../evidence/CNEMC_DB_INVENTORY.json) · [起点及种子](../../../../tests/r0810_local_backup_probe.py#L478) · [升级、约束及访问断言](../../../../tests/r0810_local_backup_probe.py#L700)

探针在升级后创建两条收藏并验证当前用户只能列出自己的收藏。原卷收据缺少 accounts 迁移头和原有私有对象清单，升级前已有私有对象的逐值保全在这条路径为 **NOT RUN**。两条备份退役专项升级另行覆盖既有会话及治理收据。本轮另两条升级路径分别从 `observations.0019` 和 `observations.0024` 起步。单独以 `observations.0020` 为起点的既有数据快照、实际原卷原位升级、完整 SQL 定义差分和下一版最终迁移图均未验。[收藏与报告字段](../../../../tests/r0810_local_backup_probe.py#L815) · [整改迁移要求](../04_REFACTOR_PLAN.md#3-postgresql-迁移与既有数据保护)

## RET-L2-04 · 私有备份清单与恢复登录 · PASS

`manifest.json` 记录格式、迁移叶节点及文件哈希、表列类型与空值约束、同快照的产品和批次范围、序列状态及逐表行数和 SHA-256。备份返回最终归档字节数和整个文件的 SHA-256。恢复要求原 SHA-256、模式 `0600` 的独立常规文件和守卫确认的空库。应用当前迁移后，对照结构、版本、条目集合、逐表数据、批次范围和来源。正向 CLI 演练成功，坏包、换入另一份有效 F 包、符号链接、非私有文件和非空目标均被拒绝。[清单写入](../../../../scripts/r0810_local_backup.py#L392) · [整包验证](../../../../scripts/r0810_local_backup.py#L452) · [恢复校验](../../../../scripts/r0810_local_backup.py#L490)

实际恢复两账户、零会话及一条 AQI 修订。独立 SQL JOIN 对齐该修订、操作者、Run、Item、Batch、Receipt 和质量记录。恢复目标内改用两账户分别向 Django 登录接口提交 CSRF 和凭证，新建会话后可以读取各自收藏，读取对方详情返回 `404`，匿名读取和携带备份前有效 Session 的请求返回 `403`。本次私有资源实测范围为收藏。SavedQuery、ExportTicket、聚合及完整浏览器恢复流程 **NOT RUN**。[登录和所有权断言](../../../../tests/r0810_local_backup_probe.py#L164) · [恢复 SQL](../../../../tests/r0810_local_backup_probe.py#L198)

## 独立验证

四种命令均以前缀 `env PYTHONDONTWRITEBYTECODE=1 .venv/bin/python tests/r0810_local_backup_probe.py` 运行。进程均退出 `0`，仅有 Django 提示隔离环境缺少 `/app/staticfiles/`。已有收据与复跑的断言结果相符，正向 ZIP 的实测大小为 22870 字节，已有收据为 22863 字节。

| 参数 | 独立结果 | 已有 F 收据 |
| --- | --- | --- |
| 无 | PASS，空库、21 项备份和隔离恢复场景 | [backup-v1](../../../../tmp/r0810-retirement-f-backup-v1.json) |
| `--upgrade-from original` | PASS，`0019`/`0010` 历史应用结构 | [original](../../../../tmp/r0810-retirement-f-original.json) |
| `--upgrade-from pre-retirement` | PASS，`0024`/`0012` 退役前结构 | [pre-retirement](../../../../tmp/r0810-retirement-f-pre-retirement.json) |
| `--upgrade-from inventory` | PASS，`0010`/`0008` 盘点结构 | [inventory](../../../../tmp/r0810-retirement-f-inventory.json) |

守卫仅使用已缓存镜像、无网络容器、tmpfs 数据和任务自有 Unix socket，结束后清理实例。标准真实卷、外源、既有实验实例与最终提交全量回归均为 **NOT RUN**。[隔离守卫](../../../../scripts/verify_s06.py#L174) · [探针入口](../../../../tests/r0810_local_backup_probe.py#L1052)
