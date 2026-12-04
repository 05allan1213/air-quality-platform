# 08.10 进度

Plan: ./MASTER_TRACKER.md
Status: in_progress
Last checkpoint: 2026-12-04

恢复时先读本文件，再完整读取上述总表。随后核对工作区、基线与证据。每个有效检查点同步总表、Current 和验证结论。

## Current

- Current plan item: 3，A01 从登记、空目录入库到全国读取。
- Current state: 基线切换提交 `3072cb78afaac2827561cd59c24f6624dbe48536`。步骤 2 三路径迁移、Worker 与宿主验证及定向复核通过。
- Next action: 切换 A01 登记和常规数据流，复用事务和修订服务，隔离 PG/Redis/Worker 验证。对照地理输入接入 M01。
- Blockers: CNEMC 整包跨时累积和答辩展示的来源范围待核；工程工作继续。

## Verification

- PASS 双仓 HEAD 与工作区盘点。后端 `main@6b76c80fd70df82f509450ef4e660d7e204eca3f`，前端 `main@93b41162858c09fa73ffa1c31a4b0747ca416d6b`。后端启动时仅四份指定候选稿未跟踪，前端和两份 index 干净。
- 标准 `air-quality-platform_pgdata` 所属容器已停止。已有只读库存收据所记北京 C 七键/七修订/七回执、一次已完成 A03 的盘点时刻为 2026-12-04 03:13:52 UTC。另一个运行中隔离 PG 无产品、Run 或 Receipt。真卷本次原位复查与升级 NOT RUN。[原库存](../evidence/CNEMC_DB_INVENTORY.json)
- NOT RUN 本次真实 L/C/S、自然窗口、页面对账、最终回归与性能。

## Reviews

- 实施切换定向审查 `/root/implementation_review`（独立新上下文，基线 `6b76c80`）。IR-01 发现 Compose/host 在 Worker 启动时执行旧清扫，需实测隔离。IR-02 和 IR-03 已在 §2 写明两轮迁移验证与第 4 步 M01 接入。运行时及实源仍待验。

- L2 `/root/implementation_review`，Coverage: targeted: IR-01, L2-0810-01, L2-0810-02, L2-0810-03, L2-0810-04。结论 PASS，五项已修复并独立复核。新增三项迁移指纹及 PG、Worker、宿主证据见[验证记录](VERIFICATION.md)。覆盖暂存提前清理和失败恢复、采集及上传时固定来源版本、产品来源不可变、停止启动清扫与积压消息隔离。标准真卷升级与实际业务采集未覆盖。
