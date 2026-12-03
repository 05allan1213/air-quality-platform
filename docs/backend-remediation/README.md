# 第 08 阶段后端整改

此目录供后端维护者、来源权利负责人和第 09 阶段联调人员使用。工作基于 2026 年 12 月 4 日的双仓封版，覆盖公共身份、M01–M10、观测账本、研究与治理服务。恢复时依次阅读 [当前进度](progress.md)、[唯一任务总表](MASTER_TRACKER.md)，再核对总表所指的代码和运行收据。

| 要了解的内容 | 入口 |
|---|---|
| 版本、历史与本次实测的差别 | [整改前基线](BASELINE.md) |
| 会话、用途与参数 | [公共基础](01_FOUNDATION.md) |
| 时间、版本、质量、覆盖与全国汇总 | [数据能力](02_DATA_CAPABILITIES.md) |
| 首页、查询、研究、本人资源 | [用户服务](03_USER_SERVICES.md) |
| 任务、治理、回执与诊断 | [管理与治理](04_GOVERNANCE.md) |
| 可靠性、配置、启动与迁移 | [工程质量](05_ENGINEERING.md) |
| 实际负载、正确性与预算 | [性能](06_PERFORMANCE.md) |
| 回归范围、运行编号和结果 | [验证](07_VERIFICATION.md) |
| 本次整改的实际结果和准入判定 | [第 08 阶段整改报告](FINAL_REPORT.md) |
| 对接顺序、待适配事项、专项前置与交付结论 | [正式联调移交](08_INTEGRATION_HANDOFF.md) |

总表沿用 BG 编号。一个编号含现行能力与专项时分别写明状态和验收范围。`TODO` 待处理，`IN_PROGRESS` 取证中，`IMPLEMENTED` 已实现待复验，`PASS` 有对应实证，`FAIL` 已观察到失败，`BLOCKED` 依赖外部决定或材料，`DEFERRED` 依已确认决定另验。每批完成即写回收据、范围和下一动作。

在仓库根执行 `.venv/bin/python -B scripts/verify_s06.py pytest` 可复跑隔离回归。运行器建立专属 PostgreSQL 16、私有网络与只读代码快照，结果在 `tmp/s06-evidence/<run>/`。正式源获权、F 合成数据和注入故障分别取证。此目录仅记录脱敏断言、计数与摘要。
