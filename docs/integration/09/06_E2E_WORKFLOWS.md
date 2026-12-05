# 09.6 完整浏览器流程

**20:00 隔离补验：从草案到本批实际认领通过，整轮 FAIL。** 一次性 PG/Redis/Worker/唯一 Beat、真实浏览器和回环受控来源（不是 CNEMC 实库）；`s06-b426a7332ee4/V01/governance-browser.json`。一个会话在 M08 预览/激活新草案后收到该自然窗，依次读 Run、Window 1、Batch 1、M09 的缺测证据和认领结果。到 M10 时没有诊断按钮，止于 `window_diagnostics_ui`，未发诊断 GET。夹具账号未获必要的 `accounts.diagnose_operations`，与 `QualityPage.vue` 的能力门控一致；不改变正式授权。只在一次性夹具修正权限，补验 M09→本窗 M10 和下次合法自然窗的一会话整链。原生产数据和原认领均未改，未用早先 M10 结果拼成此次 PASS。

**12 月 5 日 18:58–19:02，同一最终产品选择器构建。** Web `43d86a7f…`、SPA `bbc62908…`（前端 `e4a7c6e…`）。私有目录 `~/.local/state/air-quality-s09/evidence/three-workflows.4SCLBh/`：
- **A PASS**：18:00 的自然 L Batch 62（原计划超时、同窗原生重试成功）；北京 C 七项、T 24 槽 15 个实值，A07 Batch 63 七项/六项浓度。历史 119 项、17 时次、两页；M06 三页、刷新三页均按 SQL 对齐，返回和 17:00 旧全国快照复读通过。收据 `A.json` SHA-256 `faa6185a8ff0e0d9c46009028cb9eb7f81b07b281f6272cb1db585d436f711af`。
- **B PASS**：三种研究、各七档共 21 图，实际形成且仅清理本轮一份方案和一张票；双用户与下载通过，未替换响应。`B.json` SHA-256 `d6f27d4cb6fa41e70d042ecc17887ee8cf8806ec4be4dbeff1c460820a875ac0`，详细私有收据 `e4b42da9…`。
- **C PASS（原认领的只读回访）**：Job 5 经三批账本到原 Window 13/Batch 15/事件 1163，原认领回执、来源/修订与五组件诊断符合预期。入口 2.435s，`commands=[]`，未重新认领。`C.json` SHA-256 `350aa3654e033a78097563839c0ecbaf200c1960d997a01ae126006d73c09670`。实际自然窗→首次认领仍以原连续链为准；本次不冒充重新启用/认领。

**17:40–17:47，实库重验，Web `f44a5d02…`、SPA `5ab2721d…`。**

- **A · PASS。** [观察收据 `post_gate_real`](evidence/live-observation-current.json)：北京 L Batch 56、C 七项、T 24 槽（15 有值）、A07 Batch 57 的最近浓度与 SQL 一致。M03 历史两页 105 条、15 个显示时次，其中 14 条是已过期 Run 中有提交回执的事实。M06 通过界面首次读完 `50+50+5`，刷新再读三批，每一行的时刻、值、单位和质量均正确；回至历史和站点成功，上一个 L 时次独立读回。请求共 58 次，未发现业务 HTTP 错误、页面异常或出域请求。仅验证带站址的深链，不代替默认目录。
- **B · PASS。** 同一构建的两名普通账号跑完三种研究、支撑、方案、下载、隔离及本人清理。私有 `evidence/live-study-visual-1ijDGM/receipt.json` SHA-256 `0c3fcf7df9a6e55bf34afed00f8be8c10f853f6d53fce19d19c5bfd2f2b09ace`。三种方法各 7 档、共 21 张图，调整视口不额外发分析 POST；仅删除当次成功新建的 1 方案 / 1 票据。无重用先前资源。
- **C · 原事件只读回访 PASS，不是再认领。** 首次在登录后 5 秒未见全国图点，未进入管理工作区，不能认作通过。下一次保留原 5 秒断言，图点 2,467ms 可见；[原事件只读回执](evidence/live-governance-readback-1163.json)：从地图切管理，Job 5 预览经同 Job 两页账本到原 Run，再核 Window 13、Batch 15、事件 1163 的原修订/回执、五组件诊断。前后独立 SQL 完全相同，管理写入为零。原连续自然窗及真实认领见下文；未再次提交动作。

**治理续接，`PASS`（只读后半程）**：前端根 `node scripts/verify-live-governance.mjs --claimed-event 452 < "$HOME/.local/state/air-quality-s09/governance-reviewer.json"`。r5 从登录、Job 5 计划预览，沿原 Run → Window 10 → Batch 12 → 事件 452 → 修订 12535 → M10 同窗口诊断，五组件字段齐全。脚本禁止任何管理写请求。原裁决回执、处理人、状态和版本前后不变，`commands=[]`。此结果和 r4 的真实认领构成可追溯的恢复记录，不等同于单会话从认领到诊断的成功；连续流程 C 仍未签收。

## 09.6-C 治理（连续自然窗、认领、回执至诊断 PASS）

**北京时间 12 月 5 日 04:45–04:53，`site-governance-r5`。** 同一 Chromium 正式登录 → 我的空间切换管理工作区 → Job 5 计划及周期预览 → 保持原激活计划，等待 **04:49 自然调度** → Run `86bd3afa-3f21-4af5-b936-17a7c41557b7` → Window 13 → Batch 15 → Run 证据 → M09 事件 1163 → 修订及批次证据 → 一次认领与原回执 → M10 同窗口五组件。事件 `missing_slash`，修订 23778、原数据回执 35632，操作回执 `private-resource-98255767`；独立 SQL 确认为 `claim/applied`、`open` v1 → `in_review` v2、值仍 NULL、修订仍当前。脚本 `--observe-next-and-claim` 只放行本窗这一个裁决 POST，`commands=[]` 仅表示未更改 Job 控制，不表示未认领。[浏览器收据](evidence/live-governance-window13.json)。不要再次认领 1163 或 452。

本次验证了已激活计划的连续真实治理链。初始草稿、激活、暂停、恢复和异常重投的覆盖在下文分列；未在同一个会话新建并激活另一个真实采集计划。04:42 先从全国地图首点立即切到管理页，ledger 503，尚未提交任何命令；PG 记录了产品 1（全国 L）行锁超时。该跨页问题单列，不用从其他入口跑通掩盖。

Job 5 原草稿 `private-resource-3f151b85`，实际激活回执 `private-resource-185c66f3`（0 → 1）。本轮使用只具所需五项操作权限的独立非 staff 用户，经 `site-governance-r4` 表单登录、切换工作区、打开 Job 5 并读回每小时计划。03:28:33 先后完成暂停 `private-resource-c6443162`（1 → 2）与恢复 `private-resource-d5b62b71`（2 → 3），PG 的 `enabled=true`，到期仍为 03:49。没有为取证重建或替换计划。不要重发这些命令。

隔离 F 的 `.venv/bin/python -B scripts/r0810_schedule_check.py` 真实 HTTP + PG/Redis/Worker/Beat，实例 `s07-b-5ff42e3fb78c`，初始建草稿及丢弃、后继激活、原信封重放、回执归属与 CSRF 分支通过，唯一自然窗有 1 条 F 观测。`tmp/s07-evidence/s07-b-5ff42e3fb78c/V01/result.json`，清理通过，剩余进程/资源均为零。这不是在持久库重复激活 Job 5，也不是浏览器异常分支证据。

**真实命令成功，整次初跑 FAIL**：原 Chromium 会话等待上述恢复后的自然 Run，沿 Job → Run → Window 10 → Batch 12 → Run 证据 → M09 事件 452；核键修订 12535、数据回执 22017、批次署名与采集时刻。一次 `claim/claim_review` 获回执 `private-resource-e370f63a`。SQL 为 `applied`、事件 `open` 版本 1 → `in_review` 版本 2，原缺测值仍为空，修订、质量、是否当前和争议状态不变。**不可再认领该事件。** 点击「运行诊断」未完成：回执后的详情与权限 GET 各返回 503；PG 03:52:42 分别记录 `observations_source` 和 `auth_user` 行锁等待超时。r5 将相关管理读取和离开质量页的权限检查按同一会话顺序执行；32 项定向浏览器通过（含挂起详情、立即跳诊断、不重复提交）。同一事件的 `--claimed-event 452` 只读续接不等于原浏览器一遍成功。

## 09.6-B 研究、方案、下载和隔离：PASS（UCI H）

12 月 5 日 17:10 更新：M07 修复后的构建 `849d47cf…` 在实际站点连续完成此流程，包括第二账号和仅限新建资源的编辑、删除后 404。本次还核对三种研究结果的七档截图与几何，调整视口不额外发分析 POST。[实际版本、原始回执及首轮失败](evidence/live-study-visual.md)。

前提：本地 real 构建、已登记的 UCI 501 H 实际库存（Product 4、Batch 2）和两个无管理权限的普通用户。测试没有拦截或替换 API 响应。页面脚本位于前端 `scripts/verify-live-research.mjs`；脚本通过表单登录、日期和产品控件操作，不向页面注入业务数据。

1. 在分析工作台三种模式分别用日历选择 `[2017-02-27, 2017-03-01)`，选站点、UCI 产品、数据对象和指标，实际运行。Aotizhongxin 的 PM₂.₅ 趋势、浓度分布与日表可读；与 Changping 比较有 46 个共同有效小时；Aotizhongxin 的 PM₂.₅/PM₁₀ 相关分析同样有 46 对（它与双站比较不是同一种配对）。三个 `input_version` 分别为 `33bc2fd7b51a3d4527308a4a955dd9f34c389257e6c4807a839c66aa77abfe22`、`5deebe9de3aaaeed5366a0eae614c1a6f6f4cb26d931c610d2930cc6360a2e0b`、`56bf3f50b4683be888f1bd7d9d20d7833b80deea143156b1f61c0a066855c35e`。
2. 进入配对支撑明细和分页控件，返回工作台，保存方案 `private-resource-163abd94`；从「我的空间」刷新后重跑，重跑的 `input_version` 与原分析相同。
3. 经导出弹窗申请票据 `private-resource-7d196a97`，浏览器下载 `air-quality.csv` 并查看个人导出记录。实得 UTF-8/CRLF、24 列、96 条、59,797 字节，SHA-256 `cb5604a344b2c5cb62cc306ce40c8e23d9e6e71de24a6decf74d06f507c0cd29`，与 PG 票据记录完全相符。两项指标各 46 条有效和 2 条缺测，明细不是仅保留 46 对完整样本。逐行联原始 UCI 与当前修订，比对 `key/revision/entity/observed_at/indicator/unit/value/quality`，所有行标明 `formal/uci.501`、CC BY 4.0 及对应研究版本。原 CSV 独立复算 Pearson 为 0.9418598746586424，认证 API 为 0.9418598746586423。
4. 独立 Chromium context 用另一个普通账号登录；其方案列表未出现该方案，直接读方案、票据及附件均为 404。未删除或改写其他用户资源。

**发现并修复：** 正式库同时具有全国 L 和其他产品后，前端并行取全站对象和研究系列导致同页两请求竞争产品锁，`catalog/series/` 可重复返回 503；PG 明确记录 `SELECT ... FOR UPDATE OF observations_product` 的 1 秒锁超时。改为先读适用系列，再仅为相应产品读名称，保留会话版本、取消、鉴权与锁边界。复验：上述真实流程、21 项定向浏览器回归、前端类型、lint 及 real 构建通过。锁等待语义没有放宽。

复验：从前端根目录用 `jq -s . <本人私有凭据文件> <第二用户私有凭据文件> | node scripts/verify-live-research.mjs`。每次会新建本人的验证方案/导出票据；已下载的本地 CSV 位于仓外私有 `~/.local/state/air-quality-s09/evidence/`。前期调试创建的私人方案/票据不冒充本次签收对象。

H 的独立历史资料不证明 CNEMC C/S 或长周期在线连续性。

## 09.6-A 观察、历史与返回：PASS（CNEMC）

前端脚本 `scripts/verify-live-observation.mjs`，仓外普通账户从 stdin 提供；不拦截业务响应，不额外采集。`site-query-r1` 及 Web `35dd8a9f…`。北京时间 12 月 5 日 02:00 的自然窗口：同一浏览器在 M01 实际按键选北京地图点，核 L Batch 8 的 AQI 与 SQL；经表中该城市详情链接进入 M02，C Product 2 七项、T Product 6 独立 24 槽的可见修订均匹配数据库。经返回的 A07 Product 3 目录进 station 3/epoch 3，选取有效浓度历史，核 M03 与历史页、M06 表格对应的同一修订；刷新后复核 SQL，再按页面链接返回历史和站点详情。上一时次 01:00 的北京 L 由同一会话经精确 API 核对；24 槽页面的三时次对账另见 [09.3-L-03](03_DATA_VERIFICATION.md)，不把 API 调用写成旧地图画面。

修复：M06 带产品和对象的深链先在所属产品分页验证，找到所有适用对象后立即查询；只有用户展开产品或对象选择器才补全目录。此前 15 秒内一直在无关目录中翻页。此次同源 Chromium 的刷新和返回均成功，无未捕获异常或非成功业务响应。前端 M01–03/M06 定向浏览器 27 PASS；深圳 D 逐日往返在同一构建复验 PASS。治理流程 C 仍待。
