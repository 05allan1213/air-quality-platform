# Progress

Plan: ./MASTER_TRACKER.md
Status: in_progress
Last checkpoint: 2026-12-04

> 恢复时先读本文件，再完整读取上面的 Plan。之后对照工作区、运行收据及待办继续。每项或每批验证、前提变化、交接前同步更新总表和当前状态。失效的历史结果标明适用版本。

## Current

- Current plan item: 08.9 A–D 已交付。完整第 08 阶段保留正式首页验收项。
- Current state: 五个原 BLOCKED 项均完成复核。地图同刻投影、全国逐槽接口、深圳真实 D、UCI 双站 H 和内部治理有运行证据。四项 L2 和三项 L3 Finding 已独立关闭。原 744 节点与性能收据对应原业务版本。
- Next action: 项目操作者确认适用的 CNEMC A01 全国整包、时段额度、留存及本地发布依据后，登记有界 Job。用首个同刻快照核地图身份，用至少两个可比自然时次核分时统计。第 09 阶段可开始基本链的同源浏览器联调。
- Blockers: 标准库 L=0。BG-002、BG-003 及 BG-027 的 CNEMC 新在线产品仍缺具体用途和正式时次，T11 须取得独立准入及自然 168h 运行证据。

## Decisions & Deviations

- 使用本目录的 `MASTER_TRACKER.md` 作为持久 Plan。项目历史 `.tasks/S08` 对应设计阶段的前端开发，当前是封版后单独的第 08 阶段后端整改。
- 以 `../audit/` 最终交接段优先解释历史送审段，PD-01～11 与两仓同版契约控制专项范围。

## Verification

- 08.9A / C 真实源分项
  - Result: PASS
  - Evidence: ./evidence/CNEMC_DB_INVENTORY.json
  - Evidence: ./evidence/H_EXPORT.json
  - Code state: 标准库迁移 observations.0010。H 独立隔离运行 `s06-39358a3d2819`，1,152 个真实键与原 CSV 对账。2026-12-04 官方公开页面证据与当前准入在专项审计中分产品列示。

- 08.9B–D 首轮本地验收（专项 L3 修复前）
  - Result: PASS
  - Evidence: ./evidence/REAL_SOURCE_CHECKS.json
  - Evidence: ./evidence/L_CHAIN.json
  - Code state: 最终地图许可署名、混合质量槽和深圳常规文件入口在工作区，`s06-debb7860e78d` 77/77。A01 Redis/Worker/SQL/HTTP 复验 `s07-b-b58c568b7530`。深圳两个自然日常规入口 `s07-b-0178b0da55a6`。单独升级 `s06-19742b46ec6f` 通过，Ruff lint/format、锁、配置范围 mypy 和 diff 检查通过。早期 `s06-9a75c4a0111e` 的匿名断言错误已按公共资产和受保护观测的契约复验。

- 08.9 最终源码与专项审阅
  - Result: PASS
  - Evidence: ./evidence/REAL_SOURCE_CHECKS.json
  - Evidence: ./evidence/REAL_SOURCE_REVIEW.md
  - Code state: `e5279e0b1de85361ed101528166e66a5e08b3e86b1c61ce796fa4417fa1c9499`。`s06-f3f5d69f6366` 定向 98/98，专用恢复 `s06-51a23dee4fa6` 33/33，节点不重叠。`s06-914e8a046436` 验旧库升级、系统及迁移一致性，A01 `s07-b-ec1e7e8bca59` 完成 Worker、SQL 和登录 HTTP 对账。深圳真实 D `s07-b-3e4948dca9f3`、`s07-b-7a3c6cf2a4e9` 验常规入库及两种撤权顺序。同一业务提交的 UCI H 导出 `s06-4f08a92dc47e` 复验通过。专用环境全部清理。Ruff lint/format、锁、配置范围 mypy 及差异检查通过。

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

08.9 独立计划复核 `/root/review`（`8ccd31d`）：F-PR089-01 用途与请求前置、02 地图兼容和跨时用途、03 D/H 与内部治理分验。追加门槛写入总表后，原审阅者定向 PASS。专项 L2/L3 在代码证据完成后执行。

- Level: L2
  - Independence: separate-session; `/root/projection_review` 只读复核。
  - Scope / baseline: `8ccd31d` 至 08.9B 首轮地图、授权与时序 API 工作区。
  - Coverage: full
  - Report: ./evidence/REAL_SOURCE_REVIEW.md
  - Conclusion: FAIL，逐时账本守卫、坐标留存及两个发布契约需要修复。
  - Findings: F-L2-R08B-01 open, F-L2-R08B-02 open, F-L2-R08B-03 open, F-L2-R08B-04 open
  - Follow-up verification: 在隔离 PG/会话补实际反例、期内撤权、恢复范围及 schema 反例后交原审阅者复核。
  - Uncovered: 真实来源、正式 L 样本、底图交付和浏览器。

- Level: L2
  - Independence: separate-session; 原审阅者 `/root/projection_review` 两次定向复核。
  - Scope / baseline: 08.9B 坐标登记/处置、同刻与跨时授权、署名、机器契约。
  - Coverage: targeted: F-L2-R08B-01, F-L2-R08B-02, F-L2-R08B-03, F-L2-R08B-04
  - Report: ./evidence/REAL_SOURCE_REVIEW.md
  - Conclusion: PASS
  - Findings: F-L2-R08B-01 resolved, F-L2-R08B-02 resolved, F-L2-R08B-03 resolved, F-L2-R08B-04 resolved
  - Follow-up verification: `s06-ae64d8e68956` 22/22，`s06-e6cb2311b5d8` 12/12，混合质量反例 `s06-dffb42be1974` 修后 `s06-a44b18277e3a` 10/10。首次内存中账本反例的遗漏在报告中订正。
  - Uncovered: 正式 L、同源浏览器与本次非地图/逐时的范围由专项 L3 核对。

- Level: L3
  - Independence: separate-session; `/root/real_source_final` 独立只读核对专项完整变更、原始收据和五份交付文档。
  - Scope / baseline: 08.9 A–D 的五个 BG，后端 `8ccd31d` 至运行源码 `95291ef46c170cd30b2661b818310c4bace804338dc56b378b79dd5e235ba5dd`，封版前端 `93b4116`。
  - Coverage: full
  - Report: ./evidence/REAL_SOURCE_REVIEW.md
  - Conclusion: FAIL，深圳常规导入缺持久操作审计与空库登记交接。
  - Findings: F-L3-R089-01 open, F-L3-R089-02 open
  - Follow-up verification: 由 `/root/source_rights` 修复。须从批次反查操作、从空迁移库按运维说明登记、用两条真实 D 导入及登录精确读，并复验重放、无权和撤权。
  - Uncovered: 正式全国 L 落位与多时次、新在线采集、发布方签发、09 同源浏览器及 T11 自然 168h。

同一次定向复核给出批次审计通过、登记与目录撤权仍需验证的分项裁定。

- Level: L3
  - Independence: separate-session; `/root/real_source_final`。
  - Scope / baseline: 深圳常规批次的审计，源码 `3de74025…6510`。
  - Coverage: targeted: F-L3-R089-01
  - Report: ./evidence/REAL_SOURCE_REVIEW.md
  - Conclusion: PASS，批次审计已独立复验。
  - Findings: F-L3-R089-01 resolved
  - Follow-up verification: `s07-b-a5640c9249c7` 的审计、注入失败回滚、拒绝及重放经审阅者核对。
  - Uncovered: 空库登记及单撤目录留存见下。

- Level: L3
  - Independence: separate-session; `/root/real_source_final`。
  - Scope / baseline: 深圳登记、撤权及处置边界，源码 `3de74025…6510`。
  - Coverage: targeted: F-L3-R089-02, F-L3-R089-03
  - Report: ./evidence/REAL_SOURCE_REVIEW.md
  - Conclusion: FAIL，登记确认重试及单撤目录后的读取边界待实证。
  - Findings: F-L3-R089-02 open, F-L3-R089-03 open
  - Follow-up verification: `s07-b-b1185603b2af` 证实重试重复发权。已增同依据重放检查与单独撤回目录留存的真实登录探针。
  - Uncovered: 此次判权反例的 PostgreSQL 与 HTTP 复验见下。

- Level: L3
  - Independence: separate-session; 原审阅者 `/root/real_source_final` 只读核对修复及隔离原件。
  - Scope / baseline: 深圳常规登记的重试、目录留存与立即拒读，最终源码 `e5279e0b…c9499`。
  - Coverage: targeted: F-L3-R089-02, F-L3-R089-03
  - Report: ./evidence/REAL_SOURCE_REVIEW.md
  - Conclusion: PASS，专项独立终审完成。
  - Findings: F-L3-R089-02 resolved, F-L3-R089-03 resolved
  - Follow-up verification: 相同确认复用许可、撤回旧确认后拒绝，目录单撤后在处置前的有数日与空日均返回 403。原审阅者核对 `s07-b-3e4948dca9f3`、`s07-b-7a3c6cf2a4e9` 与源码，主代理另核最终 98 和 33 个独立节点。
  - Uncovered: 获权正式 L、新在线产品、发布方签发、09 同源浏览器及 T11 自然 168h。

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

### 08.9 本地 Git 检查点

专项从干净的 `main@8ccd31da75c562b606006ffe8b8378b044f32d7e` 开始，空 index 与父提交树一致。业务提交 `818f5b3bc42b24a54b5cd2360f1d3da55c03f2a0` 包含 33 个路径，覆盖后端与迁移、三个地理资产、机器契约与运维说明、采集/导入/恢复相关验证和 A01 收据。提交父项、路径、预先记录的完整暂存 patch 及提交树逐一相同，树为 `6dee2c2dc694c5784895c0ad6ac85e50c3612537`，提交后 index 为空。运行源码摘要为 `e5279e0b…c9499`。其余专项文档与脱敏证据另作本地提交，可用 `git log -1 -- docs/backend-remediation/REAL_DATA_SOURCE_AUDIT.md` 定位。深圳私有投影与 H 输入、附件位于忽略的临时路径。封版前端仍为干净的 `93b4116`。Push 未执行。

`check_task.py docs/backend-remediation` 结构校验通过。整阶段 `--closeout` 预检仅余未勾选的正式验收项及其 Blockers，母阶段保持 `in_progress`。
