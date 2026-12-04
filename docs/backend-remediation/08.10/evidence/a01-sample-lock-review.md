# A01 样本锁定向独立复核

Coverage: targeted: A01-L2-03

2026-12-04 08:26 UTC。基线为 `fe0752e` 后共享工作树。先读 `progress.md`、完整 `MASTER_TRACKER.md`，再检查实现和原始收据。**结论：A01-L2-03 PASS，旧 QuerySet 撤销竞争已修复并复验。** 这是对本机有限样本的技术约束复核，不是实际双窗或来源长期使用范围的验收。

## A01-L2-03：已修复

- `backend/observations/national_source.py:41` 只从指定 systemd cgroup、私有目录、只读文件身份及专用 Unix socket 的本机进程构造样本候选。`_sample_database()`（`:94`）把库、低权限角色、socket-only、实例和锁标记一起纳入 SQL；每次执行仍要求 `clock_timestamp() < 2026-12-04 12:00 UTC`，且同一库另一个后端持有指定 advisory lock。此 SQL 同时用于登记校验（`:113`）和运行发布关系（`:147`、`:160`）。普通部署不能仅改成 `CNEMC_MODE=periodic` 获得样本。
- `scripts/r0810_live_national.py:223` 用独立 PG 连接持有样本锁，和 Beat 发布锁分开。`arm-request` 仅请求启动，获取锁后立即删除（`:272`）；正式 runner 将租约包住登记、启用、自然执行和复核，退出租约时解锁并关闭连接，不再把文件存在性当成持续读权限。
- **PASS（实际隔离 PG、自编 F）**：`tmp/s07-evidence/s07-b-769d4165ebdc/result.json`，`external_requests=0`。`scripts/r0810_sample_boundary_probe.py:186` 在释放前构造未求值查询，在同一 `REPEATABLE READ` 事务内验证先可读，释放锁后旧查询 `exists()` 返回假，而物理 Run 仍在；新查询、显式访问校验和登录后的全国、精确读与管理窗口同样拒绝。探针另行重新持锁，以 `session.close()` 复现租约连接意外断开；已构造查询随后消失，三个 HTTP 入口继续无样本。未验证已经执行的 SQL 或已经返回、缓存的结果能被追回。
- **PASS（实际隔离 PG、注入时钟）**：同一收据先验证正常读取，随后验证错实例标记被拒绝；在锁仍存续时，把 SQL 中的 `clock_timestamp()` 替换为准确截止时刻，复用先前构造的关系并检查显式访问和同一组 HTTP 入口，全都拒绝。不是自然运行到 12:00 UTC。另一 systemd 单元收到相同数据库连接配置，确认物理 Run 存在但不能通过样本发布关系或访问校验；这是程序使用边界，不是对持有本机管理员权限或数据库凭据的人提供物理数据隔离的声明。
- **PASS（程序回归收据）**：`tmp/s06-evidence/s06-a847571aca8d/pytest.json` 隔离网络仅 `lo`、无外网路由、17 PASS / 0 FAIL。覆盖常规库中同源登记和读取拒绝、计划尝试及同窗重复预留/登记限制；不将其视为真实 Beat 或外部请求证据。

## 监督和回收

- `scripts/r0810_live_national.py:797` 用 systemd `RuntimeMaxSec`、`KillMode=control-group`、私有 `RuntimeDirectory` 和独立 `ExecStopPost`，正式 runner 另有 11:58 UTC 闹钟。`supervised_cleanup()`（`:834`）检查服务 cgroup、按实例及容器配置认领的 Docker PG 和锁辅助容器，移除锁、运行目录和非收据工作路径，盘点无余项后才另写回收 PASS。PG 为仅 Unix socket 且数据落容器 `tmpfs`（`scripts/verify_s07_host.py:104`）；`result.json` 不替代退出收据。
- **PASS（含 F 样本、正常退出）**：`s07-b-769d4165ebdc/supervised-cleanup.json` 记 `service_result=success`，于 08:23:28 UTC 检查无余留进程、容器、卷、网络、锁辅助容器、私有目录或意外路径。
- **PASS（异常退出、空业务库）**：历史 `s07-b-192f2a9cc480` / `s07-b-13e8d0de2bec` 的独立回收收据分别记 `timeout` / `signal` 且上述各项均无余留。其探针对应空业务库、Redis、脱离父会话但仍处于服务 cgroup 的模拟浏览器后代和暂存路径；并未让含真实样本的主进程异常退出，不与本轮含 F 样本的正常收据合并宣称已测该组合。
- **NOT RUN（本次定向复核）**：未重跑测试或触碰在途实源服务、标准卷。未取得真实双窗自然运行及回收结论，需使用真实实例自己的最终运行收据和回收收据，不把当前锁版本的保障追溯套到较早启动实例。未覆盖监督器或 Docker 不可用、宿主掉电、样本锁尚存时正在执行的语句、真实采集期间异常退出、长期归档或公开展示。

本复核只写本报告，不更新任务状态、业务代码或 Git。核对时关键 SHA-256 前 12 位：`national_source.py:a48efd57914f`、`r0810_live_national.py:d78ed72c1999`、`r0810_sample_boundary_probe.py:56390b6e817a`、F 结果 `0e5ca8060600`、F 回收 `d5408a7161b3`、PG 回归 `4c2b18e698a7`。
