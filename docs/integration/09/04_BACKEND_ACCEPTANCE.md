# 09.4 后端业务能力与入口

**09.4 能力清单初验（不是独立终审）。** 当前 OpenAPI 51 路径/68 操作与[三张逐操作表](evidence/admin-operations.md)无遗漏或重复（账户 26、观测研究含底图及旧 F 15、管理 27）；[11 个项目命令与 6 个 Celery 任务](evidence/admin-cli-tasks.md)按入口分别取证。已有库存 M10 Window 10 的单站 AQI 首个有效写入、M08 两项原版本变更及本人回执均补做了认证 HTTP 与 SQL。行级见证、负测、隔离故障和正式页面不互相替代；最终代码版本仍按 09.8 复测。

**09.4-C-STAT：北京 12 小时实源统计 PASS。** [独立首次回执与认证 API 对账](evidence/live-city-statistics.json)覆盖 12 月 5 日 `[02:00,14:00)` 的 12 个 A03 批次。PM₂.₅ 小时桶、一个截断日桶、分位数、箱须、直方图及 12 项有效明细匹配；PM₂.₅/PM₁₀ 有 12 对实际配对，4 页 24 条明细匹配。因应到分母未知，`E_common/P` 保持未知，不披露系数、散点和整期均值。不是完整日报或长期统计。

[管理命令、Celery 任务与质量冲突](evidence/admin-cli-tasks.md)：11 个应用命令、6 个后台任务已按实际注册反向核对；`s06-bcdf3ecced4a` 84 项隔离 PG 测试通过。`s06-6740e16a6aae` 另验真正的队列消费和重复投递。命令注册、服务调用和 Worker 成功没有混为同一结论。

**09.4-M10-02 A07 默认覆盖与写入量分验。** 三个真实满包（Batch 9/12/15）下，旧默认趋势 10.03 秒 503，PG 在 `first_receipts.exists()` 语句超时；同次 `metric=writes` 返回 200，不掩盖整次浏览器失败。修复仅在已证实 `full` 且 `selection.mode=all` 时省略向 PG 传回全部获权 item_key；从已归因的回执直接筛接受项和同批次，不放宽部分可见、时窗或会话边界。隔离 `s06-5ca758dc0c3c` 36 PASS。真实 Web `8832f880…`：前端根 `node scripts/verify-live-writes.mjs 3 --a07-windows`，普通的具名诊断凭据经 stdin 提供。[独立七桶对账](evidence/live-a07-operations.json)：不带 metric 的默认 HTTP 200、5649ms，窗数 3、E 未知、O=33621、V=31964、首次回执 3/3、执行样本 3；其余六日均无窗。写入量同七日独立 SQL 及图表：33,621 个新增键，零源修订。默认查询和写入查询的首条回执含义不同。此证据不包含任意产品、筛选或更大规模默认趋势的性能。

[账户与个人资源逐操作表](evidence/account-operations.md)：26 个 operationId 的本轮成功见证、拒绝及尚缺分支。与下方 68 个操作的结构清单分别计数。

[观测及研究逐操作表](evidence/read-operations.md)：13 个具名操作的实际成功断言、公开底图、旧 F 端点及缺证分支。Pearson 属于 `readStatistics` 的方法，并非额外一条 API。

[采集、质量及运行管理逐操作表](evidence/admin-operations.md)：除账号管理以外的 27 个操作。旧 F 投递 202、Worker 成功及普通账号回读 200 已由独立回环实例 `s07-b-0a7c59c4a811` 验证；源码指纹 `f874ae96…`。各表逐项标明实库、隔离夹具及未覆盖分支。

**M10 最近一次复验（12 月 5 日 03:34）**：`site-governance-r4`，`verify-live-writes.mjs` 顺序重跑 Product 1/5，SQL、七个自然日的图与表为 7,098/161 个新增键，源修订均为 0。管理 GET 改为同会话排队；失效的未发请求跳过，在途请求仍占队但结果不再交付，换账号则取消传输。原审查会话 `/root/m10_review` 已对 `L2-09-M10-05`（挂起账本后仍可切换）和 `L2-09-M10-06`（同会话已发请求的队列寿命）定向复核关闭。该结论不含规模性能或管理工作区切换的间歇失败。

## 09.4-01 现行面核对（PASS，仅结构）

Django resolver 与 OpenAPI：51 条 API 路径、68 个唯一 `operationId`，其中 29 个管理操作、21 条管理路径。`/health/ready/`、原生 `/admin/`、可选的 HTML SPA 分列，不虚构 REST 操作。复现：`scripts/verify_s06.py pytest tests/test_s07_contract.py`，其中 `test_resolver_operation_diff_and_converter_contract` 把真实 view/method/converter 与规范逐项匹配。独立只读定位 `/root/runtime_baseline`（2026-12-05），不是业务 HTTP 验收或最终审查。

12 月 5 日复核：解析当前 OpenAPI 的各方法 `operationId`，与 `evidence/*-operations.md` 三表首列作多重集比较。OpenAPI 68，三表 68，缺项、额外项、重复项均为 0。三表含每个操作的直接成功见证；正式环境适用性和缺少的分支仍按行记录。

|反向业务入口|页面/正式 CLI 和数据模型|现有证据与尚未覆盖项|
|---|---|---|
|管理目录、Job、计划、Run、Window、本人命令回执|M08；`cnemc_register`、`s08_register_schedule_template`、`s03_reconcile_due`；Job/WorkWindow/Run/Batch/Receipt|[实际登记、投递和重试](02_REAL_DATA_COLLECTION.md)。每个动作的权限、重复命令及浏览器流程 C 尚待。|
|历史导入和状态|M08、`s02_register_uci`、`s02_stage_uci`、`s02_redeliver`；StagedInput/ImportAttempt|[H 导入](03_DATA_VERIFICATION.md)的同一 attempt、状态和 SQL 已验；不是直接从网页上传。|
|质量事件、裁决和证据、对象审计|M08/M09；QualityIssue、revision、Receipt；站址 `catalog_evidence` 与 `stations/{id}/changes/` 各验自身入口|A04 七条实缺测。具名操作、冲突重试及隐匿待验；站址变更 API 不要求虚构 Vue 页面。|
|诊断健康、趋势|M10；ServicePulse、Run、Window、修订、来源回执|基础及重启证据见 [09.1](01_RUNTIME_ENVIRONMENT.md)。写入日与业务窗分别验。|
|账号、Session、个人收藏/方案/票据和 CSV|公开注册/登录、M02/03/06/07、受控账号 API 和原生 `/admin/`|[真实注册/CSRF](01_RUNTIME_ENVIRONMENT.md)、[流程 B](06_E2E_WORKFLOWS.md)；受控账号、原生站与个人资源其他分支另验。|
|观测、对比、统计、下钻|M01–M06；City/Station/SiteEpoch、城市/站点逻辑键与修订|[L、H、A04](03_DATA_VERIFICATION.md)；C/T/D/A07、多次在线时次和长窗分别收据。|

其他入口：`init_public_catalog`、`import_shenzhen_daily` 是当前正式命令；`s03_register_job` 为 F，`register_shenzhen_daily` 是退役提示（非正常导入路径）。任务：`collection.execute_run/reconcile_due`、`observations.import_history/expire_stages/expire_research`、`samples.process_fixture`。F API 与任务只在一次性环境验；预备测试名称不计 PASS。主机启动/停止、库备份与恢复单列 09.1/09.7。逐操作成功和适用拒绝证据现见上方三张表、隔离完整回归及运行专项；历史受限／不可逆分支不在正式库存人为触发。

## 09.4-M10-01 写入日 SQL 与页面

**A07 三窗复验（05:09）**：Web `8832f880…`、Product 3、同一七日跨度的[真实收据](evidence/live-a07-operations.json)。默认覆盖请求不带 `metric`，HTTP 200、5,649ms；3 窗、首次回执 3/3，`E=null / O=33621 / V=31964`。写入量另按新增键 33,621、源修订 0 对账。`/root/m10_review` 已独立核收据与核验器，关闭 `L2-09-M10-09`；不外推至规模上限或时延均值。下文为先前产品、构建的收据。

Web `aaa26410…`、real 产物 `site-m10-r4`。以具名诊断/审阅账号走 `/app/manage/operations`，在实际目录中分别选 `cnemc · L · #1`、`cnemc · S · #5`，应用条件、切换写入量、查看数据表并返回覆盖率。两产品的七日 `[2026-11-29, 2026-12-06)` 均逐日匹配独立 PG 聚合。12 月 5 日 A01 首两窗 4,732 个新增键，A04 首窗 161 个新增键（含缺测），源修订数皆为 0；其他日期为可见零。调试时目录读取把 Job/指标等表单字段错误传给仅按日期读取的目录而致 400；已显式限定目录请求参数，换版后两轮均无 API 错误。截屏 `m10-writes-1-2026-12-05.png`、`m10-writes-5-2026-12-05.png` 存仓外私有 evidence。复验：前端根 `node scripts/verify-live-writes.mjs <产品 ID> < "$HOME/.local/state/air-quality-s09/operator.json"`。日后复验读取更新库存，不能把此收据当作未来窗结果。单窗首写和授权范围、旧版响应与规模专项不因此整体签收。
**第三窗与全国站点上线后的复验**：Web `35dd8a9f…` + `site-m10-serial-r1`。A01 7,098 新增键、A04 161 新增键，两者源修订数皆为 0。按七日逐桶比对 SQL、HTTP、图上读数与表格通过。曾在没有其他验收流量时复现 `purpose=ledger` 503：同一页面并发默认趋势与账本目录，PG 记录 `observations_source` 元组锁超时（1 秒）。先完成默认趋势，再按已选产品取账本；未延长超时，默认趋势拒绝不取消目录独立披露的写入能力。前端定向 9/9 PASS。30 日满载仍待测。
