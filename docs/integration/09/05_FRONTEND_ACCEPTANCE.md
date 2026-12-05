# 09.5 正式页面逐项验收

**09.5 页面功能初验 PASS（不替代逐时源对账、性能复测或 09.9）。** 复查 `src/router.ts` 的 19 个命名路由：M01–M10、公开说明/来源、注册/登录、工作区、403/404 及页内入口的逐项对应见[反向索引](evidence/frontend-route-coverage.md)。实际服务与受控故障证据分开：

|范围|已核的关键行为|
|---|---|
|M01–M03 观测|[全国同刻 338 城](evidence/live-national-b56.json)、北京 C 与 T 独立、8 页站点目录、日报与站点详情、完整历史和返回；[最终 SPA 流程 A](06_E2E_WORKFLOWS.md)核过新旧两个时次。M03 来源断开时保留有效零的部分是[隔离恢复](07_EXCEPTION_RECOVERY.md)，不是人为中断外源。|
|M04–M07 研究、查询及个人空间|[三种方法与七档实际结果](evidence/live-study-visual.md)、A07 双站比较/A03 城市统计、明细证据与分页、[4 个真实 H 下载的文件内容及隔离](evidence/live-h-export-workflows.md)；[M06 深链与主动末页](evidence/live-m06-query-products.json)；[流程 B](06_E2E_WORKFLOWS.md)及本页 M07 的收藏、资料、改密、方案、票据及第二用户拒绝。|
|M08–M10 治理|计划/账本/Run/Window/历史导入、对象审计与本人回执；真实质量事件及修订证据、运行健康与来源、按窗/按写入趋势及首写诊断：[操作回执](evidence/admin-operations.md)、[流程 C](06_E2E_WORKFLOWS.md)。失权、冲突、坏游标和错误反馈在隔离环境验；不重复认领已处理事件。|
|公共、账号和系统|本页 `09.5-PUB/SYS` 的真实结果及[七档只读实拍](evidence/visual-route-sweep.md)，配合冻结版 `public-auth`、`identity-feedback-real`、`system-real`、`workspace-lifecycle-real` 等验证桌面/移动、拒绝及恢复。|

最终 `e4a7c6e…` 的 `browser.json` 计 55 份 spec、382 PASS、无失败/跳过/flaky；不是把每个注入场景称为实库事实。页面初验不证明 A02 已自然到期，也不把 M01/02/03 在新见证 Run 的源值核对提前签收。

**09.5-M06-WIDE 已修复，正式同源复验 PASS。** 12 月 5 日 18:56，后端 `9923f4c…` 的产品代表投影 + 前端 `e4a7c6e…`，不改 5s/15s 阈值。普通账号从默认页 0.433s 见条件，3.859s 见可选产品，5.844s 实际依次选好 S/H（旧版 23.098s）；A07 手动续批并选择 2.579s，保留原选项。深链原表 4.757s，主动展开选择其他 H 3.213s（旧版 21.610s），原表仍在。未触发无产品范围的完整对象目录。另于 19:02 主动翻完 S 产品的 16 页，逐页核当页 API、无重复，1,600 个可选站址，过第 900 项及末批非首项实选；这次主动遍历用 25.419s，不是默认交互，也不冒称独立 SQL 枚举。仍区分累计有历史的 1,601 个站址。见[新两次实测](evidence/live-m06-query-products.json)，原失败见下。

**18:14 北京时间，M06 宽目录诊断（不计页面复验）。** 同快照配对，24 页、2,304 条完整结果和解码游标相同；限块版 18.864s，仓外两层候选 15.410s，尚不含 HTTP/浏览器。另一候选的单条 P3 资格 SQL 为规划 924.760ms、执行 5.546ms，未使用 JIT；该比例不是所有目录页的测量。原限块查询的两页合计在默认 `join_collapse_limit=8` 为 2.856s，局部设 `4`/`1` 恶化至 13.870s/13.883s。两条候选均未采用；未提高超时或放宽 15s。脱敏收据 `/tmp/aq-s09-wide-catalog-layer2-paired.jsonl`、`/tmp/aq-s09-wide-catalog-layer2-explain.8ssYbr`、`/tmp/aq-s09-wide-catalog-planner.02f3ZZ`。

**09.5-M06-WIDE：实际可选 PASS，总用时 FAIL。** 12 月 5 日 17:57，限块版 Web `017c5294…`、SPA `5ab2721d…`，普通账号未提交观测查询表单。默认页在 420ms 内显示条件，但到 21.904s 才出现第一个产品选项；在 23.098s 选完 A07（1,600 个可见站址期）、UCI H（2 个）。已选 A07 深链 4.269s 显示原观测；用户主动展开后 21.610s 才可选 H 的站址期，原结果未被覆盖。两次未限定目录各 24 页、均 HTTP 200；选项数与同一会话目录吻合，没有把累计库存 1,601 个站址直接当成 1,601 个可选项。超过本次独立设置的 **15s 整条交互判据**，不是单页 Axios 超时。首轮另有核验器定位失误；[两轮状态、逐页计时与范围](evidence/live-m06-wide.json)。

**09.5-M05-C-HOUR（实库 PASS）。** 北京 A03 的 `[02:00,14:00)`：分别在统计和 Pearson 工作台选产品 2、北京、指标。两个页签都只发一次产品投影、一次该产品明细，没有全国目录续页。统计主图数据表 12 行和原回执的时间、值、单位、质量相符。Pearson 表单的 24 个实测点匹配，页面不显示系数和散点，配对明细两页合计 24 条逐行通过。[输入版本、页面断言和耗时](evidence/live-city-statistics-browser.json)。按日 API 另有[独立对账](evidence/live-city-statistics.json)，没有据此宣称按日页面通过。

**09.5-M04-S-PAIR（实库 PASS）。** 北京 A07 Batch 9/12/15，02:00 至 05:00 左闭右开。从正式工作台选择产品、北京、两个站址和 AQI，12 次 `catalog/series/` 均 200，比较 POST 由表单发出。[实库收据](evidence/live-station-comparison-verified.json)：覆盖表和 SQL 相符，配对弹窗 6/6 个原值、3 个差值及相对差值正确；图表表格 6 个点、6 个支撑按钮，未带 CSRF 的同一 POST 返回 403。`E_common/P` 未知，不展示整期排名或平均差。SPA `/assets/index-Bwk-sfor.js`、Web `f56387bf…`。复验：后端 `.venv/bin/python -B scripts/s09_verify_station_comparison.py`，普通账号由 stdin 提供。早期直接 API 或旧图表核验不计为此次页面成功。

**09.5-M02-S-PAGE（实库 PASS）。** 北京 A07 Batch 9，12 月 5 日 02:00。执行后端 `.venv/bin/python -B scripts/s09_verify_station.py --batch 9 --city-code 110000 --credentials-stdin --directory-browser`，普通账号由 stdin 传入；退出 0。SPA `/assets/index-DfnuCCHm.js` 从 M02 按服务端游标点击七次下一页，八页行数 `3,3,3,3,3,3,3,2`，逐页名称、站点与站址期和原批次 SQL 集合 23/23 一致，末页无下一页。再逐页回到第二页，打开站点 6／站址期 6，详情 7 项修订匹配；「返回城市详情」回到第二页并还焦原链接。全程无 API 错误、外部请求或未捕获页面异常。真实返回并非仅验证 URL。只涵盖固定历史首批，不断言新时次一定已有站点观测。

**09.5-PUB/SYS：当前 real 构建 10 PASS。** `scripts/verify-live-public-system.mjs` 在 1440/320 px 直接访问说明、来源 D 深链、匿名管理深链（转登录且保留目标）和不存在的 SPA 页面；另以普通账号在 390/1440 px 访问运行管理，核真实 `capabilities` 后拒绝，标题获得焦点。API 未知路径返回 HTTP 404 而非 SPA 正文，页面无异常/横向溢出/非法请求。截图和 `receipt.json` 在私有 `evidence/public-system-9wpDHw/`；对应 SPA `ae9cd9b0…`。这不代表具名管理账号的移动深链已经通过。

**09.5-M02/M06-A06（PASS，真实 Batch 44）。** M02 从同城目录明确选择 A06 后，M06 的 98 个认证读均与来源首次回执、PG 修订一致。七项指标有 9 个实际页面操作，另核同日 A02 AQI 与空 O₃ 不串产品，返回正常。[实源对账](03_DATA_VERIFICATION.md#093-a06-01-北京滚动日报首批)。隔离注入另验目录续页 503 保留已核产品并提示不完整，401/403 不保留旧日报，身份切换挡住迟到响应。原 `/root/supplement_review` 定向复核 `L2-09-A06-04 resolved`。

**09.5-M07-03 连续复验 PASS。** 12:42，`site-study-catalog-r1` 与新版 Web 上 `scripts/verify-live-research.mjs --resource-lifecycle` 在一次真实浏览器运行中完成：研究三种方法、46 对数据、CSV 59,797 字节、第二用户逐资源拒绝、原方案 v1→v2 改标题→v3 改条件、重跑、票据详情及本人删除后 GET/下载 404。[本轮回执](evidence/live-study-lifecycle.json)。脚本先前两次在删除方案后的列表验证失败：第一遍读到了刷新前导航响应，第二遍遗漏了空态段落内的导航链接。两次原方案均核实 404，只对各自仍存在的本轮票据执行一次删除并复读 404。修改的是核验器；新版本等待页面的列表结束加载，再独立比较认证列表、页面中的目标 ID、空态全文与链接。成功一遍创建的两项也均已清理，不重发删除。

**09.5-M02/M06-A02（首包 PASS）。** 北京 M02 → M06 查询 2026 年 12 月 4 日的正式 CNEMC 城市日报，切空日再返回 M02，均经实际 Chromium 验证；[来源、SQL 和页面口径](03_DATA_VERIFICATION.md#093-a02-01-全国日报首批)。日报 D 与北京小时 C、近期趋势 T 各用自己的产品和时间键。

**09.5-M04-01 / M07 编辑回访：PASS。** 第三次连续运行在选择 NO₂ 时超时。对原 v2 方案的只读复现发现，目录尚未返回时纵轴已能打开、无选项并显示内部 `metricKey`。`AnalysisFilters.vue` 改为在正式目录就绪前禁用依赖目录的选择器，仅呈现占位，保留草稿和已应用结果。定向 Chromium 22 PASS，含挂起目录后放行；typecheck、lint、real build PASS。`site-study-catalog-r1` 续接同一对象，实测占位且禁用，随后 PM₁₀ 与 NO₂ 的选项可读，修改到 v3 后刷新，重跑的 `input_version` 完全吻合；只移除此轮方案、票据，元数据及附件均 404。[浏览器收据](evidence/live-study-catalog.json)。原三次调试的资源都已清理。连续脚本最初的 10 秒超时没有相应 PG 锁证据，不能归因于特定写者。

[按 19 个命名路由核对的功能与证据](evidence/frontend-route-coverage.md)区分实库浏览器、隔离响应、路由存在及未验分支。实际 CNEMC 站点比较的 SQL/API 通过；此前工作台在读取目录时返回 503，不能用直接 API 请求代替整页签收。

## M01 全国首页

|ID|入口、预期与验证|结论|
|---|---|---|
|09.5-M01-01|`/app?standard_series=HJ633-2026` 的四页列表、全图点位、统计、榜单、24 槽及键盘联动；首窗独立 SQL/真实页面，见[详细核对](03_DATA_VERIFICATION.md)。|PASS，限 00:00 真实窗口。|
|09.5-M01-02|正式地图原来有缩放按钮，但没有拖动或滚轮处理。修复后鼠标指针锚定缩放、放大后拖动、边界及复位操作只改变 SVG 视窗。没有重绘底图、修改点位坐标、玻璃材质、键盘选城或 API。Chromium 注入用例验证指针锚定、Ctrl+滚轮交浏览器、退出恢复全域、复位不改选城；真实 338 城页面验证缩放、实际指针拖动、复位及未误选。|PASS。真实 1440×900 截取地图面板（仓外）：`~/.local/state/air-quality-s09/evidence/m01-map-2026-12-04T16-00-00.000Z.png`。|
|09.5-M01-03|同会话、同已应用条件读全国快照：网络、限流、5xx 可保留之前的合法快照并注明原时刻；陈旧下钻链接隐藏。切换查询、会话或权限后不显示旧结果，失效游标回退失败时不恢复旧页。Chromium 注入 503 → 恢复、409 → 首批 503、403 → 清除。|PASS（确定性浏览器故障注入；不是源站故障）。|

两项改动遵循前端 `DESIGN.md` 的地图与刷新规则。参考仓内 Apple 指南副本 `Gestures / Best practices`、`Accessibility / Mobility`、`Pointing devices / Best practices`；不以拖动替代已有按钮/键盘，也不拦截系统缩放。当前真实构建 `index.html` SHA-256 `40b28fdfbe2778ee0841e9fc89c562e41058987cd4ae4b87af6b369cde49b9f5`。类型、lint、96 单测、13 项定向浏览器及 real build 通过，>500 kB chunk 提示留供 09.8 评估。此表不是全站视觉签收。

**后续校验**：01:00 第二窗列表、地图、榜单和逐时表见 [09.3-L-02](03_DATA_VERIFICATION.md)。M01 读取新选城时遇暂态错误，保留同条件的已核快照、清除未确认 `focus_city` 并隐藏下钻；不把暂态失败提示为撤权。`/root/frontend_baseline` 已定向复核 P2，真实多产品快速切换与中止后的旧事务锁重叠（P3）仍需单独复验。研究目录串行化和真实流程见 [09.6-B](06_E2E_WORKFLOWS.md)。后续 real 构建 `site-m01-focus-r1/index.html` SHA-256 `59b026e99d23aa9ea8cba0adc3cd78cc4f7c3cfa4d646f99bb701fb8561d40a5`。

## 09.5-M03-01 真实有效站和全缺站（PASS，首包详情）

[北京 A04 SQL/API 核对](03_DATA_VERIFICATION.md)后，Chromium 以真实表单登录并从 SQL 选一个全有效站和一个全缺站。万寿西宫（station/epoch 3）七项有效修订与详情响应相符，最近观测表展示六项浓度的值、单位、时间和署名；官园（7）站点标题仍在、有效读数为空、六项显示 `—`，不是零。两页均无 API 错误或未捕获异常。截图位于仓外 `~/.local/state/air-quality-s09/evidence/m03-b4-s3.png` 和 `m03-b4-s7.png`。仅覆盖该时次两种状态，不证明多窗趋势、同城比较或流程 A。

## 09.5-M02-01 北京 C 快照及 T 滚动序列（PASS，首个 C 窗）

`scripts/verify-live-city-series.mjs 6 7` 以本地普通账号从 stdin 登录；对 A05 Batch 6、A03 Batch 7 分别核首次来源贡献、有效城市身份、当前修订和正式页面。T 的 AQI 有 3 个实得时次（00、01、02 时）、其余 21 槽标缺测，真实图表和数据表全部 24 槽同 SQL；不把 21 个缺槽推定为源包中 21 个原始行。C 同刻 AQI 与六项浓度的值、单位及七个 API 修订完全对应 Batch 7。截图 `~/.local/state/air-quality-s09/evidence/m02-c7-t6.png`。多时次 C 历史、站点联动和完整流程 A 另验。
## 09.5-D-01 深圳日报跨页（PASS）

Web `35dd8a9f…`、`site-daily-r2`。以洛杉矶浏览器时区走 M02 → M06：正式目录中的 `product=7,city=340` 链接自动应用，逐日核 11 月 29 日至 12 月 3 日五份地方日报的原预览、SQL、API、表格和署名抽屉。12 月 4 日为合法空日，返回城市页后官方日报链接可见。读取已选 D 产品不再等待全国站点翻页；选择其他产品保留完整目录。F 与 real 注入的 21 项定向浏览器回归通过（`PLAYWRIGHT_F_DEV=1`）。深圳 D 不是 A02/A06。

## 09.5-M07-01 本人资料及会话（PASS）

**09.5-M07-03 方案编辑、重跑、删除及票据管理：PASS（分段真实浏览器，非同一遍全程通过）。** 仅对专用账号、该轮 201 新建的 UCI #4 方案及本人票据操作。M07 查看票据详情，核创建、到期时间和明细类型；改标题 `PATCH 200`，版本 1→2。原验证在快速刷新/返回时未等页面就绪。续接既有方案，复核新标题，进入工作台将纵轴 PM₁₀ 改为 NO₂，运行后保存条件 `PATCH 200` 到 v3；刷新后复跑，指标和完整输入版本均与编辑后分析相同。仅删除原方案、原票据，各 `204`，本人逐个 GET 及附件均 `404`；第二账号在删除前直接读两项及附件均 `404`。[续接回执](evidence/live-edited-resources.json)。两次验收创建的资源均已按本轮 ID 精确清理，不重发。新增 `scripts/verify-live-research.mjs --resource-lifecycle` 限专用账号与本轮新建对象。最终版本的连续端到端复验仍待。

`site-governance-r5`，新建专用普通账号，真实 Chromium。前端根 `node scripts/verify-live-profile.mjs` 从 stdin 读私有测试凭据，要求注册 POST 201 后才允许改密。先登录至资源概览，在账号抽屉保存姓名（PATCH 200），刷新后本人标题与全站菜单一致。改密 204，原已登录 Cookie 在独立 context 被拒（403 `not_authenticated`）；新密码重新登录，已保存姓名仍在。显式确认退出 204，访问 `/app/me` 回登录页，认证 GET 同样 403。执行输出仅含步骤、方法、路径与状态，见[收据](evidence/live-profile.json)。未改现有研究或治理账号。

## 09.5-M07-02 收藏与首选产品（PASS）

同一专用普通账号在 M02、M03 实际创建北京城市收藏 1（C #2）和站点收藏 2（S #3），各一次 POST 201。原 Web 在首选弹窗遍历全站目录，无法及时列出候选。改为按该城市或站点筛可读候选。`site-favorite-scope-r1` 的 Chromium 登录同一账号，续接原 ID：刷新后列表一致、两条详情路线分别保留产品和站址期，浏览器后退与「返回我的空间」分别把焦点交还对应详情按钮。第二账号两个 GET 均 404。北京首选只经过一次候选 GET（1,561ms），选择 T #6，PATCH 200；刷新进入同城 T，趋势 GET 200。最后仅删除本轮两条收藏（各 204），本人精确重读均 404，刷新列表为空。[浏览器收据](evidence/live-favorites.json)。原 ID **不再重用**；后续在空的专用账号用前端 `scripts/verify-live-favorites.mjs` 创建并清理它自己本轮的两条记录。
