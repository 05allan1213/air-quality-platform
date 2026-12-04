# V4 最终迁移及备份退役：独立定向 L2 复核

审查会话 `/root/archive_followup`；Coverage: targeted: ARCH-L2-01、ARCH-L2-02。基线为 `fe0752e00413` 后含 `observations.0028` 的工作树。独立 pytest 使用只读源快照 `e236231f79ff`；运行期间共享工作树仍在变化，本报告不为最终提交背书。两个原运行时发现均 **PASS / resolved**。

- **ARCH-L2-01 · resolved**。核对旧签发路径：V3 `s05.csv.v2` 对有数据的票写入各组非空授权依据，V4 v2 仍用相同 CSV 列版本但依据固定为 `[]`。旧签名通过 v1 格式或 v2 非空依据辨认。下载先以本人及同域查票、锁票并复核活动会话；旧票过期 `410/expired`，未过期 `409/method_changed`，不解释父组、不检查数据资格、不重算、不提供附件。另一账户和跨域为 `404/not_found`，旧会话世代为 `403/not_authenticated`。[独立 72/72 PG](../../../../tmp/s06-evidence/s06-b2b721b5cec0/pytest.json)：包括迁移前写入两种旧票、状态与元数据前后相等、原会话及守卫函数未被调用；新票仍校验实际来源资格、输入、格式、期限、会话与 CSV 字节摘要，覆盖相邻并发反例。
- **ARCH-L2-02 · resolved**。`0026` 冻结 UseGrant、DispositionJob；`0028` 对备份段、权威事件、主体、恢复意图和 FixtureGrant 使用同一 PostgreSQL 语句触发器。独立无网络冷库 `s06-f14d0cd3c8ab` 核对 7 张表可 `SELECT`、触发器均为活动常规语句模式；覆盖空 `INSERT`、`UPDATE WHERE false`、`DELETE WHERE false` 及带各自归档 FK 子表的 `TRUNCATE`，28/28 返回 `SQLSTATE 55000`。首次单表截断 UseGrant 被历史 FK 提前拒绝；将对应归档子表列于同一语句后验证了触发器本身。备份白名单纳入七个保护触发器并排除归档表数据，恢复不截断历史表；内容非空的旧归档库拒绝整库打包。

另独立复跑 `tests/r0810_local_backup_probe.py` 的 `inventory`、`original`、`pre-retirement` 和实备实还原，均通过，与实施收据的结果一致：[原盘点形态](../../../../tmp/r0810-0028-inventory.json)、[原末端](../../../../tmp/r0810-0028-original.json)、[退役前](../../../../tmp/r0810-0028-pre-retirement.json)、[F 还原](../../../../tmp/r0810-0028-restore.json)。库存形态保留 51 个关联/标识及七组观测血缘与水位，仍只允许北京旧批的认证精确读。两条后期路径保留历史段与恢复意图内部 FK，允许删除原会话而不改历史行，复迁移无漂移。实还原对账血缘、会话不入包、普通新登录及两账户收藏隔离；受限批次、临时样本、非空目标、损坏包和替换包均拒绝。

第 7 步待同步的文案：复核时 `docs/api/openapi.v1.json` 的 `downloadExport` 描述及 `docs/frontend/CONTRACT_BASELINE.md` §6.5 仍以“当前仍获权的旧 v1”为主，未覆盖旧授权签名的 v2 票及两种旧票过期/重建的优先顺序；实际 403/404/409/410 响应结构已在 OpenAPI。该文案差异不改变本轮对原运行时发现的处置。

**NOT RUN**：真实标准卷、真实 H/D 备份、旧 V3 签认备份包恢复、跨迁移指纹恢复、最终双仓和整仓回归。现行 F 还原显式要求相同迁移和结构指纹；本次正常数据库语句探针不声称防止特权 DBA 更改 DDL 或关闭触发器。本会话只写本报告，不改业务代码、进度或 Git。
