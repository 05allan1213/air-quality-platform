# 09.7 异常处理与恢复

**09.7-SRC-03：自动重试后新时次可见，隔离 PASS。** `scripts/s09_source_outage_browser.py --scheduled-retry <real构建目录>`：`s06-4be09be905ff/V01/scheduled-source-retry.json` 及 `station-retry-previous.png`、`station-retry-recovered.png`（本机 `tmp/s06-evidence/`）。预置旧 F 库存 18:00 先从 M03 读到；19:00 新窗由原 Beat/Worker 实际触发，首请求 503、无批/RunItem/首次回执，按原生退避自动派 attempt 2、同 job/window、predecessor 正确。后继收到 200，新批有 7 个清单单元（3 accepted / 4 absent）、3 条首次回执；真实 API/页面显示新时刻、新修订和有效 CO=0，不重发命令。原主动复查分支 `s06-f7c885341d23` 单独通过。不是实源 503；隔离资源正常回收。

**09.7 初验范围。** 隔离真实组件已覆盖不可连、超时、429/503、错形/空包、缺测/真零、队列及 PG/Redis/Worker/Beat 的停复，恢复归档分别有 F/D/H 收据。M03 同窗主动复查 200→503→200 的未知时效留存闭环通过；隔离 `503→自动后继→新时次观测→M03` 已独立通过，不将主动复查、既有 A07 自然恢复或 F 状态注入冒充该完整链。没有对正式来源造故障。

**09.7-SRC-02，断源而库存仍可读：** [隔离来源→真实 Worker/PG→真实 M03](evidence/browser-faults.md#097-src-02回环来源-503--m03-读取库存--同窗恢复复读)保留修前失败和修后证据。`s06-0098ecbc725b` 验来源 200→503→200，真实接口保持有效 CO=0、原时刻/署名和 `freshness=unknown`；页面在故障期说明「保留上次有效观测 · 时效未知」，恢复后撤下。若服务端明确返回 `stale`，另有浏览器注入断言区分「有效」质量与「陈旧」时效。未用人为阈值将未知改成陈旧，没有向真实源注入故障。

## 09.7-A07-01 实际写入中断（部分恢复）

**后续自然窗 PASS，历史缺口仍在。** 新 Worker 完整落库 Batch 51，11,207/11,207 清单、回执和修订，210.36 秒完成且释放租约，见[14:49 自然窗](02_REAL_DATA_COLLECTION.md#092-a10-01-同窗对照与有界补采)。原独立审查 `/root/station_finalize_review` 对错维度回执、重复贡献保留 O/accepted 及真实产品配置 A07 的有据映射补测复核，`L2-09-A07-Q01 resolved`，隔离 `s06-a5138f022ce0` 19 PASS。未修改历史 Batch 47、窗口或缺测值。

北京时间 13:49:02/03，A07 的自然 Run `13208877-074e-4386-a396-87b5279df435` 预留并收到 13:00 的发布，Batch 47 首写 11,136/11,207 个清单单元后租约过期，未提交最后 71 项。该 71 是包内处理缺口，不是全网应到数，未推定其站码及指标。重试 `3b0e2385-d485-4683-b4ef-16f5073befe1` 在同源预算等待至 14:00，终止为 `failed/backfill_unavailable`、无预留或新 Batch。已写数据保留；不因超时重发整包或改原 Run 状态。

复查末段 `tally`：一次只读 4 秒限时的当前修订来源查询被 PG 以 `57014` 取消；执行计划估计 1 行，实际清单逾万键。同一批的三种查询对照均识别 11,136 键、ID 总和 1,451,026,368。改为按 A07 准确整点连接修订，绑定单元时次、指标、站码和来源回执；同一批只读计时：回执键 0.298 秒、当前资格 0.195 秒、`E=null/O=11136/V=10637`。未放宽租约或语句时限。无法从事后只读计划断言历史 Worker 的全部等待均由这一条 SQL 造成；下个自然窗需另核写入与展示。

**09.7-BROWSER-01：** [逐例浏览器故障证据](evidence/browser-faults.md)。隔离 F / real 响应注入 61 项，首轮 60 PASS、1 FAIL（本地 CSS `ERR_NETWORK_CHANGED`）；原快照单项复跑 PASS。含库存陈旧提示、局部可用/恢复、会话失效、撤权、游标失效、迟到响应以及下载过期。不是源站停供到页面陈旧的整链证明；非过期下载中断、5xx 与无效附件另验。

**09.7-SYS-02 独立 Beat 竞争（PASS，隔离 F/I）**：`.venv/bin/python -B scripts/verify_s07_host.py singleton`，`s07-b-b0bc424fb596/V03/host.json`。CLI 和主启动器分别持锁时，另一真实发布进程均被拒；独立 PG 锁、持有者故障和接替分别有断言。同一业务窗仅一次回环请求，7 个单元接受。V01 源码指纹 `e1597105…`、清理通过，剩余容器、卷、网络皆空。不是 host 与 Compose 之间的竞争实测。

**09.7-SYS-03 PG 冷重启（PASS，隔离 F/I）**：`verify_s07_host.py offline` 初跑 `s07-b-eb0a975b5e47` 在 F 种子阶段失败，尚未测试恢复。原因是 `s07_offline_seed.py` 导入了已退役的 `s05_support.authorize`。新 F 产品已有自己的来源及 `fixture_ticket`；删除遗留调用后，`s07-b-1ce8369942c1/V14/host.json` 与 V01 均 PASS（源码 `b7ef6d88…`）。同一专用卷冷启动、新 PG 代次，原会话与统计可读；恢复后提交的新 F 任务经 Worker 到 PG 成功，Worker/Beat 的证据晚于重启。V01 清理后无剩余容器、卷或网络。本次未停持久业务库；收据中的 H 分支 NOT RUN。

## 09.7-SYS-01 系统组件（隔离 F/I）

**09.7-RESTORE-02（0015 隔离恢复 PASS）**：修前已有来源也在 `current_schema()` 报 `unreviewed_database_function`。仅为已审的 `s09_item_time_dimension` 登记精确函数/触发器后，一次性 PG 的 F、深圳 D 和 UCI H 归档还原均通过；F 21 条检查包括未知函数、未知/禁用触发器、旧受限和正式混合库存拒绝，D 对账 4 条样本回执，H 对账 1,152 条。见本机 `/tmp/aq-s09-backup-0015.5VuG10/{F-final,D,H}.json`。这不开放正式 CNEMC 混合库备份，也不提供生产网或 TCP 还原入口；真实业务库和旧卷未复制。

后端根 `.venv/bin/python -B scripts/verify_s06.py services`，运行 `s06-c6106674866f`，退出 0。源码快照 `2ea97480db576a4040d601c725ae97b85e02529a4bb124baca1a7fd4a677791e`。逐项证据在本地 `tmp/s06-evidence/s06-c6106674866f/runtime.json` 的 `checks`；`V01/result.json` 核开始/结束源码相同、清理通过，剩余应用进程和 PG 容器均为 0。未暂停持久业务服务或请求 CNEMC。

|场景|验收结果与边界|
|---|---|
|错队列、Worker 停复|PASS。错误订阅时 Worker 心跳正常但 `queue_not_subscribed`、积压 1；修正订阅后消费。另一分支 Worker 停止时请求 `202`、Run pending，恢复后经 HTTP 读回 1 条 F 观测。|
|唯一 Beat、停复|PASS。第二实例被拒；原 Beat 停止后过期，不误判 Worker 下线。重启后恢复 `ok`，一次持久调度。|
|Redis 停复|PASS。Redis 显示不可用，Web/PG 就绪和库存读取仍 200；实例恢复后五组件 `ok`。|
|PG 暂停|PASS（就绪及管理读取）。探针和管理端点均 503，管理码 `database_unavailable`；两次探测共 4.005 秒。恢复后就绪 200、Beat 有新心跳。该次读数中 Worker 为 `unknown/stale_evidence`，不算 PG 故障后的 Worker 恢复证据。|
|窗口状态、清理事务|PASS。已投递未执行和预算等待分别计数；恢复后 2 项预算等待、`O=V=0`。暂存有读锁不删除，文件已删而事务回滚时留 `cleanup_pending`，下一轮收尾且重复清理幂等。|

此矩阵不含源站响应异常、浏览器故障和真实业务库备份恢复。停复实例和验证业务数据恢复不是同一项。

**09.7-RESTORE-01 隔离 F 恢复：PASS。** 后端根 `.venv/bin/python -B scripts/verify_s07_host.py restore` 退出 0。[输出](evidence/isolated-restore.json)记录 23,243 字节的私有归档：2 个账号、0 个旧 Session、1 条修订及原 Job/Window/Run/Batch/Receipt。新登录后本人收藏可读，另一账号不可读。19 项断言包括混入受限批次、非空目标、损坏归档和并发快照边界。没有对 S09 业务库做整库备份，不把会话或票据恢复计为通过。

## 09.7-SRC-01 来源异常、预算与重投（隔离 F/I，PASS）

`.venv/bin/python -B scripts/verify_s06.py collection`，`s06-a44fdbea26b9`，退出 0、68.27 秒。`tmp/s06-evidence/s06-a44fdbea26b9/runtime.json` 与 `V01/result.json`。同一只读快照、私有 PG 和回环源，清理后剩余容器与子进程均为零。

- 结构错 → `paused/invalid_shape`、关联质量事件、无批次；关闭回环源再请求同一窗 → `failed/upstream_transient`，登记下次重试、`E=7, O=V=0`。原有 7 条 F 库存仍可读；读取没有派生采集。
- 消息丢失累计 8 次**队列投递**后只允许有据重投；两个会话冲突、扫描器与提交回调重叠时，Redis 只新增一条消息。重放原命令新增零条，Run 不变。
- Worker 先于发布方确认完成、旧投递先于重投回调被消费，两种顺序各只访问回环源一次、写入 7 项。预算不足时 `pending/unsent`、有复查时刻，无来源预留和网络请求。
- 另验空包、缺测、无效值、峰值和冲突；不以此断言实际源站发生对应异常，或已从此受控失败自动重试取得新观测。
