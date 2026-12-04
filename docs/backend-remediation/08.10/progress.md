# 08.10 进度

Plan: ./MASTER_TRACKER.md
Status: in_progress
Last checkpoint: 2026-12-04

恢复时先读本文件，再完整读取上述总表。随后核对工作区、基线与证据。每个有效检查点同步总表、Current 和验证结论。

## Current

- Current plan item: 2，隔离迁移演练与停用旧自动处置。
- Current state: 四份方案、工程规范与原 08 入口已切换。已核对双仓版本、标准库卷归属和停机状态。
- Next action: 隔离旧自动处置，增加批次来源引用，在一次性 PG 演练，继续 A01 纵向改造。
- Blockers: CNEMC 当前自动采集和后续使用范围待核；工程工作可推进。

## Verification

- PASS 双仓 HEAD 与工作区盘点。后端 `main@6b76c80fd70df82f509450ef4e660d7e204eca3f`，前端 `main@93b41162858c09fa73ffa1c31a4b0747ca416d6b`。后端启动时仅四份指定候选稿未跟踪，前端和两份 index 干净。
- 标准 `air-quality-platform_pgdata` 所属容器已停止。已有只读库存收据所记北京 C 七键/七修订/七回执、一次已完成 A03 的盘点时刻为 2026-12-04 03:13:52 UTC。另一个运行中隔离 PG 无产品、Run 或 Receipt。真卷本次原位复查与升级 NOT RUN。[原库存](../evidence/CNEMC_DB_INVENTORY.json)
- NOT RUN 本次真实 L/C/S、自然窗口、页面对账、最终回归与性能。

## Reviews

- 实施切换定向审查 `/root/implementation_review`（独立新上下文，基线 `6b76c80`）。IR-01 发现 Compose/host 在 Worker 启动时执行旧清扫，需实测隔离。IR-02 和 IR-03 已在 §2 写明两轮迁移验证与第 4 步 M01 接入。运行时及实源仍待验。
