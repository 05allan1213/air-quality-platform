# Progress

Plan: ./MASTER_TRACKER.md
Status: in_progress
Last checkpoint: 2026-12-04

> 恢复时先读本文件，再完整读取上面的 Plan。之后对照工作区、运行收据及待办继续。每项或每批验证、前提变化、交接前同步更新总表和当前状态。失效的历史结果标明适用版本。

## Current

- Current plan item: 08.8，基本联调准入已签收，完整阶段的正式专项等待外部材料。
- Current state: 43 BG 已对账，7 项本地整改通过，四项 L2、三项 L3 发现均已关闭。最终合并 744 个不同测试节点 PASS。百万行五会话的正反序、稳定性、冷启及 SQL 诊断均有收据。第 09 阶段已有接口可有条件进入同源联调。
- Next action: 权利方交付合法城市点位、地理素材及分时 L 汇总许可，前后端维护者确认两份发布契约后，恢复 BG-002/003 正式投影实施及专项复验。其他真实来源按 08 移交表逐项办理。
- Blockers: BG-002/003 的正式输入和接口契约阻塞完整第 08 阶段。BG-007/027/029 分别等待获权 D、L/C/S/T 及同集 H、正式导出用途、逐源更正签发依据。现行接口的隔离同源联调已获准入。

## Decisions & Deviations

- 使用本目录的 `MASTER_TRACKER.md` 作为持久 Plan。项目历史 `.tasks/S08` 对应设计阶段的前端开发，当前是封版后单独的第 08 阶段后端整改。
- 以 `../audit/` 最终交接段优先解释历史送审段，PD-01～11 与两仓同版契约控制专项范围。

## Verification

- 双仓基线
  - Result: PASS
  - Evidence: 两个 `git rev-parse HEAD HEAD^{tree}` 与阶段 07 最终封版表相符，两个 `git status --short --branch` 干净。两份 OpenAPI 和两份共享契约分别比对 SHA-256。
  - Code state: 后端 `ddf2ff3`，前端 `93b4116`。

- 最终全量与独立恢复
  - Result: PASS
  - Evidence: ./07_VERIFICATION.md
  - Code state: 最终业务源码 `ac0f9e6f…`。`s06-a8469e2f89b6` 711 PASS、33 NOT RUN。`s06-cee355acf83c` 33 PASS。未运行节点集与补跑通过集相等，合计 744 个不同节点，两个隔离实例均已清理。

- 同负载正反序、稳定性与冷启
  - Result: PASS
  - Evidence: ./06_PERFORMANCE.md
  - Code state: 正序 `s07a-5c2e0f0c0bcc` 在 `8a90b80`，反序 `s07a-dc71b90b9e3a` 在 `ac0f9e6f…`。同版本诊断 `s07a-0bb0eb60bd10` PASS，含 SQL 计划和 PG 锁等待。三轮 F 数据指纹相同，容器、网络、卷均已回收。

- 工程检查与独立终审
  - Result: PASS
  - Evidence: ./evidence/L3_REVIEW.md
  - Code state: 最终业务提交 `6acbbc4cb62b2e4cf885a97f4e6351bc2fcb115e`。`uv lock --check --offline`、Ruff lint/format、配置范围 mypy（3 文件）与 `git diff --check` 均通过。后端 OpenAPI 55 路径、74 操作。前端仍为干净的封版树 `bb085383…`。`check_task.py docs/backend-remediation` 结构检查通过。`--closeout` 预检仅报告开放的验收项及外部阻塞，保留 `in_progress`。

## Reviews

Plan 独立审阅 `/root/plan_review`，基线 `ddf2ff3` 及当前总表：首轮 PR08-01～05，复核 01/05 后再定向复核 02/03/04，均 resolved。覆盖专项签收、性能命令、T06/T08 下游、BG-009 权限优先级及契约边界；未代替代码 L2/L3。

结构化字段的 `F-` 是记录检查器要求的 Finding 前缀，随后为审阅者原编号。

- Level: L3
  - Independence: separate-session; 原生独立审阅者 `/root/final_audit`，只读核对实现、冻结契约及运行收据。
  - Scope / baseline: 完整第 08 阶段，后端 `ddf2ff3..8a90b80`、前端 `93b4116`、43 BG/7 R08 与交付边界。
  - Coverage: full
  - Report: ./evidence/L3_REVIEW.md
  - Conclusion: FAIL，两个诊断反例及最终候选收据待处理。
  - Findings: F-L3-R08-01 open, F-L3-R08-02 open, F-L3-R08-03 open
  - Follow-up verification: 初审后在 `s06-e8af6d449ec8` 实际复现两个业务反例。后续处置见下。
  - Uncovered: 正式源、地图、分时发布及同源浏览器签收。

- Level: L3
  - Independence: separate-session; 原审阅者 `/root/final_audit` 复核修复与原始红/绿收据。
  - Scope / baseline: `8a90b80` 加最终业务源码 `ac0f9e6f…`，历史单元、共享窗口与按 Job 筛选的口径。
  - Coverage: targeted: F-L3-R08-01, F-L3-R08-02
  - Report: ./evidence/L3_REVIEW.md
  - Conclusion: PASS，两个诊断问题均已复验。
  - Findings: F-L3-R08-01 resolved, F-L3-R08-02 resolved
  - Follow-up verification: `s06-f3f1d712d7a5` 定向 44/44，独立 SQL 与三个 HTTP 入口核对通过。最终全量与专用恢复已由同一审阅者核对。
  - Uncovered: L3-R08-03 另行验收。

- Level: L3
  - Independence: separate-session; 原审阅者 `/root/final_audit` 独立核对最终收据、报告和原始阶段分工。
  - Scope / baseline: `ddf2ff3` 至源码 `ac0f9e6f…` 的最终候选及任务文档，封版前端 `93b4116`。
  - Coverage: targeted: F-L3-R08-03
  - Report: ./evidence/L3_REVIEW.md
  - Conclusion: PASS，第 09 阶段基本链有条件准入，完整第 08 阶段保留正式首页交付条件。
  - Findings: F-L3-R08-03 resolved
  - Follow-up verification: 对齐最终 744 个节点、复算正反序 4,000 请求并核对冷启、稳定性、诊断和清理。原始 43 项逐行状态及最终报告与审阅结论相符。
  - Uncovered: BG-002/003 的正式服务、真实来源与用途、同源浏览器三链及 T11。

## Workspace Notes

- 后端根 `air-quality-platform`，当前 `main`，启动 HEAD `ddf2ff3436119eb865bc864a76ddc5bb0908c1df`，初始 index、工作区均干净。前端同级 `air-quality-frontend` 只读。`tmp/` 中既有收据按运行编号区分。

### 业务修复检查点

- Result: PASS — 研究/附件 53 项、契约/管理 64 项、全国数据 21 项，隔离运行与前置失败编号见 `07_VERIFICATION.md`。此为首轮结果，追加边界的修复及复验列于下文。
- `/root/review_ledger`，定向 L2，基线 `ddf2ff3` 至 R08-01/02 工作区。L2-R08-01-01（P1）重投回调之前的旧消息曾留下 pending，原审阅者按 `s06-885dd6b683d1`、`s06-df398c3c164e`、`s06-452100f9dd5c` 复审 resolved。R08-02 PASS。
- `/root/review_research`，定向 L2，R08-03～06。03/04/05 PASS。L2-R08-06-01（P1）筛选器不适用时出现零桶，L2-R08-06-02（P1）部分拒绝误删仍获权的空日，两项经原审阅者复核 resolved。L2-R08-06-03（P2）按冻结选择修复，原审阅者核对 `s06-915ea1d71095` 与 `s06-3d3910d8a873` 后确认 resolved。

- L2 追加用例与复验。`s06-885dd6b683d1` 捕获同 Run 旧消息实际完成、投递三处仍为 pending。`s06-df398c3c164e` 修后均为 sent，新发布 0、F 源访问 1、接受 7。`s06-57e7220f8f8a` 的两项空日 HTTP 反例失败，`s06-452100f9dd5c` 在最终站址范围下 27/27 通过。详细定位见 07。
- 系统与迁移 `s06-c414da6f4c1c` PASS，离线 `s07-b-6fab45c81227` PASS 并清理。静态检查、锁和纯规则类型检查 PASS。

- L3 首轮 `/root/final_audit`，后端 `ddf2ff3..8a90b80`，前端 `93b4116`。发现 L3-R08-01/02/03，具体条件已登记总表。本地首次提交为 `8a90b80918b53439bc2f6fed8be00b752817d1c0`，28 个路径，提交内容与验证的暂存树一致。

- 正向性能 `s07a-5c2e0f0c0bcc` PASS，含 20 分钟稳定性、12 次受控冷启及资源清理。`s06-e8af6d449ec8` 取得两个 L3 反例。BG-006 的省略/显式 `at` 及 BG-019 的同创建时间/失效锚点实测通过。`s06-f3f1d712d7a5` 44/44 PASS，源码 `ac0f9e6f…`。终审会话已收到修前和修后的原件。

- L3 定向 `/root/final_audit`，基线 `8a90b80` 加源码 `ac0f9e6f…`。L3-R08-01 和 L3-R08-02 均 resolved。原审阅者核对窗口归属、历史单元与名录外指标在两种权限下的可见性、共享窗与 Job 尝试分母，以及修前/后的两个收据，无新增发现。后续 L3-R08-03 的最终回归、性能及交付复核结果见 Reviews。

### 本地 Git 检查点

首批修复 `8a90b80918b53439bc2f6fed8be00b752817d1c0`，最终业务提交 `6acbbc4cb62b2e4cf885a97f4e6351bc2fcb115e`。后者的 7 个路径为两份 collection 实现、两份 API 规格及三份回归测试。父提交、精确暂存路径、完整 patch、提交树与提交后 index 均经比对，树为 `1d74bf962a23caa725a59e2342e5d7a9c171c8cb`。复算的运行源码与最终验证一致。阶段报告、运行入口及联调移交另作本地文档提交，使用 `git log -1 -- docs/backend-remediation/FINAL_REPORT.md` 可定位。封版前端未发生工作区或提交变更。Push 未执行。
