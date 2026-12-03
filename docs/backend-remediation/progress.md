# Progress

Plan: ./MASTER_TRACKER.md
Status: in_progress
Last checkpoint: 2026-12-04

> 恢复时先读本文件，再完整读取上面的 Plan。之后对照工作区、运行收据及待办继续。每项或每批验证、前提变化、交接前同步更新总表和当前状态。失效的历史结果标明适用版本。

## Current

- Current plan item: 08.6–08.8，整改回归、性能及最终移交。
- Current state: 43 项已建账，R08-01～07 均有代码和定向收据。两名审阅者已确认三项 P1 与一项 P2 修复。最后一次定向回归 31 项通过。宿主启动和离线、中断恢复专用环境分别取证。
- Next action: 核对 L2 处置、全量 `s06-15d89e3a8db7` 与恢复专用 `s06-2e18b2cafe72` 的节点，空闲后执行百万行性能热测与 SQL 诊断，完成 43 项分项结论和 L3。
- Blockers: 正式地图素材和城市位置证据、分时 L 汇总许可与对应协议待权利及契约维护方提供；正式 L/C/S/T、获权 D/H、导出用途及 BG-029 逐源更正签发依据也未交付。只阻塞各自正式认证，可继续独立执行其余步骤。

## Decisions & Deviations

- 使用本目录的 `MASTER_TRACKER.md` 作为持久 Plan。项目历史 `.tasks/S08` 对应设计阶段的前端开发，当前是封版后单独的第 08 阶段后端整改。
- 以 `../audit/` 最终交接段优先解释历史送审段，PD-01～11 与两仓同版契约控制专项范围。

## Verification

- 双仓基线
  - Result: PASS
  - Evidence: 两个 `git rev-parse HEAD HEAD^{tree}` 与阶段 07 最终封版表相符，两个 `git status --short --branch` 干净。两份 OpenAPI 和两份共享契约分别比对 SHA-256。
  - Code state: 后端 `ddf2ff3`，前端 `93b4116`。

## Reviews

Plan 独立审阅 `/root/plan_review`，基线 `ddf2ff3` 及当前总表：首轮 PR08-01～05，复核 01/05 后再定向复核 02/03/04，均 resolved。覆盖专项签收、性能命令、T06/T08 下游、BG-009 权限优先级及契约边界；未代替代码 L2/L3。

## Workspace Notes

- 后端根 `air-quality-platform`，当前 `main`，启动 HEAD `ddf2ff3436119eb865bc864a76ddc5bb0908c1df`，初始 index、工作区均干净。前端同级 `air-quality-frontend` 只读。`tmp/` 中既有收据按运行编号区分。

### 业务修复检查点

- Result: PASS — 研究/附件 53 项、契约/管理 64 项、全国数据 21 项，隔离运行与前置失败编号见 `07_VERIFICATION.md`。R08-01、R08-06 的追加边界仍待复验。
- `/root/review_ledger`，定向 L2，基线 `ddf2ff3` 至 R08-01/02 工作区。L2-R08-01-01（P1）重投回调之前的旧消息曾留下 pending，原审阅者按 `s06-885dd6b683d1`、`s06-df398c3c164e`、`s06-452100f9dd5c` 复审 resolved。R08-02 PASS。
- `/root/review_research`，定向 L2，R08-03～06。03/04/05 PASS。L2-R08-06-01（P1）筛选器不适用时出现零桶，L2-R08-06-02（P1）部分拒绝误删仍获权的空日，两项经原审阅者复核 resolved。L2-R08-06-03（P2）按冻结选择修复，原审阅者核对 `s06-915ea1d71095` 与 `s06-3d3910d8a873` 后确认 resolved。

- L2 追加用例与复验。`s06-885dd6b683d1` 捕获同 Run 旧消息实际完成、投递三处仍为 pending。`s06-df398c3c164e` 修后均为 sent，新发布 0、F 源访问 1、接受 7。`s06-57e7220f8f8a` 的两项空日 HTTP 反例失败，`s06-452100f9dd5c` 在最终站址范围下 27/27 通过。详细定位见 07。
- 系统与迁移 `s06-c414da6f4c1c` PASS，离线 `s07-b-6fab45c81227` PASS 并清理。静态检查、锁和纯规则类型检查 PASS。
