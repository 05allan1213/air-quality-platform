# 09.7-BROWSER-01：隔离浏览器故障回归

2026-12-05（北京时间）；按[阶段目标 §十](../OBJECTIVE.md#十097异常处理与恢复验收)核浏览器表现。此记录不是 09.7 整体验收或独立终审。F 是合成演示；real 是正式客户端模式，同源 API 由现有 Playwright 用例注入，不是实际 Django、业务 PG 或 CNEMC。

## 运行回执

- 前端基底 `adeb453c44e1cd08335557f60aef3def55cfb465` **加当次工作树**；不把基底提交当成实际测试树。冻结源、配置、锁文件、用例及本地依赖到 `/tmp/aq-s09-browser-faults.QJ1Bx6/snapshot`。`input.sha256` 清单的 SHA-256 为 `5a97dbc3f3e5c33b8be9bc17c6c0bd55443d7028999a19542689011423d4be4a`；测试后 `sha256sum --quiet -c` 退出 0。F 构建 **PASS**，`dist/index.html` SHA-256 为 `3841b7033a5a4825d66e6476bcfc5a97613270b415431ff6d04d7209c7bb1d8a`。
- 使用仓内 `playwright.config.ts`：`127.0.0.1:4397` 为 F 构建预览，`127.0.0.1:4398` 为 real Vite 开发服务；独立构建、缓存及浏览器产物。Playwright 1.65.1、Chrome 158.0.8127.36、Node 24.19.0。未触碰持久实例或采集源，未运行日报用例，包括 `daily-reports-real.spec.ts` 和 `city-history-real.spec.ts:109`。结束后二端口均无监听。
- 13:21:44 首轮：21 文件、61 用例，2 workers、0 retries，**60 PASS / 1 FAIL / 0 SKIP**，74.63 秒、退出 1。13:23:12 原快照单项复跑：**1 PASS / 0 FAIL / 0 SKIP**，2.23 秒、退出 0。61 个选中用例均取得过 PASS；首轮失败未从记录抹去，不等同于单轮全绿。
- 原始回执目录 `/tmp/aq-s09-browser-faults.QJ1Bx6`：`selection.txt`（可复制的 `file:line` 参数）、`list.log`（展开标题）、`build-f.log`、`build-f.sha256`、`browser.log`、`result.json`、`exit.code`、`browser-results/`、`rerun-browser.log`、`rerun-result.json`、`rerun-exit.code`。首轮和复跑 JSON 的 SHA-256 分别为 `80eaff67c435cfe798bc8fc2d5a6c93596e9db44d0deab83c48145c71511fd82`、`c523a083cc42a68ed515b42135b21acea1f53fe9f12655a2e8d847550c65d6a7`。

在对应冻结快照内重跑（`run` 指上述本机回执目录）：

```sh
VITE_API_MODE=mock npm run build
PLAYWRIGHT_MOCK_PORT=4397 PLAYWRIGHT_REAL_PORT=4398 \
  PLAYWRIGHT_CHROMIUM_EXECUTABLE=/usr/bin/google-chrome \
  PLAYWRIGHT_JSON_OUTPUT_FILE="$run/recheck.json" \
  xargs -a "$run/selection.txt" npm run test:browser -- --reporter=list,json --output="$run/recheck-results"
```

## 分支与实际断言

下表文件以该前端快照为准；同一测试可覆盖多个目标分支。

| §十分支 | 状态 | 用例及断言 |
|---|---|---|
| M01 服务不可用、陈旧时间、刷新恢复 | **PASS · real 注入** | `e2e/observation-real.spec.ts:11`：先读成功，同条件刷新遇 503 后保留原城市和 `<time datetime>`，明确「当前保留的是」且不是新结果；同一故障下不伪造下钻权；恢复后撤掉提示，403 则撤下旧投影。此用例注入的是页面 API 503，不是源站失败。 |
| M02 近期 T 不可用、已存 C 局部可用并恢复 | **PASS · real 注入** | `e2e/city-history-real.spec.ts:5`：T 403 和只有缺测值时回退到同城同口径已存 C，核 24 槽、真零、缺测；T 恢复后仅显示 T 的 80，不混入 C 的 35；拒错误标准、城市、窗口或缺链接。 |
| M03 陈旧观测；治理页来源失败提示 | **PASS · F** | `e2e/station.spec.ts:6`：陈旧 NO₂ 仍标原观测 13:47、年龄 780 秒；同屏当期 PM₁₀ 不带陈旧标记。`e2e/collection.spec.ts:379`：Run 原详情同时呈现失败和 `source_unavailable`。两者各自覆盖表现，未将真实源故障与页面刷新串成一条证据。 |
| 初读、空、部分数据、独立模块失败 | **PASS · F / real 注入，F 有单项复跑** | `e2e/workspace-lifecycle-real.spec.ts:33`（`/`、`/app`）先等能力核验再发正式首读；`e2e/observation-real.spec.ts:59,298` 仅披露获权汇总且区分零和未知应报数；`e2e/national-publication.spec.ts:122` 底图 503/未知标准时城市列表可用。`e2e/scenarios.spec.ts:10,26` 验 O₃ 缺测保留其余值、初读 empty/denied/error 不沿用旧数；`e2e/city.spec.ts:32,407` 验 C 缺测/删失/真零、T 断槽、六个模块空态或错误互不牵连；`e2e/station.spec.ts:238` 验历史失败不清掉详情；`e2e/analysis.spec.ts:138,236` 验样本不足、未知分母、部分授权；`e2e/query.spec.ts:165` 验 M06 空窗、加载、无覆盖、拒绝及错误。 |
| M07/M08/M10 局部失败、恢复 | **PASS · F / real 注入** | `e2e/personal.spec.ts:240` 私人资源某项失败不阻塞其他项；`e2e/collection-real.spec.ts:120` 加载、空、503 分态，显式重读恢复记录；`e2e/operations-real.spec.ts:95,161` 无可见业务窗仍可独立读写入日；`e2e/operations.spec.ts:199` 未知、已处置、部分证据分态，趋势失败仍读健康状态。 |
| 会话失效、对象权限、HTTP 分流 | **PASS · F / real 注入** | `e2e/system-real.spec.ts:59,104,126,183` 区分工作区 403、对象 404、仅 `not_authenticated` 清理并送回登录、能力 503 可重试；`e2e/collection-invalid-deeplink.spec.ts:43` 区分非法 ID、对象 403/404、详情 503，缺能力时不发管理 GET；`e2e/collection-real.spec.ts:146` 清管理详情，`e2e/personal-real.spec.ts:118` 清私人投影，`e2e/workspace-lifecycle-real.spec.ts:151` 同能力不同账号也清旧投影；`e2e/account-session-recheck.spec.ts:69,111` 复查 503 隔离并恢复、结束会话丢弃迟到资料；`e2e/city.spec.ts:416` F 延迟失效清并发结果。 |
| 限流、重复提交、版本冲突 | **PASS · real 注入** | `e2e/identity-feedback-real.spec.ts:5,48` 验 429 `Retry-After`、会话检查重试单独于登录、结果不明不重复注册；`e2e/collection-real.spec.ts:69,158` 验 409 后重读、原请求不重放，导入超时只用原命令查回执；`e2e/quality-real.spec.ts:222` 验 409、CSRF 拒绝及第一次响应丢失后核对原信封。 |
| 游标失效 | **PASS · F / real 注入** | `e2e/observation-real.spec.ts:11,94` 验 409 不接旧页、重读首批；`e2e/query.spec.ts:266` 分别注入 409 `page_changed` 和 400 `invalid_cursor`，同条件无旧游标重读后继续翻页；`e2e/analysis-support-real.spec.ts:56` 失效清表、重试首批，兼验删失/缺测/真零；`e2e/city.spec.ts:389` F 站点目录失效回首批且保留 C/T，`e2e/query.spec.ts:34` 恢复证据焦点。 |
| 取消、快速切换、迟到响应 | **PASS · F / real 注入** | `e2e/city.spec.ts:441`、`e2e/analysis.spec.ts:222` 不让旧城市/旧分析覆盖当前；`e2e/workspace-lifecycle-real.spec.ts:183` 正式深链快切产品丢弃旧结果；`e2e/national-publication.spec.ts:183,218` 隔离旧 AQI 系列，管理路由不等逐时响应，账本 GET 等原逐时读结束才发；`e2e/operations-real.spec.ts:95,193` 隔离旧诊断并等待同页账本读。这证明客户端行为，不证明真实 PG 已释放行锁，也不证明多标签并发。 |
| 票据过期、下载失败与签发不明 | **PASS · F / real 注入；补测见下** | `e2e/personal-real.spec.ts:32` 对实际下载请求注入 410，区分过期并回到导出列表；`e2e/analysis.spec.ts:236` F 过期提示重申请，`e2e/personal.spec.ts:192` F 过期可回原查询/分析入口且有效 CSV 正常下载。`e2e/personal-real.spec.ts:195` 挂起时清预览、保留「申请结果未确认」和核对入口，只提交一次。非过期、正文异常与旧票兼容用 `e2e/export-failure-real.spec.ts` 另验。 |

## 一次失败及后续缺口

- 首轮 `e2e/city.spec.ts:407` 的 `trend-empty` 失败于 `e2e/fixtures.ts:25` 资源/控制台守卫：本地 `/assets/index-yQxl8sH7.css` 报 `net::ERR_NETWORK_CHANGED`。`browser-results/city-独立模块状态-trend-empty/error-context.md` 已有趋势空态和当前 AQI 68；失败不是空态业务断言。未确定哪个环境事件触发网络错误。同快照、同端口、同断言单项复跑退出 0，未屏蔽守卫或改断言。
- **NOT RUN**：真实运行中由源端连接失败、429/5xx 或发布延迟触发，浏览器继续展示实际最后观测时刻和陈旧状态，再随新入库恢复；本轮只有独立的 API 503、T 回退、F 陈旧标记和 F 来源失败页面。隔离源/组件/事务和库存的既有证据另见[系统与采集故障专项](../07_EXCEPTION_RECOVERY.md)，不能代替上述全链。
- **NOT RUN**：真实票据受控过期、下载长时间超时与截断传输。日报、跨浏览器及最终构建全量重跑不在本记录范围内。

## 09.7-BROWSER-02：非过期 CSV 下载故障补测

2026-12-05 13:40:49（北京时间），在独立回环 F 预览 `4399` 和 real Vite `4400` 上重跑 `e2e/export-failure-real.spec.ts`、`e2e/personal-real.spec.ts:32` 与 `:195`。本次验证走 M07 真实客户端的票据详情 GET、下载 GET、Blob 与浏览器保存流程；API 响应仍为同源注入。四种故障分别为下载请求断连（`internetdisconnected`）、503、HTTP 200 HTML 带正确附件头、HTTP 200 `text/csv` 缺附件头。每项均验：没有下载事件；不误标票据无效或提示重签；用户重试时按序再次读取同一 UUID 的元数据和附件；未发签发 POST；恢复后只下载一次，文件名及含中文的 UTF-8/CRLF 正文逐字节一致。

- **PASS**：`6 PASS / 0 FAIL / 0 SKIP`，6.71 秒、退出 0；包含四个新故障用例及 410、签发不明的原回归。`npm run typecheck` 与新 spec 的 `eslint` 均退出 0。首轮新 fixture 缺少两个正常的预加载列表 GET，`4 FAIL / 2 PASS`；补齐精确路径后通过，未放宽业务断言或允许异常写请求。
- 回执 `/tmp/aq-s09-export-faults-final.7iYwwp`（`browser.log`、`result.json`、`input.sha256`、`build-f.log` 在首轮目录 `/tmp/aq-s09-export-faults.taekKT`）。前端基底同上，并冻结当次工作树和最终 spec；输入清单摘要 `0367e63000aca3d0f71a0f6d75185d66de35ab230001ae626587a70f7dc7bd1c`，JSON 摘要 `088b049e34552ed7baa4af19998a6d95af05562d1a7528dda4dfd571b52a1a16`。结束后二端口均无监听，未访问业务实例。
- **修复前的缺口（隔离复现，已修复见 09.7-BROWSER-03）**：在 `/tmp/aq-s09-export-spoof-probe.p2BnUg` 注入 HTTP 200、正确 `text/csv; charset=utf-8` 和正确附件名，但正文为 HTML。实际下载文件与 HTML 正文逐字节相同；探针退出 0 表示复现成立，不能算「拒绝伪 CSV」通过。正常 Django 下载在 `backend/accounts/research_exports.py:450` 校验投影签名、行数、字节数、SHA-256；本探针不表明 Django 会生成该响应。

## 09.7-BROWSER-03：CSV 正文校验及兼容回归

`src/api/analysis.ts` 在原状态码、媒体类型、附件名和 4 MiB 校验后，只检查 Blob 前 1,024 字节：`s05.csv.v2` 与票据类型对应的必备列顺序、合法形式的尾部附加列及首条记录前缀。Django 的 `research_exports.py` 和 F 的 `mocks/analysis.ts` 均按相同顺序生成明细 24 列及汇总 25 列，且零数据不签票；修复后的下载仍保存原 Blob。此检查不解析数据行，不替代 Django 的完整字节及 SHA-256 校验，也不宣称识别合法前缀之后的任意篡改。历史 `d3248bc` 后端 v2 表头与当前相同；现行后端拒绝 v1 和旧签名 v2 的下载，按票据状态返回 `409/method_changed` 或 `410/expired`，浏览器继续走原回执分支，不将退休票当作 200 附件。

- **修复前 FAIL（对照）**：`/tmp/aq-s09-csv-fix-red.q304Cp`，正确响应头但正文为 HTML、JSON、空、只有表头、票据类型与表头不符共 5 项均未出现拒绝反馈；同次退役票 409/410 2 项 PASS。
- **修复后 PASS**：2026-12-05 13:47:57（北京时间），`/tmp/aq-s09-csv-fix-green.KcZXLf`，独立 F 预览 `4403`、real 注入 `4404`，**19 PASS / 0 FAIL / 0 SKIP**，19.00 秒、退出 0。`e2e/export-failure-real.spec.ts:71` 验旧四故障和五个新增拒绝场景；失败后同 UUID 重试不重签，分别比对合法单行汇总、带 `report_kind` 可选列的单行明细原字节，含中文、CRLF、引号内逗号及换行。`:98` 验退役票 409/410 后无文件并提供重申请入口。实际 F 生成的两种 CSV 由 `e2e/analysis.spec.ts:105,129` 复验；另重跑原票据过期、签发不明及 M06/M07 入口。
- F/real 构建、`npm run typecheck`、改动源码和 spec 的 ESLint 均 **PASS**。修复后快照清单摘要 `4ac43c8f5edcdf09511b8ea88c1ef072b80f63e4a35340e4dce67f4c6c038551`，JSON 摘要 `c5dcfab7f285d549aabbea8591f306e06e888044a834e4af5bbfcfd99026a1bf`。四个回环端口均已关闭。未访问业务、未改 API 契约或后端代码。

## 当前前端树全量回归回执

2026-12-05 13:52:39（北京时间），`/tmp/aq-s09-final-front.GAeP8m`。基底仍为 `adeb453c44e1cd08335557f60aef3def55cfb465` 加冻结工作树，包含 A06 和最终 CSV 校验。源码/配置清单 `input.sha256` 摘要 `5f2b90baf281b7eed0dbcf60f7ff07ea013820e9e4e943e8db029492674893a1`，已安装依赖清单 `deps.sha256` 摘要 `30732e94fa2879f18f7960097b36df88dbd8a6c2f35c055d6ed45217abc9e99f`。冻结输入及依赖复核通过，结束时工作区对应输入与快照字节一致。`run.sh` 在仅 `lo`、无出站路由的独立 Linux 网络命名空间内执行，F 预览 `4405`、real Vite 响应注入 `4406`，无真实 API 或数据库连接，结束后无监听残留。

- **PASS**：`typecheck`、全量 `lint`、13 文件 96 单测、F 和 real 构建。各步 `.log` / `.exit`、`unit.json` 与两套 `index.html` 摘要 `build-digests.log` 均在回执目录。
- **FAIL（Chromium 全量）**：50 文件、338 用例，337 PASS / 1 FAIL / 0 SKIP，386.76 秒、退出 1。`browser.json` 摘要 `d4a847df4e9b47fc28e8600f187d7d35f80f6e98f33a86d189e7eaa3c05a32aa`。5 项日报、11 项 CSV 故障/旧票专用用例均 PASS；另保留 `system-screenshots/` 的 4 张系统状态图及 `browser-results/` 的日报截图。
- **同快照原样复跑仍 FAIL**：`e2e/chart-remediation.spec.ts:107` 在 `:164` 找不到「注入观测城市」选项，未到统计、图表与撤权断言。trace 中对 `.el-select__wrapper` 的点击先于系列与对象目录 GET，二者随后均返回 200；`src/analysis/AnalysisFilters.vue` 在目录就绪前禁用选择器，测试直接点包装元素，等待选项期间未重新打开菜单。建议等待可访问 combobox 启用再触发下拉，并保留原业务断言。本轮未改测试或 UI。详见 `rerun-browser.log`、`trace-browser.log` 及 `trace-browser-results/` 中的 `trace.zip`。此处不是全阶段终审，也不以 real 注入替代实际业务联调。

## 09.7-SRC-02：回环来源 503 → M03 读取库存 → 同窗恢复复读

2026-12-05 17:41（北京时间），`s06-41516f8626f6`。**PASS：采集故障、库存保留、页面来源状态和同窗恢复；FAIL（§十逐条陈旧标识）：普通读取未提供新鲜度判定。** 此处的 PASS 不包含陈旧标识。

```sh
.venv/bin/python -B scripts/s09_source_outage_browser.py \
  /tmp/aq-s09-final-front-confirm.JWH0Gn/dist-real
```

真实 Django Session/CSRF、PostgreSQL 16.16、独立 Redis/Celery Worker 和 Chrome 158.0.8127.36。只读挂载 real SPA，入口 SHA-256 `f5835f3fe5570f1cfdbac3eab2c6a42e6d79c41c72c939aa712ce11eb1de5af4`，构建树摘要 `e061ad2e2c5b0edf94974e42b86f9f70c547c985a1e33bf7fa609e47866d6861`，启动前后相同；后端冻结输入 `43759217331fd73a502ad230d5a7d45e671a6a07ec8b71e00da64bf23845dd7f`。为不修改 real 客户端的域隔离，在一次性库内用 F/I 自编来源材料和身份运行正式 S 投影分支；进程级测试入口仅将采集源改为同命名空间的回环服务，不替换观测 API。PG 容器无网络，仅专用 Unix socket；浏览器和 Worker 位于只有 `lo`、无外部路由和宿主运行时的命名空间。未使用 8099、业务 PG/账号或 CNEMC；清理后剩余子进程和 PG 容器均为 0。

| 步骤 | 实际采集与 PG | 同一认证浏览器的 M03 |
|---|---|---|
| 初次 HTTP 200 | 同窗 Run 完成，1 批/3 回执：AQI 有效、CO 真零有效、NO₂ 缺测 | 「已响应」，CO 0 mg/m³、有效及原观测时刻 |
| 来源 HTTP 503 | 同窗复查 Run `failed/upstream_transient`，`request_state=responded`；无新批、无新回执，3 个当前修订均保持 | GET 200，「上游不可用」；CO 仍为修订 2、北京时间 17:00（`09:00:00Z`），仍有效，保留原获取时刻和署名。DOM 标题披露评估时刻和观测年龄 2,470 秒；无「陈旧」徽标 |
| 来源恢复 HTTP 200 | 同窗主动复查完成；2 批/6 回执，原 3 修订不变，原获取时刻不冒充本次 | GET 200，「暂无新观测」；仍为同一观测，未显示为新发布 |

收据：后端本机 `tmp/s06-evidence/s06-41516f8626f6/V01/{source-outage.json,station-baseline.png,station-outage.png,station-recovered.png}`；JSON SHA-256 `17488027c2a3abedf3f92dc42628a37ea3acd0990207f4b458630f2447fe63d6`。前期验收脚本启动/目录前置及时间格式断言失败分别留在 `s06-473e4e1006b8`、`s06-ca4db198013b`、`s06-a557eba09a7c`；没有改业务源码来使断言通过。

`backend/observations/projection.py` 的普通公共行投影输出 `freshness=unknown`，采集证据只影响 `source_status` 等来源状态。M03 仅在逐条 `freshness=stale` 时显示「陈旧」；单独的 `FixtureStatus` 可注入 F 状态，不是正式规则。没有据此设定超时阈值，也没有把来源故障等同于观测不再有效。恢复由显式同窗复查触发，不代表自动重试或新时次自然窗；真实源故障仍 **NOT RUN**。

### 09.7-SRC-02 定向修复：区分留存与时效判定

2026-12-05 17:50（北京时间）。M03 只在逐条读数的**当前** `source_status=upstream_unavailable` 且本条有获权有效数值与观测时刻时，显示「保留上次有效观测」。它保留原始时刻（卡片在留存时显示完整日期和时分）、质量文字和数值单位；使用已有中性读数样式，不使用绿色新鲜值样式。`freshness=unknown` 补充「时效未知」；只有服务端 `freshness=stale` 才标「陈旧」，与「有效」质量并存。恢复、已结束的来源故障事件、缺测和 F 的既有演示语义不变。未改契约，不引入阈值。设计取舍参照 Apple 本地指南 `accessibility.md › Vision`（状态不用颜色单独表达）、`layout.md › Visual hierarchy`（相关信息同组）；Web 实作沿用既有 M03 材质和状态结构。

- **修前 FAIL → 修后 PASS（两条浏览器注入）**：`e2e/station-outage-real.spec.ts` 使用 real 客户端，响应注入不代表后端有正式陈旧判定。修前 `station-status-red` 两项失败（未知缺留存，已判陈旧缺独立质量文字）；修后 `/tmp/aq-s09-station-status-green-final` 定向 Chromium 8 PASS/0 FAIL，包含两条新用例和 6 条既有 F 站点回归。390px 截图 `unknown.png` 核时效未知、有效零、未受影响指标不误标；1440px `stale.png` 核「陈旧」与质量并列；两例均验最近表、恢复和历史状态不误标。类型、全量 lint、Vitest 99 PASS、F/real 构建及探针 Ruff 均通过。
- **已知来源失败、实际时效未知（真实隔离整链 PASS）**：以 `/tmp/aq-s09-station-retained-real-final` 重跑上述探针，`s06-0098ecbc725b` 退出 0。回环源仍为 200→503→200，API 三次 `freshness=unknown`。故障时 API 200、原修订 2、0 mg/m³ 和 17:00 报告时刻均不变；卡片和最近表明确显示「保留上次有效观测 · 时效未知」、无「陈旧」、无绿色新鲜样式，页面披露观测年龄 3,010 秒。恢复后来源「暂无新观测」且留存文案撤下，2 批/6 回执、仍为原 3 修订。后端冻结指纹 `d921a15b…`，前端入口 `d743d200…`，构建树 `c42ad5e0…`，清理通过，剩余进程与 PG 容器均为 0。收据 `tmp/s06-evidence/s06-0098ecbc725b/V01/{source-outage.json,station-outage.png}`，JSON SHA-256 `ae922c63b547f2f064d7563913c07fc285745e79e544237eae9a3718b0134bd0`。
- **未覆盖**：正式源何时认定陈旧、真实源站故障、自动重试恢复和恢复后的新发布时次；不能用注入的 `stale` 代替正式判定。原修前收据保留。
