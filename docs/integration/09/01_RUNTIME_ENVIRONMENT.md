# 09.1 本地持久联调环境

**20:09 北京时间：按要求停止验收，恢复常规采集配置。** 只从基础四份 Compose 恢复 `worker-cnemc`，不构建、不拉取；临时见证环境变量和私有 tmpfs 已消失，正常历史暂存挂载仍在。Worker 回到镜像 `43d86a7f…` 且 ready；保持恰好一个 Worker、一个 Beat。切换前 SQL 核运行/重试、窗口、导入和暂存均为 0，三个队列和两个未确认计数均为 0，下一正式任务为 20:24；其余五容器 ID 和启动时间未变。未读取或复制临时密钥、未删除业务数据、未停正常计划。收尾记录 `~/.local/state/air-quality-s09/evidence/acceptance-stopped.rtbOQh/`。下面各版记录均为历史。

**18:54–18:55 北京时间，逐个换服务。** A07 Batch 63 的在途 Run 结束后复核三类业务占用均为 0、下一调度 19:30。先只换 Worker 至 `sha256:306b0f06e6c9a5d8757b1b829dd80ac056ba7e9a847f4b9c718b01946e9d1b7a`，源见证器与 `s06-3fb77f8dcf16` 定向冻结代码一致。沿用隔离网络/出口/队列、原 staging tmpfs，追加应用 UID 私有 tmpfs `/run/aq-s09-witness`；随机密钥只存在该 tmpfs 且不输出。核 readiness、唯一消费者与唯一 Beat；其余容器 ID/启动时刻未变。此为**限时采证**，临时配置仅由当前操作者在基础 `s09` 清单末端叠加仓外 `-f "$HOME/.local/state/air-quality-s09/witness-worker.yaml"`。在三个自然窗采证完成前不要重建 Worker（tmpfs 内容不会跨容器保存），不要重发请求。仅待 19:30/19:40/19:49 自然窗口，收据占位和镜像验证不等于已作源字段对账。

随后只换 Web 至 `sha256:43d86a7f1e1f93d1b46eea2449f509f54dd032ad27b9c78d1c35804ee239a757`、只读挂载 `site-query-products.cdlI6e`、首页 HTML `bbc62908ff439bec044c6dfbd4c93a63123b0442a11b4f4fee3e5f41882eaae2`。201 个文件核对、Web/PG 就绪，其余五容器身份及启动时间均未变，基础 `compose.env` 已同步。Beat 仍 `e6b8d95e…`，没有迁移。收据 `/tmp/aq-s09-witness-reviewed.5T6290/`、`/tmp/aq-s09-product-picker.eLoOaz/`。

**18:25 北京时间，M08 审计串行版。** 本地 Web 镜像仍 `017c5294…`，只读挂载 `site-m08-audit.1gQZBz`；实取 `/app/login` SHA-256 `ceb7cadfa085f4110a2d440d9c2ba4643b999b29c92638fb7eb46df67c9e0b9b`。201 个文件核对、Web/PG 就绪，非 Web 五个容器 ID/启动时刻均未变，仓外配置已同步。构建和切换收据 `/tmp/aq-s09-m08-commit.vJ4lIu`；[Job 5 审计与原认领查询](evidence/admin-operations.md)在此版通过。

**18:17 北京时间，M03 留存版上线至本地联调实例。** 仅重建 Web 容器，镜像仍 `017c5294…`；只读挂载 `site-station-retained.k5ESw4`，实取 `/app/login` SHA-256 `d743d200c03c3f38c2365f7f30f9a726d8e85bb9e7b78a21a7c29761fac5111d`。挂载的 201 文件逐件与已验暂存树 real 构建相同；五个其他容器的 ID 和启动时间不变，`/health/ready/` 返回 Web/PG ok，仓外 0600 配置同指新目录。采集继续，不做迁移。收据 `/tmp/aq-s09-retained-rollout.3QRswE`（前次守卫未收到 SQL 结果即退出，未换版）。

**17:49 北京时间，仅换 Web。** 宽目录限块版镜像 `sha256:017c52948355376462c82b4af7b0615fbbfd7346cf29e9d622ccb4359985f14e`，镜像内 `discovery.py` SHA-256 `4872957d…`、OpenAPI `0cb40445…` 与仓库相同；原门控版 SPA 保持只读，实取 HTML 仍为 `5ab2721d…`，Web/PG 就绪。没有重启其余五个容器，未做迁移。收据 `/tmp/aq-s09-wide-rollout.2UYwfM`。

**17:39 北京时间，仅换 Web。** 站址深链版镜像 `sha256:f44a5d02d45764c46c841ddecff3ef602c9b81a6f83432b0311328a634a7a94f`，已核其 OpenAPI 和 `discovery.py`。仓外 `site-query-gate.jLKe6g` 只读挂载；201 文件与冻结清单完全匹配，实取 `/app/login` SHA-256 `5ab2721ddd63d83cb318cba04e21adb58ee1d71f725aff58857b0366a90e2730`。Web/PG 就绪，五个非 Web 容器身份不变，私有启动配置仍为 0600。仓外回执 `/tmp/aq-s09-query-gate-rollout.cP18ZT`。此镜像**不含**后续宽目录分块候选。

**16:49 北京时间，只换 Web。** 逐时读取源码及两仓 OpenAPI 与镜像 `sha256:7704f19a4c3af98e51772fdad02d536d9f8950fe0b19d4c38d490fc6eab693c2` 逐文件一致。`site-sessions-final.vgQWIw` 全部 201 个文件通过冻结产物清单核验，Web 只读挂载；实际 `/app/login` 的 SHA-256 为 `849d47cf181b67e23617b238a15d243911d5fd18a85e84bf6378d5390814cd3d`。探针 Web/PG `ok`，五个非 Web 容器 ID 未变，仓外 0600 配置已同步。Worker、Beat 仍为 `e6b8d95e…`，数据库仍为 `0015`。未停采集、重建卷或重启其他服务。

**16:11 北京时间，仅换 Web。** 镜像 `sha256:f56387bfaa045127d780cbd117c2bcd56d31b9fbc47a68c27b931882d5d775e5` 内的 5 个读锁模块及 OpenAPI 逐文件吻合；只读 `site-study-integrated.ngKA5y` 和 `dist-real.sha256` 一致。HTTP `/app/login` SHA-256 `6f59b92b8ffbfe0fee4394cb84cb7b306e5ebbcbbda1e31981c68a14f7bfc604`，Web/PG 就绪，非 Web 五个容器 ID 不变，仓外配置同步、模式 0600。[双站表单和弹窗真实读数](05_FRONTEND_ACCEPTANCE.md)已在这版验证。

**15:34 北京时间，Web 仅换 SPA。** 镜像仍为 `45041beb…`；`site-paired-values.63U8Rs` 已按冻结清单逐文件匹配，HTTP `/app/login` SHA-256 `8a37800c1f70e7c34dedea7cae51e026c3785098f4f688e7d5637eda627399a9`。`/health/ready/` 返回 Web、PG `ok`，非 Web 五个服务的容器 ID 不变，仓外 0600 配置已同步。包含配对操作数修复，不含后来扩展的城市统计目录或跨引擎修复。

**2026-12-05 15:19 北京时间，仅换 Web。** 目录两模块及 OpenAPI 散列与镜像 `sha256:45041beba6d24025dd8161abb5741a36d07c0de4a04e5b0ab094b0e06c984bda` 一致。real 挂载 `site-study-station.tltvjz` 逐文件匹配已验产物；HTTP `/app/login` 与 `index.html` 均为 `e94603f703d78aa33a1e9e1942cd13524bbed8eb71e94721b446652f58786672`。Web、PG 就绪，专用 Worker 与唯一 Beat 沿用 `e6b8d95e…`。两者不需目录读取更新。

**2026-12-05 14:20:38–14:21:07 北京时间，应用更新，无迁移。** Web、专用 Worker、唯一 Beat 使用 `sha256:e6b8d95e23e6c38f1585b631d9d1b67742ae2565468ad9bd0b36f075c8379d94`；只读 `site-daily-csv-r2` 与 `/app/login` 入口 SHA-256 同为 `ae9cd9b0cdfc1ce9e627bae8b70009cdabbb51df5469c4ebae07e4fd071ce246`。采集代码、A10 诊断和备份器共 13 项的镜像/工作区散列一致。按下述空闲切换顺序执行，先前构建退出 130 未影响服务，重建退出 0。启动探针及 Worker 订阅初次未就绪，实际通过后才起 Beat。`0015` 不变；切换前后 189,995 个小时单元、436 个日报单元、191,576 条回执、33,646 条城市修订、135,655 条站点修订数量和身份汇总一致。深圳 D、两种 CNEMC D 及 UCI H 分产品计数亦一致。PG、Redis 和网关的容器 ID/启动时刻不变。收据 `/tmp/aq-s09-a07-rollout.MecPKu`。应用就绪不代表下一自然窗已经成功。

**2026-12-05 13:21:56–13:22:32 北京时间，`0014→0015`。** 隔离 `s06-18364e170470` 先验证有库存的升级、反向和再次升级。实际实例收据 `/tmp/aq-s09-a06-rollout.EzcwO5`：无在途 Run、窗口 owner、导入、队列及预取任务时暂停唯一 Beat，然后替换 Web 与专用 Worker。`migrate --noinput` 仅应用 `0015_rolling_city_reports`。前后 176,486 个小时单元、338 个 A02 日报单元、177,969 条回执、31,175 条城市及 124,519 条站点修订一致；深圳 5 条日报和 UCI H 1,152 条修订的身份汇总亦一致。PG、Redis、网关的 ID/启动时刻未变。Web/PG 探针及唯一 `worker@local` 的采集队列就绪后才恢复 Beat；三者镜像 `sha256:97e4597a557e76ce935821f5ef225453106959ff60ad4976f5d43e3f8f994c05`。此次 SPA 未换。写入 A06 后不倒退触发器，在现有 schema 上前向修复。

**北京时间 12:27，`0013→0014` 已切换。** `tests/collection/test_cnemc_migrations.py` 在隔离 PG 用 `0013` 的模型写入 F 小时 RunItem 及回执，升到 `0014` 后比对 8 条关联记录、原主外键和小时键；新日字段为空，错用日键被拒，`s06-278bf7873774` 2 PASS。真实切换于 12:26:58–12:27:29 完成。切换前后 162,906 条小时单元、164,051 条回执、28,464 条城市修订和 113,312 条站点修订计数与 ID 校验和一致。Web、专用 Worker 和唯一 Beat 均为 `sha256:f4aff175d62989bb919e76548a15fdee525b398ef1c6ed57f2445cd0788ab8cc`，PG/Redis/网关 ID 和启动时间不变；SPA 沿用 `site-study-catalog-r1`。换版期间探针和队列订阅首次尚未就绪，重读通过，才恢复 Beat。原独立会话 `/root/data_baseline` 只读核消费者、PG 调度锁、12:30 A03 自然 Batch 40，`L2-09-A02-01 resolved`。原收据 `/tmp/aq-s09-a02-rollout.34sJKt/`。受控切换不等于持久业务库整库还原演练。

**A02 / `0014` 应用切换顺序**（执行记录另列）。旧 Web、Worker 和 Beat 均不识别日报契约，不能在旧消费者可收到 `s03.collection` 消息时启用 A02。等离下次自然调度有足够间隔时，仅停 `aq-s09-business` 的 Beat。核业务账本无 `pending/running` 或待恢复 Run、无活跃导入及窗口所有者，核本实例唯一采集 Worker 订阅的队列、活跃/已预取任务及 Redis 待取数。存在在途任务时先让它自然完成，不能清队列或手动重发。随后停本实例旧 Worker/Web；保持同一 PG、Redis、网关与卷。用同一已构建镜像执行迁移，核 `collection.0014_daily_runitem`、时维触发器及原小时库存数量/时间键，再启新 Web 与专用 Worker。核只有新版消费者、Web/PG 就绪和原数据可读，最后恢复唯一 Beat。首条日键写入后旧 `observed_at NOT NULL` 不再成立，不倒退 `0014`；禁用有问题的日报计划并在该 schema 上前向修复。

**05:55 更新**：Web 后端镜像同 05:22，前端只读挂载换为 `site-study-catalog-r1`。`/app/login` 和产物入口 SHA-256 同为 `f448c920475f96243799edcbc2d57eeee9c0adbc487f2e0bb82ecec5c8b96d1c`。Web/PG 就绪，专用 Worker/Beat/网关/PG/Redis 的容器 ID 不变；仓外启动配置同步、0600。

**北京时间 05:22 运行版。** Web 镜像 `sha256:376b038330011c8b603bf4c0c1591b6e7f93936076b68c29603667b1359d491f`，只读 SPA `site-favorite-scope-r1`；从 HTTP `/app/login` 取得的入口 SHA-256 与产物一致：`2806ec2f7480889ce494cf11f1e791933095d6fd23c84787161663dc6414f13f`。Web/PG 探针均 `ok`，仓外 `compose.env` 已同步且权限 0600。与换版前相比，Worker、Beat、PG、Redis、网关容器 ID 不变。05:05 的 Web `8832f880…`、`site-hourly-switch.uYZp78` 对应 Product 3 默认趋势收据；二者不是同一构建。

**运行基线**：前端 `7b86b724`，`VITE_API_MODE=real npm run build` 的独立产物。后端 `2873cff` 加本次 `config/spa.py`、`settings.py`、`urls.py` 及 `compose.s09.yaml`。Compose 镜像构建清单 `sha256:03646c54585ac148dcf565581b17a29358438144ba7cf59864122eb77d97e11f`。以下是本轮运行时结果，不是最终版本验收。

| ID | 检查与预期 | 实际结果 |
|---|---|---|
| 09.1-01 | 新项目仅用自己的卷和 Redis，迁移成功；不启动旧卷 | PASS。`aq-s09-business`、`aq-s09-business_pgdata`。初始 SQL：`aq_s09_business`、非默认应用属主 `aq_s09_app`、PostgreSQL 16.16、public 表数 0；Redis DBSIZE 0。迁移容器正常退出 0。|
| 09.1-02 | real SPA、Django 和静态资源同源，Beat 身份可核 | PASS（启动）。Web、`worker-cnemc`、Beat、专用网关、PG、Redis 在运行。Beat 使用 `config.scheduler.ObservedScheduler`，未启动普通 Worker。`http://127.0.0.1:8099/health/ready/` 返回 Web/PG ok；`/app/login` 返回包含 real 构建入口的 HTML。此健康端点不证明上游采集。|
| 09.1-03 | 浏览器公开注册、登录、刷新；缺失 CSRF 的写操作被拒绝 | PASS。Chromium 通过实际注册表单 201、登录表单 200；Session Cookie 为 HttpOnly，登录后 CSRF 轮换，`/api/v1/me/` 返回当前注册用户，刷新之后仍为 200。省略 CSRF 的退出 POST 返回 403 `csrf_failed`。无业务响应注入、跨源请求或页面未捕获异常。|
| 09.1-04 | 前端的路由回退不得接管 API、探针、Admin 或不存在的静态文件 | PASS。`tests/test_s09_spa.py` 两项通过，覆盖 HTML 与 JSON 内容协商、旧入口、深链、静态文件字节、404、非读取方法及不完整产物；Ruff lint 和格式检查通过。这两项未连接业务库。|

**当前实例操作**（后端仓库根执行）。凭据仅在仓外私有目录，不输出完整 Compose 配置；`site/` 为已构建前端，`beat.lock` 是 PG 与 Redis 登记实例的一部分。

```sh
s09() {
  docker compose -p aq-s09-business --env-file "$HOME/.local/state/air-quality-s09/compose.env" \
    -f compose.yaml -f compose.offline.yaml -f compose.cnemc.yaml -f compose.s09.yaml "$@"
}
s09 ps -a
curl --fail http://127.0.0.1:8099/health/ready/
```

`CNEMC_MODE=off` 是本次启动检查的实际配置；本收据不证明持续采集。不要用 `down -v` 回收本业务库。专用 Redis 重启会丢失内存身份标记，须按[运维手册](../../operations/S07.md)核对实例归属、新代次并重新登记后启动唯一 Beat。原标准卷继续就地保全，不做全卷复制。

**09.1-05 应用层换版及受控停复：PASS（不是数据库灾备演练）。** 实例随后切为 `periodic` 并取得 A01 首窗。在到期窗口之外，先核零在途 Run、零导入和暂存，再停止本项目的 Beat/Web/Worker。用已构建镜像 `sha256:7f12900f40d41374d99dc75117f2f187878e71ed7a5f402f8c9a5c1ed795913d` 分别 `s09 up --no-deps -d web worker-cnemc`、健康就绪后 `s09 up --no-deps -d beat`。重启前登录的同一普通会话在换版后 `/api/v1/me/` 仍为 200，精确查询首窗仍为 338 城；SQL 为 2366 个修订和 2366 条回执，无重复写入。PG 的 `pg_postmaster_start_time()` 为 2026-12-04 15:41:06.956391 UTC，Redis `run_id` 及 PG 代次前后不变。12 月 5 日北京时间 01:02:46，以具名诊断用户读取 `/api/v1/admin/operations/health/`：Web、PG、Redis、Worker、Beat 均 `ok`，Worker 在 `s03.collection` 的订阅、消费时间和 Beat 心跳均晚于换版。后续自然调度连续性单列。
**当前运行版本（12 月 5 日北京时间 01:51 核实）**：`aq-s09-business-app:local` 镜像 `sha256:69cb54896ee39caa565b658691e9a7e0c6dbcebd78e0928352b5618dd35665de`；Web 只读挂载仓外 `site-m01-focus-r1`。项目 Web、专用 Worker、单 Beat、PG、Redis、网关在运行。首轮换版后 01:40 自然调度，重试成功入 Batch 3；第二次换版后同一实例执行 A04 入 Batch 4。未替换 PG/Redis 或清理旧观测。

**M10 Web 验证版**：02:22 再次核 Web 与 PG 就绪；Web 镜像 `sha256:aaa264105eeb471b534e7ba14dce170f7e336c435a810a6f7664dbcd4bf99cc7`，挂载 `site-m10-r4`，`index.html` SHA-256 `cf93599f4ca65e311e335bc61cf24bc643582df209cb3ae171109aef67c01aff`；上述 `s09` 函数所用仓外 `AQ_SPA_BUILD` 已同步。此轮仅替换 Web，没有停 Beat/Worker/PG/Redis。Worker 与 Beat 仍运行 `69cb5489…` 版采集代码。
**12 月 5 日 02:56 本地运行版**：Web `sha256:35dd8a9fe61da9f83ad88505e6667dd9a31b6eb989f7502b29ad459c38c092e0`，real 产物 `site-daily-r2`，入口 SHA-256 `d63da7543e6818146bd6f5ddcce1939b93fa77152b8072a21f8c4794d7c45184`。核 `docker inspect` 与 `/health/ready/`，已同步仓外 `AQ_SPA_BUILD`。`s09 build migrate` 只构建共用镜像，不执行迁移；`s09 up --no-deps -d web` 才换 Web。Worker、Beat、PG、Redis 均未换。

**03:32 核实**：Web 仍为 `35dd8a9f…`，只读挂载 `site-governance-r4`，`index.html` SHA-256 `3a3d3b2f48481e1eb300b39210d3025ed793e015f310c2d4e82b50653bc7964a`。仓外 0600 的 `compose.env` 仅同步 `AQ_SPA_BUILD` 一行，不必为此重启 Web。Worker/Beat 的采集代码仍为 `69cb5489…`。

**04:00 换版**：仅重建本地 Web 容器，镜像仍为 `35dd8a9f…`，挂载 `site-governance-r5`，入口 SHA-256 `d2c5c5dccde5c1ce834f9853a90e20c1a4ad20a741d4c006f12adb1087dce67d`。仓外启动配置同步。`/health/ready/` 返回 Web/PG ok；同一 Batch 12 与原事件 452 可经网页回读。没有停 Worker、Beat 或替换数据卷。

**09.1-06 旧结构迁移：PASS（隔离 F）。** 后端根 `env -i HOME="$HOME" PATH="$PATH" LANG=C .venv/bin/python -B tests/r0810_local_backup_probe.py --upgrade-from inventory`，退出 0。由原盘点所见 `collection.0008`、`observations.0010` 演练至 `0013`、`0029`；15 张表计数、51 个主外键、7 条血缘与水位、5 个触发器保持，已接受单元不允许改写，二次迁移不变。模拟旧北京批仅认证精确读可见，两账号收藏仍隔离。[完整收据](evidence/inventory-upgrade.json)，`/tmp/aq-s09-inventory.rBRUGE/input.sha256` 所列迁移与探针在执行前后完全一致。原卷未启动、复制或变更。

**恢复时区分停机与数据丢失。** 普通停机前先核已无在途 Run、导入和暂存，并留出距下次调度的安全间隔。保留 PG/Redis 和卷，只暂停本项目应用时用 `s09 stop beat web worker-cnemc`；恢复时先 `s09 up --no-deps -d web worker-cnemc`，就绪后 `s09 up --no-deps -d beat`。用上方探针、具名健康页、已知批次及下一次自然 Run 分别核验；不要手动重发已受理的请求。Redis 被替换或身份标记丢失须先按 S07 手册核实例，不能启动第二个 Beat。业务卷丢失是另一种情况：现行受控备份器只接受其识别的 F、UCI 与深圳资料，混合正式 CNEMC 的本业务库没有整库还原收据。不要绕开拒绝或用旧卷冒充本实例；保全现有介质，另建空实例后核来源、身份及备份范围，再决定可恢复的批次。已取证的恢复限[隔离 F](07_EXCEPTION_RECOVERY.md)。
