# A01 边界定向独立复核

2026-12-04 08:15 UTC 取证。读取 `progress.md`、完整 `MASTER_TRACKER.md` 后，对 `fe0752e` 后共享工作树和既有收据做定向只读复核。**结论：A01-L2-06、07、08 定向 PASS；北京旧批精确读定向 PASS（F）；A01-L2-03 的常规库隔离、数据库时限及受监督退出已分别验证，撤销与已构造查询的竞争仍开放，真实双窗回收待收据。**

## A01-L2-03：撤销竞争仍开放（P2，静态）

- `backend/observations/national_source.py:40` 验证本次 systemd cgroup、私有目录、`arm-request`、PG 专用 Unix socket 和只读锁身份。不在该环境时，`registration.py:59` 拒绝实源资料登记，`national_source.py:143` 从发布关系排除该资料；`collection/admission.py:157` 依赖同一关系准入。SQL 另核库、角色、本机 socket、实例和锁标记、低权限角色及 `clock_timestamp() < 2026-12-04 12:00 UTC`。Run 和 Batch 保留来源版本。样本限 07:00/08:00 UTC 两个源时次，预留拒绝同窗第二次；处理只写 AQI 且不保存原始响应，研究入口不提供样本导出。
- **PASS（F，实际 PG）**：`tmp/s06-evidence/s06-01b761c25226/pytest.json` 17/17。常规库即使已有同名资料和计划 Run 也不能登记、准入或读到样本。`tmp/s07-evidence/s07-b-c2d878136291/result.json` 则使用实际监督单元、socket-only PG 和自编 F 响应，零外部请求，认证全国、精确读和账本先有样本，改错误 DB 标记后关系不命中；在 SQL 中注入截止时刻，先前构造的关系亦不再命中，三个 HTTP 入口拒绝记录；提前撤销 `arm-request` 后，新查询和三个新 HTTP 请求也没有样本。注入只替换 SQL 时钟表达式，并非真实运行到 12:00 UTC，也不是实源采集。
- **仍有静态反例**：`publication_sources()` 只在构造 QuerySet 时由 Python 检查 `arm-request`；已构造的 SQL 不含提前撤销条件。现有探针 `scripts/r0810_sample_boundary_probe.py:127` 在截止时复用 `visible`，但撤销测试（`:131`）换成了新 QuerySet。在未到期的隔离 PG 中，查询构造后移除 `arm-request`，再执行尚未求值的旧 `visible.filter(pk=run.pk).exists()`，原 DB 标记和时钟仍满足，按代码仍可命中。正常监督停止会关闭服务和数据库，此处不主张存在跨机器访问或真实样本泄漏。若“复核即回收”要求在 PG 拆除前立即停止读取，最小复验应同时覆盖撤销前构造、撤销后执行的关系；让撤销和截止同在 DB 查询执行时生效即可覆盖该反例。

## A01-L2-06、07、08：定向通过

| ID | 处置 | 证据范围 |
| --- | --- | --- |
| A01-L2-06 | **PASS**。执行发现和登记在建 Window/Run 前共用 `check_sample_trigger()`，Worker 与重试再次限制，和审阅入口分离。 | 两份隔离 PG 收据 `s06-01b761c25226`（17/17）及 `s06-b288bb954896`（18/18）都列出 `test_source_sample_is_scheduled_only_before_ledger_entry`。覆盖认证 HTTP 的 manual/review/backfill 返回空发现或 403、没有 Window/Run/投递，以及 F 的计划准入、首次预留与取消重试。以 F 身份触发样本规则，未用真实样本或真实 Beat。带真实样本卡的 F 探针另外验证计划登记。 |
| A01-L2-07 | **PASS**。选最新来源事件前过滤 Run，混窗视图去除受限 Run、全窗 E/结果及前序；合格事件不被较新的限频失败覆盖。 | `backend/observations/source_status.py:65`、`backend/collection/queries.py:277`、`:367`。`tmp/s07-evidence/s07-b-cb519158d9b4/V01/result.json` 的 PG/Redis/Worker 回环 F 在同窗注入 Run，验证 Session 全国结果和事件时刻不变；混窗管理员明细及拒绝受限 Run 由 `read_window()` 域调用验证，不当作混窗管理 HTTP 或实源测。 |
| A01-L2-08 | **PASS**。唯一原始贡献按 revision FK 检查，不按产品筛掉竞争方；纯 A01 台账亦按 `publication_receipts` 计算 V 和首次观测，O 保留原到报，保留原回执供复核。 | `backend/observations/projection.py:53`、`backend/collection/queries.py:98`、`backend/collection/s07_admin.py:587`。同一 F 收据的 `authenticated_pure_window_and_trends` 四项均真。`scripts/r08_l_chain.py:510` 通过认证 HTTP 核对纯窗详情、趋势 O/V/首次观测，以及全国列表、图点、逐时、精确读；追加同产品及跨产品原始回执分别隐藏歧义值，两次改为 `duplicate` 又恢复。管理断言在注入坏 Run 前执行，故确实是纯窗反例。 |

## 北京旧批：精确读定向通过（F）

`backend/observations/queries.py:99` 只接受原北京 A03 Run UUID、2026-11-22 09:00 UTC 时窗、原抓取时刻、未处置/未重打标签的 Run/Batch、接受的同城同指标 RunItem、唯一 `first` 和当前非候选初始修订。`queries.py:293` 仅在 `purpose=display` 的精确入口且普通贡献缺席时启用，屏蔽可选源字段；其他读模型及管理账本走各自的普通批次关系。Compose 和宿主默认仅发布回环端口；该精确查询本身不另判来访地址，结论限 README 所述本地部署。

**PASS（真实 PG、自编值）**：`tmp/s06-evidence/s06-49a972358255/pytest.json` 15/15，其中 5 项专门覆盖旧批：匿名拒绝、具名精确读成功、重复到报不改变原始归属，错误 Run/抓取时刻、竞争原始回执、无回执均无结果；目录、研究、CSV 不开放。`tmp/s06-evidence/s06-4abd4dbe90c5/pytest.json` 33/33，另含原批不开放新版运维台账的反例。**NOT RUN**：真实旧卷原位升级、逐键与库内旧目录有效期回读；F 不证明真实七键仍与旧库迁移前的 PK、时态、单位、修订、回执一致。

## 有限样本监督退出

- **静态**：`scripts/r0810_live_national.py:763` 用 systemd `RuntimeMaxSec`、`KillMode=control-group`、私有 `RuntimeDirectory` 和 `ExecStopPost`，不依赖 Python 主进程 `finally`。正常完成第二窗后停 Beat/Worker，随上下文关闭 WSGI、Redis 与 PG。退出回调核对进程、按实例及容器配置识别 Docker 资源、回收锁、浏览器及本地暂存目录，要求无剩余才把 `supervised-cleanup.json` 标记 PASS 和写入 `completed_at`。这是独立于 `result.json` 的退出证据；浏览器工作目录在对应的 `RuntimeDirectory`，脚本只留计数和时次，不录截图与行值。
- **PASS（隔离探针）**：`s07-b-c2d878136291/supervised-cleanup.json` 是写入 F 前述样本后的正常退出，08:10:04 UTC 检查无残余。`s07-b-192f2a9cc480` / `s07-b-13e8d0de2bec` 的退出收据分别记 `timeout` / `signal` 且无存活进程、Docker 对象、锁助手、私有目录或意外路径。两者不证明含实源样本时的异常退出，不证明 Docker 失联或宿主中断后回收；现有回调没有后续自动重试。不能用 `result.json` 里的 PASS 代替回收收据。
- **真实样本**：本轮检查 `s07-b-f1cbfb78e3d5/first-slot-stored-recheck.json`（07:49:37 UTC，`stored_only`）只证明 07:00 UTC 样本的 SQL、Session 和正式页面对账：338 条关联、338 城/点、原始字段/未定位/截断均为 0，分时 232/338。**NOT RUN（本独立复核）**：第二自然时次及该实例的真实清理收据在取证时仍未完结。须从该实例自己的最终 `result.json` 和 `supervised-cleanup.json` 分别签收；预留与 Worker 收据也不等同于独立线上请求日志。来源的长期归档、复用或公开展示不由本复核授权。

本复核未执行采集、未重跑测试、未操作在途服务和标准卷、未改业务代码或 Git。关键文件 SHA-256 前 12 位：`national_source.py:bcece82359bf`、`queries.py`（观测）`3d00e1e7c010`、`projection.py:988b1e91525c`、`source_status.py:de1de1362809`、`s08_management_catalog.py:15e1c2aa4b05`、`queries.py`（采集）`7c56e822a09e`、`s07_admin.py:6c370c6984c5`、`r0810_live_national.py:ec58792dcf81`、`r0810_sample_boundary_probe.py:98e17a4dcdd0`。
