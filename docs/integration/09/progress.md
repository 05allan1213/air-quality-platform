# 第 09 阶段进度

Plan: ./MASTER_TRACKER.md
Status: in_progress
Last checkpoint: 2026-12-05（北京时间）

恢复时先读本文件，再完整读取上述总表，然后检查 Git、运行环境与验收证据。新发现、阶段增量、失败和下一动作写回本页；详细功能状态只在总表及其引用记录维护。

## Current

- Current plan item: 09.2/09.3，先核全国 A01 的自然调度、库存和全国页面。
- Current state: [持久实例](01_RUNTIME_ENVIRONMENT.md)已切为 `periodic`。Job 1 按小时 `:40` 运行；已复核首个自然窗口及七项指标的当前修订与首次贡献回执，见[采集收据](02_REAL_DATA_COLLECTION.md)。不要重复登记或使用一次性取样的清库流程。
- Next action: 为 A03 和 A07 新批次固化各自来源、登记试点单城和全国整包计划；利用换版和后续自然窗验证停复，不动旧卷。再用实得数据核城市和站点页。
- Blockers: 无全局阻塞。一个真实发布时次还不能证明持续性、城市浓度、站点或长窗分析能力。

## Verification

- PASS（仅基线）：后端 `2873cff95c3a1c00a573477596bad0c3000f095a`，前端 `7b86b724ba05cf77bb42ed7efae03366c51a30bd`，均在 `main`，启动时 index/worktree 无改动。共享 OpenAPI SHA-256 `ef77731310d9f82c16fbe925b5d768ea7b127c22a14021ae1183c42805d2afef`。
- PASS（09.1-01 至 03）：本轮本机独立持久环境、同源 SPA 与真实会话，范围见运行收据。计划审查 `/root/plan_review` 的 PR-01 至 04 已纳入总表，不代表终审。
- PASS：09.1 入口提交 `7327100fc496c7b88dace157b5399d4e6427e92e`（本地）。A01 新来源定向 PG 测试 5 项通过，实例 `s06-b5c8e6e546fb` 已回收；S09 首窗持久库存 338 城 × 7 项。定向审查 `/root/data_baseline` 的两项初步发现、运行实据和复核状态见采集收据。
- NOT RUN：至少三个自然窗口、重启连续性和最终回归。标准 Compose 原数据库卷离线，未启动、迁移或清空。
- PASS：[09.3-L-01](03_DATA_VERIFICATION.md)，本轮首窗四页 338 城、全部点位、24 个小时槽、同刻榜单前五、等级分布和选城联动均与 SQL 相符。`L2-09-A01-01/02` 已由原只读审查会话独立复核关闭。
