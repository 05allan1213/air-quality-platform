# 第 09 阶段：真实采集与联调验收

**本阶段已按用户收敛范围签收，不恢复旧 Goal。** 现行入口：[最终报告](FINAL_REPORT.md)、[验收总表](MASTER_TRACKER.md)、[版本移交](RELEASE_HANDOFF.md)、[本地使用指南](LOCAL_RUN_GUIDE.md)。[停点进度](progress.md)及下文是历史证据导航，不是下一轮任务。

本机持久业务站点为 `http://127.0.0.1:8099/`，从[运行说明](01_RUNTIME_ENVIRONMENT.md)中的 `s09 ps -a` 和健康探针开始。普通账号从全国页选择城市可打开城市观测、站点与历史；具名管理账号另有运行诊断。成批核读已有库存不需要重新启动 Job 或向源站发请求。

- [双仓起点](BASELINE.md)；[实际采集计划和 Run](02_REAL_DATA_COLLECTION.md)；[PG、API 与页面对账](03_DATA_VERIFICATION.md)。
- [后端能力](04_BACKEND_ACCEPTANCE.md)；[前端页面](05_FRONTEND_ACCEPTANCE.md)；[跨页流程](06_E2E_WORKFLOWS.md)。
- [异常与恢复](07_EXCEPTION_RECOVERY.md)；[视觉、性能与工程检查](08_VISUAL_PERFORMANCE.md)。
- [账户与个人资源逐操作 HTTP 证据](evidence/account-operations.md)。

CNEMC 观测、深圳官方日报和 UCI 历史数据分别标源。故障注入及规模验收使用隔离实例；其通过不代表真实源站产生过对应故障。凭据、私人导出和实际页截图留在仓外私有目录，不随仓分发。不得整体复制受限来源库存或清理卷来重做验收。
