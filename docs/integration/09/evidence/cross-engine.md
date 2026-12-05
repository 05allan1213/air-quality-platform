# 09.8 跨引擎定向回归

**19:35 对 16 个 `incomplete` 节点单独补核，固定状态 16/16 PASS。** 在 Firefox 1575、1024×540、默认玻璃、减少动效的同一 F 账号面板，比较实拍原图和只隐去文字的背景图。13 项在原滚动位置，3 项在同一面板滚回核对，没有把不可见或禁用当豁免。最接近阈值的是「玻璃」：整条字带最低 4.779∶1，含量化余量的保守下界 4.676∶1，高于 4.5∶1。Axe 的自动结果仍是 `incomplete`。逐项表、像素坐标及对照图：`/tmp/aq-s09-firefox-axe.SNYFQv/contrast-evidence/`（README SHA-256 `8ccb18176aa35ce8f716944f7b16d6a49cbfeb000605f5f93b01296df68a36d0`），不推广到其他主题、字号、设备或真实账户。

**19:27 补验，原账号 Axe 崩溃已定位到浏览器构建。** 同一冻结前端 `e4a7c6e…`、相同 Axe 规则和账号用例：Firefox 159 build 1572 的内容进程在最小非应用 HTML 的 ARIA 引用读取也以 signal 11 退出；仅更换为 Firefox 159 build 1575 后，账号 5/5、原目标独立 3/3，Linux WebKit 定向 1/1。未屏蔽规则或改应用。原范围 0 violation 仍有 `color-contrast` 一条规则的 16 个 incomplete 节点，不能作自动对比度通过结论。脱敏统计、冻结输入和归档摘要在 `/tmp/aq-s09-firefox-axe.SNYFQv/evidence/`；下面保留旧失败。

**19:09 后续，M06/M03 专项 PASS。** 在前端 `e4a7c6e…` 的冻结源码 `/tmp/aq-s09-product-picker.eLoOaz/snapshot`，重用原本地 Firefox/WebKit 与隔离配置。Firefox 和 Linux WebKit 各 22/22；真实协议注入涵盖按需产品列表、手动翻页/重试焦点与 320px 命中、合法撤回/拒绝/迟到身份响应，以及 M03 未知/已判陈旧两类。回执 `/tmp/aq-s09-picker-cross.yOYL8Y/`；不把它用于宣称账号 Axe 旁测已经解决。

**2026-12-05｜修复复验：原定 48 项在 Firefox 159.0 和 WebKit 27.2（Linux WPE）各全部通过。** 原 5 次失败的修复或测试更正见下节。扩展旁测仍有 1 项 Firefox Axe 扫描 `Page crashed`，在未修复基线也同点复现；不关闭 09.8。

## 局部修复与复验

| 初验项 | 判定、修复和保留的验收意图 |
| --- | --- |
| WebKit 日报 Esc | 真实关闭失败。原快照副本记录到 Escape 后 Vue 进入 `dialog-fade-leave-from`，遮罩的 `transition`、`animation` 都为 `none`，采样计时器继续运行但未观察到过渡所需的动画帧。`src/city/CityPage.vue` 在日报选择器匹配减少动效时直接给 ElDialog `css: false`，不再把业务层的关闭挂在 CSS 过渡的帧回调上。普通动效分支保留原过渡；随媒体查询变化更新，在离页时回收监听。原用例未修改，仍检查关闭、还焦、重新选择、M06 统计量、零值/缺测和返回。 |
| Firefox 来源栏高 | 测量误采。`576.0000152587891` 是 `boundingBox()` 的亚像素结果。`e2e/public-auth.spec.ts` 使用 CSS 像素整数 `offsetHeight` 精确断言 576，保留目录及提示无溢出、文字间距和页面横向重排检查；未改布局。 |
| Firefox、WebKit 认证标签文本选择 | 计算样式兼容差异。`src/shared/SkyFormField.vue` 把禁止选择显式应用到标签，保留输入框 `user-select: text`；两引擎通过原 `user-select`、点击标签聚焦、全选输入内容及后续布局断言。计算样式差异本身不证明原标签一定可以被选中。 |
| WebKit 放大后提交 | 实际键盘焦点边缘被裁。原快照在 390×844、根字号翻倍的注册页实测 Tab 可达按钮，但底边 `844.25px`，超出视口 `0.25px`，焦点环也超出；Enter 仍可提交。`src/auth/auth.css` 给聚焦提交按钮设 `scroll-margin-block: 8px`；诊断复测底边 `836.25px`。测试改用真实 Tab 从密码输入框经过显示密码按钮到提交，保留完整视口交集比 1、键盘提交和错误字段还焦断言。 |

复验目录 `/tmp/aq-s09-cross-repair.4qr6oR/` 从原冻结快照复制；相对输入清单只改上述四个文件，`repair-sha256.txt` 匹配仓库改动且原依赖校验通过。复用同一浏览器、私有 sysroot、回环配置和合成注入。F 和 real 构建均通过，入口摘要见 `final-build.sha256`；浏览器仍只消费 F 产物与 real Dev 源码。最终 `typecheck`、`lint` 均退出 0，见 `rechecked-typecheck.log`、`rechecked-lint.log`。

| 复验回执 | 结果 | JSON SHA-256 |
| --- | --- | --- |
| `final-firefox/results.json` | 54 PASS、1 FAIL，退出 1。原定 48 项全过；另加 5 项账号设置和 2 项城市历史。账号旁测 `account-settings.spec.ts:119` 在 Axe 扫描时 `Page crashed`，没有返回规则结果；原基线同点复现见 `/tmp/aq-s09-cross-engines.X6EISf/baseline-account-firefox/results.json`。未改动该用例。 | `2e03257a455b837518eea561e7e389b3018e407c27ce521cab66b4b5fb8119c5` |
| `final-webkit/results.json` | 55 PASS、0 FAIL，退出 0。选例与 Firefox 一致。 | `f6977eb8cf71540a005a12d9f42e85c21175f28f57fdc47a3862bca72d755e4e` |
| `final-chromium/results.json` | 22 PASS、0 FAIL，退出 0。日报、公共/认证及上述城市、账号调用方。 | `9faa93db2b009ac24a658b3db95d57be084b4763dc5b77b33aa040482b44bf6b` |

上表各组先实测了同一修复版业务源码；类型检查指出放大用例的前置 `Locator.focus()` 不接受 `preventScroll`，改用原生 DOM `focus()` 后只重跑受影响项。`keyboard-firefox/`、`keyboard-webkit/`、`keyboard-chromium/` 各 1 PASS、退出 0，未重复计入。各运行均无 Skip、无重试，结束后的回环服务监听记录为空。

WebKit 修复后实际生成且目视抽看 `final-webkit/artifacts/daily-reports-real-…-webkit/` 下的 `daily-chooser-320.png` 和 `daily-o3-evidence-1440.png`：两产品入口、一条 O₃ 夹具读数 `65 µg/m³` 及「日最大 8 小时平均值」均已绘制。Firefox 同状态截图在 `final-firefox/artifacts/`。这是减少动效模式及注入数据的实拍，不代替普通动效专项、原生 Safari 或实库对账。

## 冻结初验（保留红灯）

Firefox 159.0：46 PASS、2 FAIL；WebKit 27.2（Linux WPE）：45 PASS、3 FAIL。各选 48 个不同用例；下文是修复前的结果。两引擎的系统页、治理与通用弹层用例通过；WebKit 双日报主链在 M02 关闭选择器时失败，未到达后续 M06 读数断言。

### 基线与隔离

- 前端：`/tmp/aq-s09-final-front-recheck.q96sG8/snapshot`，基底 `a57c9a3b3445bb64b00343baa6b1c1c96e4bbca8` 加当时冻结的工作树。本轮结束重新以 `sha256sum --quiet -c` 校验 `input.sha256` 和 `deps.sha256`，两项均退出 0。输入清单 SHA-256：`94da262846b08b1865ab33a95df05851cf1209304c2b016800a7c58537fe9a68`。
- F 入口 `dist/index.html` SHA-256：`78a3a1c3128e16956ae89119e3bd3fcd4c09ef8ace6678d7b1def5adcf153955`。冻结 real **构建产物** `dist-real/index.html` SHA-256：`ae9cd9b0cdfc1ce9e627bae8b70009cdabbb51df5469c4ebae07e4fd071ce246`。本轮测试使用 F 构建的 Vite preview（`127.0.0.1:4405`）和冻结源码的 real Vite dev（`127.0.0.1:4406`），real API 由 Playwright 注入，不是对 real 构建产物或持久 Web 的验证。
- Ubuntu 24.04.5、Node.js 24.19.0、锁定的 Playwright 1.65.1；Firefox build 1572、WebKit build 2388，均为 headless。补测在 `unshare -Urn` 内只启用 `lo`，没有 IPv4/IPv6 出站路由，清除代理并用私有浏览器配置。各次 `network.txt`、`network-after.txt` 与空的 `remaining-listeners.txt` 记录隔离和端口回收。没有访问持久库、8099 业务实例、自然采集服务或源站，也未使用 `reader.json`。
- WebKit 初次安装告警见 `install.log`。仅以 `apt-get download` 下载 Ubuntu 24.04 的固定版本依赖，再用 `dpkg-deb -x` 解压到 `/tmp/aq-s09-webkit-sysroot.LwbBfQ/root`。该目录的 `direct-packages.txt`、`transitive-packages.txt`、`final-package.txt` 和下载日志记录了包版本；`wpe-ldd.log` 无 `not found`。临时包装器只为 WPE 进程设置 `LD_LIBRARY_PATH` 及浏览器资源路径；没有 `sudo`、宿主包安装、业务代码或 Git 更改。`webkit-run/smoke.exit=0`：浏览器自报 27.2，渲染 HTML 并生成 400×300 PNG，日志有 automation session 和 a11y bus 提示。随后应用用例真实运行；不是仅凭链接检查判定可用。

### 实测范围

| 冻结用例 | 主要核对项 | Firefox | WebKit WPE |
| --- | --- | --- | --- |
| `daily-reports-real.spec.ts`（real 注入） | M02 同城分页双日报入口、选择及还焦；M06 精确产品、地方日期、统计量、零值/缺测、返回；续页 503/401/403、会话切换 | 5 PASS | 4 PASS、1 FAIL；M06 主链后续未执行 |
| `system-real.spec.ts`（real 注入） | 匿名回跳、403 能力恢复、404、过期会话、CSRF、前进/后退；两档系统页实拍 | 9 PASS，其中截图项补跑 | 9 PASS |
| `overlay-layers.spec.ts`（F） | Select 反向按键、Esc 分层退出、还焦、背景隔离，M08 短屏日期及账号未保存确认；含 320×460、模拟触摸及两档动效偏好 | 10 PASS | 10 PASS |
| `sky-appearance.spec.ts`（F） | 玻璃/实体切换、计算样式、存储失败、打开的弹层对适用偏好的响应 | 4 PASS | 4 PASS |
| `operations.spec.ts`（F） | M10 桌面趋势与同版本数据表、异常/缺口、首写抽屉及 M08/M09 下钻返回、短屏与窄屏 | 6 PASS | 6 PASS |
| `operations-real.spec.ts`（real 注入） | M10 按需读、旧响应隔离、诊断/审阅权限分离与写入量条件 | 4 PASS | 4 PASS |
| `public-auth.spec.ts`（F） | 公共来源导航、登录/注册、320 CSS px 自动无障碍检查、文本放大与布局 | 8 PASS、2 FAIL | 8 PASS、2 FAIL |

Firefox 的高对比用例按原脚本重载后断言，不计为高对比实时事件通过。`sky-appearance` 中仅 Chromium 走 CDP 的减少透明度分支，这两引擎均 **NOT RUN**。触摸、强制颜色和其他系统偏好均为自动化模拟，不是操作系统或真机验收。

### 未通过项

| 引擎和用例位置 | 实际结果及边界 |
| --- | --- |
| WebKit，`daily-reports-real.spec.ts:68` | 1440×900、`reducedMotion: 'reduce'`。两条产品链接可见；按 Escape 后选择器进入 `is-closing`，5 秒后仍可见。截图中触发按钮已显示焦点环，选择器仍绘制在页面上；不能用焦点环代替隐藏断言。单 worker 原样再跑一次，同一步失败；后续 320px 选择、M06 读数和返回未验，不判为数据错误。 |
| Firefox，`public-auth.spec.ts:82` | 1227×813 来源页左栏严格高度断言期望 `576`，实际 `576.0000152587891` CSS px。记录为断言失败；该差值本身不能证明渲染溢出，后续间距和滚动断言未执行。 |
| Firefox、WebKit，`public-auth.spec.ts:241` | 759×813，登录用户名标签计算样式 `user-select: auto`，期望 `none`，两引擎均等满 5 秒。冻结的 `SkyFormField.vue` 把 `none` 写在父 `.sky-form-field`，不是直接写在 `label`。这里只确认计算样式不符；该用例后续点标签、输入选区和宽屏断言未执行。 |
| WebKit，`public-auth.spec.ts:308` | 390×844，根字号翻倍后提交按钮聚焦，视口交集比为 `0.9964927434921265`，未满足 `1`。字号翻倍的断言已通过；后续提交及错误焦点断言未执行，不能据此判定按钮无法提交。 |

### 运行回执与实拍

以下路径相对于 `/tmp/aq-s09-cross-engines.X6EISf/`。补测使用保存在该目录的 `run-isolated.sh` 和 `cross-engine.config.ts`；复用冻结配置和用例，仅指定原服务工作目录、WebKit 私有启动器及产物目录。常规运行使用 2 workers，系统与日报截图补跑及单条复现使用 1 worker；全程 `retries=0`，未修改断言。

| 回执 | 结果 | JSON SHA-256 |
| --- | --- | --- |
| `firefox-results.json`、`firefox.log`（当日先前运行） | 27 PASS、0 FAIL、1 SKIP，25.2 秒；原 shell 退出码没有单独存档。跳过的是 `SYSTEM_STATE_SCREENSHOTS` 未设置的可选 403/404 截图项。 | `bc50593efde2ada1d4ee4feffed39da444183a40bdead83ae39582d701530506` |
| `firefox-supplement/results.json` | 18 PASS、2 FAIL、0 SKIP，32.6 秒，退出 1。补验公共/认证及两组治理用例。 | `795e0e34f8a092419e2e8e98830f0167248b38b7aab4f9bda21082deb0fedb75` |
| `firefox-render/results.json` | 2 PASS、0 FAIL、0 SKIP，9.9 秒，退出 0。重跑日报主链取证并补齐原跳过的系统截图；日报主链只计一次。 | `be5ac64fef7927e11c181bf3d34744f221c8050b41e9b82b892b8d1f81b2af64` |
| `webkit-run/results.json` | 45 PASS、3 FAIL、0 SKIP，114.3 秒，退出 1。 | `de4c1aa031139972d7c2c702be9943d18df42f74931136c19f5f285748b58730` |
| `webkit-daily-recheck/results.json` | 原日报主链复现 1 FAIL，退出 1；不重复计入 48 项。 | `7a4b388d61c6423f92c4c10d5953db2db1012934792a2684ea46249a7a06baca` |

- **日报实拍：** `firefox-render/artifacts/daily-reports-real-…-firefox/` 下 `daily-chooser-320.png`（320×800）两产品入口可见，`daily-o3-evidence-1440.png`（1440×900）显示产品 10、夹具 O₃ `65 µg/m³` 和「日最大 8 小时平均值」。`webkit-run/artifacts/daily-reports-real-…-webkit/test-failed-1.png` 是 Escape 后仍可见的 1440×900 失败画面；`webkit-daily-recheck/artifacts/` 有独立复现截图。没有 WebKit 成功的窄屏日报或 M06 截图。
- **系统页实拍：** `firefox-render/system-screenshots/` 和 `webkit-run/system-screenshots/` 各四张 `sys-{403,404}-{1440x900,390x844}.png`。截图前已断言标题焦点及主要恢复按钮可见；抽看 WebKit 窄屏 403、桌面 404，插画、标题及返回操作均已绘制。
- **治理实拍：** `firefox-supplement/test-results/m10-captures/` 和 `webkit-run/test-results/m10-captures/` 各七张。抽看 Firefox 桌面正常态有两块趋势图；两引擎 `evidence-390x844.png` 均显示首写时刻、证据时间线及下钻入口。上述治理截图来自 F，不表示实际 Worker、Beat 或写入账本可用。其余截图和失败附件位置见各目录 `run.log`、`results.json`。

**NOT RUN：** macOS/iOS Safari、真机触摸、系统朗读、日报选择器普通动效专项、两引擎全站七档矩阵、像素级对比及持久服务上的跨引擎验证。可对照[实库日报 Chromium 验证](daily-accessibility.md)、[Chromium 导航资源验证](browser-resources.md)与[路由覆盖索引](frontend-route-coverage.md)，但不把这些结果或历史前端精修归档计作本次跨引擎通关，也不关闭 09.8。
