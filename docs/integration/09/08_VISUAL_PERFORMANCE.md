# 09.8 视觉、性能和工程回归

**19:50，最终产物前端相对预算有警戒，不记全绿。** [80 个隔离场景的正反序与同版重复](evidence/render-timings.md)：既有 real 研究渲染警戒不稳定复现，F 首页正批冷/热就绪超过 10%；研究页面单块稳定增加超过 5%，所在视窗总传输未超过。120 次实际翻页无状态错误。以上不是持久服务或物理帧率的证据。

**19:32，北京时间：后端最终全仓 PASS。** `e3df1fe3c7b5d7d8c64cf0c246aa828f2be5308b`，隔离 PG `s06-f530c63641f2` 的 `pytest.json`：**892 PASS / 0 FAIL / 0 NOT RUN**，源指纹 `a1d9bd6242de75d90c4a1f6e8a971ea3b7b93727af7485a3ba959f9f42d0c0de`；`V01/result.json` 确认 `action_exit=0`、隔离守卫和清理通过，剩余容器 0。含 `--scheduled-retry` 探针的最终源码，与先前 `s06-89b155da179f` 区分。

**19:19 北京时间，最终业务代码百万行 PASS。** `tmp/s07-evidence/s07-b-c54045da4df4/`，后端 `e3df1fe…`、源指纹 `2164d825…`；与全套 CSV 错开。隔离 F 的 1,000,000 个逻辑小时，5 个登录并发账号，R1/R2/R3/R4 各 50 个正确响应，0 预热错误。热 HTTP P95 **545.8 / 807.7 / 784.1 / 1552.3 ms**，预算分别 1000/1000/2000/2000 ms。`performance/1-R1.json` 至 `4-R4.json`、`manifest.json` 与 `V01/result.json` 给出 oracle、条件及清理；不是对任意实源宽目录的保证。

**最终 SPA 视觉与资源。** [真实只读七档补验](evidence/visual-route-sweep.md) 12 个状态 × 7 档，84/84、129 张图；[20 个重复导航周期](evidence/browser-resources.md)在冻结 F/real 产物复验通过，文档/DOM/监听器中位漂移均为零，堆 +2,018,676 B（限 2,097,152 B）；只对这组周期有效。

**19:09，北京时间。** M06 产品选择器最终配对：前端 `e4a7c6e13fe10a8561c8c064b748ab3800637fec` 的准确暂存树全量 382/382 Chromium（0 skipped/flaky，58 张图）、Vitest 99/99、类型、lint、F/real 构建和冻结输入/依赖通过。随后前端 `6d44e5b…` 仅保存实际 A/B/C 和 M06 核验器及导航。后端 `9923f4c…` 的独立暂存树 `s06-cee0a04268e9` 849 PASS，源和测试清理均有收据。M06 选择/续页与 M03 留存的两份定向 spec，在同一最终冻结树 Firefox 159 和 Linux WPE WebKit 27.2 各 **22/22**，scope 为 F 预览/real 协议注入，不是实体 Safari 或实库锁。在 `/tmp/aq-s09-picker-cross.yOYL8Y/{firefox,webkit}/{results.json,run.exit}` 核过运行结果。[实库交互耗时与主动末页](05_FRONTEND_ACCEPTANCE.md)分别记录。

**18:31 北京时间，M08 串行审计冻结版 PASS。** `/tmp/aq-s09-m08-commit.vJ4lIu` 从前端提交 `d96ca5cfbd09cf1643228c0c84f56eeb4cd236bc` 对应的实际暂存树导出。全量 Chromium 367/367，无重试、跳过或波动，58 张截图；99 单测、类型、全量 lint、双构建和冻结输入/依赖均通过。real 产物 201 文件、HTML `ceb7cadf…` 与实际挂载一致。随后仅新增两个实库核验脚本的 `8dab9b8…` 不改变 SPA。

**18:15 北京时间，M03 留存版前端暂存树。** 前端 `94c190d64f83a133f88826913c69ffc00e871dd9`，树 `47646994de4ee8349f448b87a027fd45cd5859b5`。`/tmp/aq-s09-station-commit.MSvcDa/` 的隔离构建从准确暂存树导出：类型、全量 lint、Vitest 99/99、F/real 构建、冻结输入/依赖检查均 PASS；全量 Chromium 366/366、0 skipped/flaky，保留 56 张截图。在同一冻结树开启专项截图的两项 M03 定向复跑 2/2，另存 `unknown.png`、`stale.png`，58 个截图文件的摘要见 `screenshots-full.sha256`。该套 real 协议注入不是正式源站故障；真实隔离整链证据见[来源故障](evidence/browser-faults.md)。

**17:30 M06 身份门控冻结版。** `/tmp/aq-s09-final-front-loopback.wyBQmM`：364/364 Chromium，0 重试、跳过、flaky 或失败；含上次超时的城市日报/全国列表及两条 M06 复核竞态。99 单测、类型、lint、F/real 构建和冻结输入/依赖复核通过。real 201 文件的清单 SHA-256 `eda81e17eb9691c9acbc97a1cbb6657393db9909ad5220358f666d759c5f2aa1`，HTML `5ab2721ddd63d83cb318cba04e21adb58ee1d71f725aff58857b0366a90e2730`。F 与 real 协议注入，不是业务库或 8099 的证据。

**M07 更新后的业务构建。** `/tmp/aq-s09-final-front-l2.iz5xs7`：Chromium 358/358，0 跳过、0 flaky，56 张图；类型、99 单测、F 和 real 构建通过。`dist-real.sha256` 摘要 `3a0f49ddcacf6736b0ba5a2efded01889fe84d7e8ec2297f71467e9a4dfb05e9`。冻结版 lint 唯一失败为 `verify-live-station-directory.mjs` 的常量循环条件；只改为同语义的 `for (;;)` 后，16:47 当前工作树 `npm run lint` 退出 0。冻结输入至工作树变动仅为两个不打包的实库验收脚本。此 Chromium 结果是 F 和真实协议注入，不是持久流程。16:49 实际站点及所挂 201 文件见[运行记录](01_RUNTIME_ENVIRONMENT.md)。

**读锁收窄后。** `s06-1104f93d3246` 全仓 837 PASS / 0 FAIL，含上次 10,000 行下载；`s07-b-ac9b18705e68` 百万行隔离 F、5 个真实登录的回环账号、200/200 正确。R1–R4 热 HTTP P95 `682 / 927 / 778 / 1507 ms`，预算 `1000 / 1000 / 2000 / 2000 ms`，两个守卫均确认隔离资源回收。不视作任意全国读或真实库存的 P95。另见 [84 个实库响应式状态与 129 张图](evidence/visual-route-sweep.md)。

**09.8-FE-04：集成快照通过。** `/tmp/aq-s09-final-front-integrated.WVYx0C`，基底 `c2818980…` 加 `input.sha256` 所列文件，含跨引擎、研究目录与配对修复。Chromium 355 PASS，0 FAIL、0 SKIP、0 flaky，56 张截图；99 单测、类型、lint、F/real 构建及输入/依赖复核通过。real 入口 SHA-256 `6f59b92b8ffbfe0fee4394cb84cb7b306e5ebbcbbda1e31981c68a14f7bfc604`。本组 F/real 注入不替代持久实例。

**CSV 失败复查。** `s06-5ab05288c883` 的 10,000 行下载返回 `503 database_unavailable`、SQLSTATE `57014`，最慢语句 5,003 ms，语句预算 5 s。原用例串行 `s06-36a2dc6079f5` 1 PASS：下载 200、2,937 ms、最慢 SQL 1,354 ms，字节/摘要、隐藏行、输入版本和上限断言未变。未改实现或预算；不是证明并行百万行是唯一成因。原全仓仍 FAIL，以错开规模负载的最终全仓另行验收。

**12 月 5 日复测。** 百万行 F，`s07-b-70f59794f780`，退出 0、清理 PASS。5 个并发账号、每种 50 次，R1/R2/R3/R4 的 P95 为 543/741/799/1570 ms，200/200 与 oracle 一致，无预热错误。`V01/result.json` 源指纹 `69af0f00…`。全仓 PG `s06-5ab05288c883` 则为 **829 PASS / 1 FAIL / 0 NOT RUN**，源指纹 `a8aefb26…`；`test_v12_csv_rows_hidden_records_and_new_input` 在下载回执检查第 421 行失败，进程退出 1，资源清理 PASS。不能用并发性能成功替代 CSV 回归。

[跨引擎](evidence/cross-engine.md)修复后原定 Firefox/Linux WebKit 各 48/48；扩展项 Firefox 54/55，账号 Axe 扫描的页面崩溃在修复前版本也复现。不是原生 Safari 或最终全站跨引擎签收。

**09.8-RES-01：[导航后资源释放](evidence/browser-resources.md)。** 两次独立回环 Chromium 的 20 / 30 轮导航分别创建并销毁 207 / 297 个 ECharts 标记；回到同一说明页后无图表、地图点及活动 interval，DOM 节点与监听器计数不变。十次在途请求均取消，回环服务未发送旧响应正文。预热后堆增长低于预设的 2 MiB 判据，但尾段仍缓慢上升，不作为长期无泄漏结论。

**09.8-FE-03、VIS-D-01。** 全量 Chromium 初次 337 PASS / 1 FAIL；单项复现为热力图测试在目录启用前点击。只修测试等待条件，保留原统计、读数、撤权断言，新快照 338 PASS / 0 FAIL / 0 SKIP（`/tmp/aq-s09-final-front-recheck.q96sG8/browser.json`）；类型、lint、96 单测、F 和 real 构建通过。这是隔离浏览器证据。另有[真实日报键盘与读数](evidence/daily-accessibility.md)：七档宽度及三项显示偏好 10/10 PASS；不是全站视觉签收。

**09.8-A06/CSV 增量。** A06 源资料、滚动报告和 A10 对照程序的中间快照 `s06-20b5cbab76cd` 全仓 810 PASS，修正上一轮 781 PASS/1 FAIL 的撤源测试钩子。随后的请求绝对截止专项 `s06-e8842e819612` 94 PASS，A07 末段性能修复 `s06-3675f0593ab8` 66 PASS。均非最终提交全仓回执。前端 CSV 修复的单独提交 `a57c9a3` 通过基于父树的独立快照类型和 11 项 Chromium；原 338 项整体验证的唯一热力图失败及其后续状态见[浏览器记录](evidence/browser-faults.md)。

**09.8-PERF-MILLION：PASS（隔离 F，不是业务库存）。** `.venv/bin/python -B scripts/verify_s07_host.py performance`，`s07-b-f3b5b413536c`，源码指纹 `a2c5c859…`。1,000,000 个逻辑小时记录、5 个真实登录的回环账号。四种形态各 50 次，实际最大并发均为 5，全部 200 个样本与独立计算一致；无预热或正式错误。24 小时明细 P95 449ms、200 小时分页 711ms、30 天按日比较 763ms、闰年按月统计 1374ms，分别低于 1000/1000/2000/2000ms。`tmp/s07-evidence/s07-b-f3b5b413536c/performance/{result,manifest,oracle}.json`；`V01/result.json` 核退出 0 及隔离资源回收。不把四种形态扩大为全部接口预算 PASS。

**09.8-VIS-M01-01（PASS，版面边界与地图交互）**：`site-governance-r5`，普通会话，首次加载实际 Batch 11 的 335 个点。在同一已加载快照下顺序改变到 1920×1080、1440×900、1366×768、1280×800、768×1024、390×844、320×720。各档页面滚动宽等于视口宽，汇总、列表和地图边界均在视口内，335 点仍在 DOM。桌面缩放、平移、复位也通过。输出 7 张同源截图与 `evidence/m01-b11-viewports.json`（仓外）；390px 的列内滚动没有使整页横向溢出。复验：前端根 `node scripts/verify-live-map.mjs --viewports`，普通凭据由 stdin 提供。本项不签收全页视觉、地图/趋势的首屏顺序、其他浏览器或七档逐项设计评审。

**09.8-DES-01 静态设计规范：PASS。** 前端 `DESIGN.md` 与起点 `7b86b724` 无差异，SHA-256 `af338a184245fb0352d6da35419c4d39c1c0a02ebbd05093909cea7dc7ac4480`。固定 `@google/design.md@0.4.0` 经 npm 官方 registry 执行 `designmd lint DESIGN.md --format json`，退出 0；再对原 JSON 执行 DESIGN.md“机器门禁”的精确允许清单，退出 0。46 项已列装饰 token 警告、1 项 `x-aq` 扩展提示、1 项信息、无其他命中。此前离线缓存缺失不算验收。本项不证明浏览器视觉一致或响应式回归。

**09.8-ENG-01 后端全仓：PASS（中间源码快照）。** `.venv/bin/python scripts/verify_s06.py pytest`，隔离 PG `s06-81803c735fb2`，751 PASS / 0 FAIL / 0 NOT RUN。逐例与源码指纹在 `tmp/s06-evidence/s06-81803c735fb2/pytest.json`。静态检查 `scripts/verify_s07_regression.py --static` 收据 `tmp/s07-evidence/s07-static-6040dbb5f161/regression.json`。中间版本不得替代最终树的适用复测。

**09.8-PERF-L**：实际 7,098 条 L 上的热读诊断、覆盖 SQL 优化及同刻全国回验见[数据专项](03_DATA_VERIFICATION.md)。这不是百万行、多用户并发、30 日 M10 满载或七档视口的验收。

**09.8-PERF-M10，`L2-09-M10-07`：FAIL，open。** `/root/m10_review` 在持久库之外，以具名账号调用 30 日 `metric=writes`。隔离收据 `tmp/s06-evidence/s06-92195eebd63c/V01/m10-scale.json`：30 窗、336,210 个新增键，203 条 SQL、9.08 秒、503（最终聚合语句超时）；720 窗、355,530 个新增键，1,922 条 SQL、10.27 秒、503（逐窗检查用尽事务预算）。独立 SQL 均取得完整 30 桶。后续只读 `EXPLAIN ANALYZE` 实验 `s06-a4d44dc09d32/V01`：两层 Run 资格子计划重复执行 336,210 次，原聚合 26.60 秒，物化一次获准 Run 的等价试算 1.79 秒；歧义贡献和普通重复回执保持原计数。这只是根因证据，并非已修复或已签收。复现工具在本机 `/tmp/s09-m10-scale.py`、`/tmp/s09-m10-plan.py`，正式回归不得沿用诊断用的放宽时限。两实例均回收。

**09.8-FE-01 全量 F/real 注入：FAIL（修复前）**。Chromium 158，隔离回环、2 workers、零 retries：317 项，313 PASS、3 FAIL、1 SKIP。桌面来源说明 6 项超出版式的单行预算；另两项仍查找旧文案；唯一跳过为可选截图输出。收据 `/tmp/aq-s09-full-browser.RtSlp8/result.json`，非真实 API 验收。缩短来源摘要、保留完整署名及独立来源边界后原三项均通过。公共/认证 10 项再跑时发现认证表单尚未挂载便读取空字号基线；改为先等真实提交按钮可见，10/10 PASS，未放宽字号、排版或无障碍断言。全量最终复测尚待。

**M10-07 的原始复现已解决。** `/root/m10_review` 重新核对相同源码指纹的 `s06-4ed8d9a3c68e/V01/m10-scale.json` 与 `s06-b60d5865a201/pytest.json`：两种 30 日负载各三次 200，30 桶逐项匹配独立 SQL；25 条 SQL，请求 4.02–5.84 秒，隔离 PG 回归 27 PASS。未放宽时限。新 Finding `L2-09-M10-08`：一个多尝试窗口会让整段时间退回逐窗检查，单尝试负载不能签收该分支。此版尚未换入持久 Web。

**M10-08 已独立关闭（`/root/m10_review`）。** 以窗口为界分开可批量证明的修订和需逐窗核验的例外；保留同一授权上限、原始贡献规则和会话后复核。`s06-b4151ce0201c` 36 PASS。源码指纹 `e7a99013…` 的 `s06-2136cb8643ef/V01/m10-scale.json`：单日一窗 336,210 键、逐小时 355,530 键、逐小时含一满包重试 355,530 键，各三次认证 GET；9 次均返回 200、30 桶与独立 SQL 一致，分别为 25、25、39 条 SQL。重试窗含 11,207 个键，三次 5.51、5.41、5.82 秒。一次性 PG 已回收。不是每小时满包、多异常窗或带筛选满载验收。

**09.8-FE-02 全量 Chromium：PASS（此工作树，F 与 real 注入）。** `unshare -Urn` 只启用 `lo`，2 workers、0 retries，318 PASS、0 FAIL、0 SKIP，含桌面与移动的四张 403/404 截图。`/tmp/aq-s09-loopback-browser.d6UAME/result.json`，总时长 373.86 秒。上一轮主机网卡环境 316/318，已保留资源 `ERR_NETWORK_CHANGED` 及一次 390px 404 标题未挂载的收据；后者没有被证明与网卡同因。没有放宽断言或添加重试。独立来源页提交 `adeb453c44e1cd08335557f60aef3def55cfb465` 的暂存树另验 typecheck、lint、F 构建和 14 项定向浏览器，父/树/补丁提交后完全一致。这不是全站 real API 或视觉终审。
