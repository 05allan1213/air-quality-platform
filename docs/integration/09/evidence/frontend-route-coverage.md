# 09.5 / 09.8 前端反向覆盖索引

**19:37 功能初验更新。** 以 19 个命名路由反核未增删。下表和“补验顺序”保留为 14:17 快照；其列出的当时缺口不等于现在仍未运行。[页面初验](../05_FRONTEND_ACCEPTANCE.md)汇总当期实证；M06 宽目录与实际 CSV、M08 对象审计、M03 断源、最终配对的 A/B/C 及七档均有后续收据，RUM/真机/屏幕朗读不在自动化通过范围。

2026-12-05（北京时间）；只读盘点当前实现及已有回执，不启动服务、浏览器或采集。本页是证据索引，不是另一份验收总表。**实库**指正式 SPA、真实 Django Session 与持久 PG；**隔离**指 F 或 real 客户端注入；**未确认**指没有定位到足以签收该分支的当期结果，不等同于产品故障。

## 基线与当期工程回执

**16:15 更新：**下表为 14:17 盘点快照；以下是其后已得到的实证。M02 北京 23 个站址经真实页面八页、第二页下钻后还焦，[详见专项](../05_FRONTEND_ACCEPTANCE.md)。M04 [A07 双站六点及差值弹窗](live-station-comparison-verified.json)、M05 [A03 两种表单与配对明细](live-city-statistics-browser.json)均通过。公共/系统页的真实证据及 M07 账号隔离见[页面验收](../05_FRONTEND_ACCEPTANCE.md)。短程[20/30 轮资源释放](browser-resources.md)、[Firefox/Linux WebKit 定向项](cross-engine.md)和[12 个真实状态 × 七档视口](visual-route-sweep.md)均有当期数据；不等于长期无泄漏、原生 Safari 或七档有结果的研究图。隔离 Chromium 集成版回归为 355 PASS，见[工程专项](../08_VISUAL_PERFORMANCE.md)。

[实际 router](../../../../../air-quality-frontend/src/router.ts)有 19 个命名路由；[管理路径](../../../../../air-quality-frontend/src/shared/managementNavigation.ts)和[旧路径](../../../../../air-quality-frontend/src/shared/legacyOverviewPaths.ts)来自实现。`/` 与 `/app` 是同一个 M01；`/city`、`/analysis`、`/quality` 是到 `/` 的非命名重定向。M04/M05 共用 `/app/analysis`；M06 两类页面和研究支撑不是三个独立路由。M08/M09 有三个命名详情深链；账号设置、工作区核验失败、资料证据和确认面板在所属页面内。`/app/manage` 未注册，应为 SYS-404。原生 `/admin/`、API、探针和宿主应用外 404 不纳入 SPA 路由数，仍按部署边界另验。

**14:17 已完成的隔离 Chromium 复验：338 PASS、0 FAIL、0 SKIP、0 flaky。** `/tmp/aq-s09-final-front-recheck.q96sG8/` 的 `browser.exit=0`、`browser.json` 和冻结输入、依赖复核均通过。基底 `a57c9a3b3445bb64b00343baa6b1c1c96e4bbca8` 加当时冻结工作树；`input.sha256` 摘要 `94da262846b08b1865ab33a95df05851cf1209304c2b016800a7c58537fe9a68`，浏览器 JSON 摘要 `8e6beb6c82797ba2c9184154cd42abdf06df1c354ec640f6785f261cad0bdd63`。类型、全量 lint、96 单测和 F/real 构建各退出 0；real 产物入口摘要 `ae9cd9b0cdfc1ce9e627bae8b70009cdabbb51df5469c4ebae07e4fd071ce246`。原 [337/338 与热图撤权失败](browser-faults.md#当前前端树全量回归回执)仍存；新回执中 `chart-remediation.spec.ts:107` 已在保留统计量、图表与撤权断言的情况下 PASS。此结果不是当前持久 Web 的构建证明，也不自动适用于快照之后的改动。

## 路由、功能及适用证据

脚本、spec 名称以下均相对前端仓根。箭头列出页面实际请求方向，模型和写权限按[后端验收](../04_BACKEND_ACCEPTANCE.md)及其 `operationId` 清单。一个模块可同时有实库 PASS 和未覆盖分支。

| 路由 / 页面内入口 | 功能 → 调用 | 已有证据与剩余范围 |
|---|---|---|
| **M01** `national` `/`、`/app` | 同时快照地图、城市榜单/列表、排序/筛选/游标、短记录、下钻与来源；逐时优良占比独立切换 → `overview/national/`、`overview/national/hourly/` | **实库 PASS**：[同窗 SQL、列表/地图/榜单及多窗](../03_DATA_VERIFICATION.md)，`verify-live-map.mjs`；[七档](../08_VISUAL_PERFORMANCE.md)及指针缩放、拖动、复位。**隔离 PASS**：`observation-real`、`national-publication`、`home-observatory` 的游标/陈旧/401/403/503、焦点和来源往返。最新实际发布产物上仍需一次同快照核和快速跨页请求计数；旧七档不是全站视觉签收。 |
| **M02** `city` `/app/cities/:city` | C 七项、T 24 槽、自积累 C 历史、S 站点目录及翻页、D 产品选择、条件弹窗、来源、收藏、下钻 → 定向 `catalog/objects/`、`cities/{city}/`、`trend/`、`stations/`、`observations/current/`、`me/favorites/` | **实库 PASS**：[C/T 多时次与日报](../05_FRONTEND_ACCEPTANCE.md)、[流程 A](../06_E2E_WORKFLOWS.md#096-a-观察历史与返回passcnemc)、A02/A06 与深圳独立 D、城收藏；双 D [七档及偏好](daily-accessibility.md)。站点目录 23/23 认证精确对账不等于页面逐页操作；最终实库从已锁定城市打开至少第二批及返回还焦。搜索/站点类型不把 F 演示能力冒充正式目录能力。 |
| **M03** `station` `/app/stations/:station` | 站址期、最近有效和各指标时间/质量、观察条件、历史图/表、证据及收藏 → 站点详情/站址目录、`observations`、`me/favorites/` | **实库 PASS**：A04 代表有效/全缺两站、A07 同站址多窗和 M06 下钻，`verify-live-station.mjs` / 流程 A；收藏回访站址期。**隔离 PASS**：`station.spec.ts` 的站址期切换、日历/小时、翻页、历史失败不清详情、窄屏和还焦。没有同期真实迁址材料，不造正式站址变更；有材料再作脱敏样本或隔离 F。 |
| **M04** `analysis` `/app/analysis?view=compare` | 目录、同城 S 或同数据集 H、兼容对象、公共样本及差值、图/表下钻 → `catalog/series/`、`catalog/objects/`、必要同城 `stations/`、`analysis/compare/`、`analysis/details/` | **实库 PASS（UCI H）**：[流程 B](../06_E2E_WORKFLOWS.md#096-b-研究方案下载和隔离passuci-h)双站 46 对及 SQL 独立核对。同城 CNEMC S 的页面路径**未确认**；已有 [SQL+浏览器核验器](../../../../scripts/s09_verify_station_comparison.py)，直接 API 兜底只证明 API，不可把目录 503 后的兜底记页面 PASS。 |
| **M05** 同一 `analysis` 的 `view=statistics`（默认）、`view=correlation` | 单对象时间序列、分布/热图、Pearson 及配对；草稿/应用条件、粒度、表格/大图/支撑数据、保存和导出预览 → `analysis/statistics/`、`analysis/details/`、`me/saved-queries/`、`me/exports/` | **实库 PASS（UCI H）**：趋势/分布、46 对 Pearson、回访；[SQL 等独立统计](../03_DATA_VERIFICATION.md)及[同一浏览器方案生命周期](live-study-lifecycle.json)。热图缺测/真零和撤权、季段/候选、未知分母、窄屏重排由隔离 `chart-remediation` / `analysis` 验。需按定稿版本核现有实库范围，不能把代表性的 H 两天外推到所有粒度。 |
| **M06** `query` `/app/query`，`mode=window/latest_valid/exact/research`；`history` `/app/query/history` | 目录与条件选择、多指标/窗口/最近/精确日、游标、证据抽屉；历史子页或 `mode=research`（同一父输入版本）→ `observations`、`analysis/details/`、本人 CSV 票据 | **实库 PASS**：流程 A 真实 S 历史到普通查询，流程 B 研究支撑/明细导出；三类 D 地方日及空日、署名、统计量和返回。**隔离 PASS**：`query`、`query-overlay`、`analysis-support-real`、`personal-real`、`export-failure-real` 的版本、分页、错权、过期、重申请及正文伪装。CSV 正文修复当期工程已验，最终挂载后仍需合法明细下载冒烟；普通查询签票和汇总文件不能用研究明细 59,797 字节代证。受限 D 不强行下载。 |
| **M07** `personal` `/app/me?tab=overview/favorites/saved-queries/exports`；共享账号抽屉 | 概览、列表、首选产品/站址选择、删除、方案改名/改条件/重跑、票据详情下载、工作区切换，账号资料/改密/退出 → `me/`、`me/capabilities/`、`me/favorites/`、`me/saved-queries/`、`me/exports/`、`auth/` | **实库 PASS**：[账号](live-profile.json)、[收藏](live-favorites.json)、[连续方案/票据和跨用户 404](live-study-lifecycle.json)。原专用记录已清理，不重发删除。分页、无总数、冲突及迟到清理由 `personal-real` / `personal` 验。最终构建可用现有账号只读冒烟；必须重验写分支时仅用独立专用账号与本轮新建资源。 |
| **M08** `collection` `/app/manage/collection`（`jobs/windows/runs/imports`）；`collection-window` `/windows/:windowId`、`collection-run` `/runs/:runId`（均在该前缀） | 计划模板/预览、创建草稿/激活/控制、执行确认与审计、Window/Run/Batch、历史导入抽屉、命令回执 → `admin/collection-*` 及获权链接 | **实库 PASS（限定）**：[流程 C](../06_E2E_WORKFLOWS.md)现行 Job 5 自然窗、Run/Window 深链、帐本至诊断；A02 激活、A06 手动及分段暂停/恢复另有回执。历史 H 库存 [CLI 暂存 + 正式 API](../03_DATA_VERIFICATION.md)不等于浏览器导入抽屉。`collection-real` / `collection` / `collection-invalid-deeplink` 验 UI 导入、冲突、原信封、可重投和权限。最终只读复看原导入记录及具体深链；如需写分支，用独立回环实例模拟，不重复生产采集。 |
| **M09** `quality` `/app/manage/quality`、`quality-issue` `/app/manage/quality/issues/:eventId` | 队列筛选/分页，桌面分栏和窄屏详情，修订/批次/署名，确认与原命令回执，跨 M08/M10 → `admin/quality-*` 及获权链接 | **实库 PASS（具名认领）**：事件 1163 连续走完；452 分段续接。原认领均不可重发。非认领的处置/版本竞争、错权、未决响应使用 `quality-real` / `quality-revision-fields` / `quality`，不能推断都在真实研究库存执行。最终复验优先只读打开原事件，在 390/320 测真正深链、返回、焦点。 |
| **M10** `operations` `/app/manage/operations` | 五组件健康、诊断筛选及运行证据、趋势/覆盖/写入日选项、表/图及跳转 → `admin/operations/health/`、趋势端点和工作窗口账本 | **实库 PASS**：[A01/A04/A07 的独立桶](../04_BACKEND_ACCEPTANCE.md)、流程 C 最终诊断；隔离 `operations-real` 核管理权限拆分、按需证据、在途队列及旧服务降级，`operations` 核窄屏/桌面图表。规模收据独立，不能替当前最终 Web 浏览器热读或未覆盖的多异常窗。 |
| **PUB** `about` `/app/about`、`sources` `/app/sources` | 匿名说明、来源归属、分组、锚点/目录、返回获权上下文；不由页面直连源站 | **隔离 PASS**：`public-auth`、`source-directory-navigation`、`system-real`；覆盖 320px、移动目录 Esc、七个产品链接和来源边界。最终部署匿名加载、公共页深链、锚点及真实 M01/M07/治理往返需小规模浏览器通过；不要把静态源条款当上游许可。 |
| **AUTH/NAV** `login`、`register`，App 工作区检查、账号设置、桌面栏/移动抽屉 | 认证、合法 `next`、会话激活重新核身份、工作区能力切换、移动菜单、共享资料及错误恢复 → `auth/`、`me/`、`me/capabilities/` | **实库 PASS**：[浏览器注册登录/Session/CSRF](../01_RUNTIME_ENVIRONMENT.md)、[本人资料及会话](live-profile.json)、治理工作区切换。匿名回跳、安全 `next`、同权限换账号、迟到响应与移动导航由 `identity-feedback-real`、`workspace-lifecycle-real`、`public-auth` 补充。最终 real 以普通/具名两类会话各走一次工作区允许或拒绝，复验移动导航。 |
| **SYS** `forbidden` `/app/forbidden`、`not-found` `/app/:pathMatch(.*)*`；APP 能力失败态无独立路由 | SPA 403/404、合法恢复/公开来源，工作区能力失败重试；对象 404 留在对象原页；三条旧路径及宿主分界 | **隔离 PASS**：338 项中 `system-real:196` 产生 4 张桌面/移动状态截图，`system` / `system-real` 验短横屏、放大、减少透明度、按权限拒绝和恢复。最终同源验证普通账号直达管理深链为 SPA 403、未知 `/app` 为 SPA 404、不吞 API 404；这些不要误当 Django 响应状态码。 |

## 设计与资源释放

| 项目 | 可复用证据 | 未覆盖或不等同 |
|---|---|---|
| 七档、键盘与截图 | 持久 M01 七档；持久双 D M02/M06 的 7+3 分支、Tab/Enter/Esc、抽屉内滚动、还焦；隔离 `analysis`、`public-layer-layout`、`operations`、`collection-refinement`、`quality`、`table-material-refinement`、`system` 有各自窄屏、缩放、触摸模拟、断点或焦点用例 | 不是最终发布产物的全站七档矩阵。首要补 M03/M04–05/M07/M08–10 及公共/系统页的差异断点；页面先绑定具体数据、角色、构建，再核浮层和截图。已有同态前后图可复用；新增实际差异才进入设计审查，不为补截图先改 CSS。 |
| 材质与动效 | [固定 designmd 门禁](../08_VISUAL_PERFORMANCE.md)已过；`sky-appearance`、`functional-glass`、`route-motion`、`control-motion` 和 `system` 复验显式实体/强制色/减少动态、部分 Chromium 减少透明度及受控禁滤镜；A06 实库量计算样式 | 当前 S09 未见 Firefox/WebKit 对此次差异的运行回执。前端旧 4.5 回执可用于选例，不算本期。`PLAYWRIGHT_OVERLAY_ENGINES=1` 可选 `--project=firefox`、`--project=webkit`，先跑 `daily-reports-real`、`overlay-layers`、`sky-appearance`、`system` 和一个治理详情。明确仅 CDP 的偏好、真实 Safari、读屏、真机和像素对比度各自边界。 |
| 页面请求并发、迟到与取消 | `workspace-lifecycle-real:183` 实际断言旧观测请求中止、产品 7→8 各一次、旧结果不覆盖和撤权；`route-motion-real` 核确定请求数量；`operations-real` 核获权读取队列与过期响应。实库有 M01→管理、研究目录和诊断请求排序的确凿修复回执 | 注入中止不能证明数据库在途工作也立即终止；管理 GET 的部分在途请求有意等事务完成、然后丢弃。先在最终树量每个页面周期的请求数、已发送/取消/失效结果及 HTTP 时间，区分设计上的串行与泄漏。 |
| 图表实例、观察器、监听器、计时器 | 代码可见 `ChartView.vue` 卸载断开 `ResizeObserver` 并 `dispose()`；`OperationsTrendPlot.vue` 清输入任务、断开 observer、取消 `hideTip`；`PublicationMap.vue` 结束拖动；`CityStations.vue` 清计时器；`useObservationQuery.ts` / `useAnalysis.ts` / `useStationDetail.ts` 取消读请求。短程动画、下钻及切换回归有浏览器证据 | **资源回收的运行计量未确认。** `e2e/home-observatory` 的 `probe.dispose()` 是测试探针回收，不是产品图表实例数；独立回环进程结束、服务器容器回收、无页面错误也不能证明无泄漏。未找到本期多轮 `init/dispose`、活动 observer/handler/timer、heap 或长期滞留趋势。 |
| 渲染与长时间性能 | 实库 338 城点位、表/页及热读有代表样本；隔离后端百万行 P95 和 M10 查询规模回执。338 项核可操作、焦点和部分时序 | 这些没有覆盖首屏 JS 成本、图表初渲染及更新、地图拖动帧间隔、长表滚动与内存趋势。图表分包 >500 kB 是构建提示，不是已证实的体验故障；先测再决定是否拆包或改渲染。 |

## 可执行的补验顺序

1. **先锁定发布树并补真实只读链。** 核当前公开入口指纹与最终 real 产物，再用普通/具名两会话复用 `verify-live-observation.mjs`、`verify-live-daily-accessibility.mjs`、`verify-live-governance.mjs --claimed-event <原事件>`。加公共/匿名/实际 403/404 小串及真实城市站点第二页。对 A07 同城 S 用现有 SQL+浏览器脚本，只有从工作台实际提交且同窗对账成功才签页面；若正式目录 503，保存失败路径、响应与 PG 证据，直接 API 对账另列。任何原认领或采集命令不得重发。
2. **补最终截图和适用引擎。** 以同态截图和当前 338 项逐截图/逐断点复用，优先把缺的实际作用域补足，不做所有页面 × 所有偏好的无差别矩阵。复用当前 Firefox/WebKit 项目配置执行定向公共、日报、分析及治理弹层，不能启用的引擎/偏好记 NOT RUN。
3. **增加独立回环的资源与耗时回归。** 固定有图、有足够表格页及可控慢请求的 F/real 注入场景，按 M01→M02→M04/M05→M06→M10→离开重复 20 个导航周期。记录卸载后的 ECharts 实例、残留图表节点、ResizeObserver/订阅和 timer、实际中止/重复 GET；Chromium 冷/热采 Performance/CDP 指标及堆样本，连同地图拖动、图表渲染、翻页和后台受控等待的计数。先断言卸载恢复到可解释基线，再判断长期趋势；只有观察到持续增长、重复请求或时间超预算才针对路径修代码。持续测试不使用业务写入。

本轮只核文档链接、路由/实现与已有本地回执；未运行新的浏览器套件、源请求、应用写入或 Git 操作。
