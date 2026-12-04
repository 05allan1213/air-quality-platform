# 第 09 阶段进度

Plan: ./MASTER_TRACKER.md
Status: in_progress
Last checkpoint: 2026-12-04

恢复时先读本文件，再完整读取上述总表，然后检查 Git、运行环境与验收证据。新发现、阶段增量、失败和下一动作写回本页；详细功能状态只在总表及其引用记录维护。

## Current

- Current plan item: 09.1，保护标准卷，建立独立持久实例与真实同源入口。
- Current state: 独立业务库、Redis、Web、Worker、Beat 已启动，真实 Chromium 注册、登录、刷新与 CSRF 已验。[运行收据](01_RUNTIME_ENVIRONMENT.md)。实例最初以 CNEMC_MODE=off 启动，尚无 S09 自然采集证据。
- Next action: 固化 09.1 的回归与启动步骤；核 A01 新来源资料和周期登记，开始自然采集；旧结构迁移与允许范围的备份恢复另在隔离环境演练。
- Blockers: 无全局阻塞；源站当前可达性、使用条件、后台计划和实库均待核验。

## Verification

- PASS（仅基线）：后端 `2873cff95c3a1c00a573477596bad0c3000f095a`，前端 `7b86b724ba05cf77bb42ed7efae03366c51a30bd`，均在 `main`，启动时 index/worktree 无改动。共享 OpenAPI SHA-256 `ef77731310d9f82c16fbe925b5d768ea7b127c22a14021ae1183c42805d2afef`。
- PASS（09.1-01 至 03）：本轮本机独立持久环境、同源 SPA 与真实会话，范围见运行收据。计划审查 `/root/plan_review` 的 PR-01 至 04 已纳入总表，不代表终审。
- NOT RUN：本阶段业务和最终回归；08.10 的临时样本已经回收。标准 Compose 原数据库容器停止；未启动、未迁移或清空其数据卷。
