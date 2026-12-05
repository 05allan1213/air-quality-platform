# 09.8-VIS-D-01 双日报阅读的多分辨率可访问性

**PASS，限真实 M02 → M06 日报阅读。** 2026-12-05 14:10（北京时间），Chrome `158.0.8127.36`、普通账号、`zh-CN`、浏览器时区 `America/Los_Angeles`。本机持久库与同源应用；HTTP 入口 SHA-256 `73ef8dd960b814efb7b2de3e46cdb8bac8ace6ce86941738d6a1e3583a46cf3b`，与 `site-city-daily-r1` 一致。使用 [A06 真实首批回执](live-a06-first.json) 作独立修订对照；无响应注入或替换。

| CSS 视口 | M02 / M06 实测文档滚动宽 | 日报选择器 / 证据抽屉宽 | 结果 |
|---|---:|---:|---|
| 1920 × 1080 | 1920 / 1920 | 530 / 406 | PASS |
| 1440 × 900 | 1440 / 1440 | 530 / 406 | PASS |
| 1366 × 768 | 1366 / 1366 | 530 / 406 | PASS |
| 1280 × 800 | 1280 / 1280 | 530 / 406 | PASS |
| 768 × 1024 | 768 / 768 | 530 / 406 | PASS |
| 390 × 844 | 390 / 390 | 366 / 370 | PASS |
| 320 × 720 | 320 / 320 | 296 / 300 | PASS |

- **键盘与读数。** 全部七档均从 M02 按 Tab 找到选择器按钮，用 Enter 打开，核两条独立 D 入口；Esc 关闭且还焦。重新打开后经 Tab 选 A06，再按 Enter 进 M06；相关键盘落点中心无遮挡，测得 2 px 焦点轮廓，所选链接高约 60 CSS px。认证精确读 HTTP 200、A06 Product 10、北京、源地方日 `2026-12-04`、`observed_at=null`、SO₂ 修订 `31273`，与首批 PG 回执相同。表格保留该报告日；证据抽屉显示来源署名与 `daily_mean`（日均值）。Tab 到抽屉内部阅读区域、End 滚动，统计量完整进入视口；320 px 的该区域滚动约 387 px。Esc 还焦到证据按钮，键盘返回 M02 后还焦到日报选择器。
- **偏好模式。** 390 × 844 补测三条独立用例：减少动效（玻璃）、强制颜色加减少动效、显式实体加减少动效，均走同一实际读链。以媒体查询命中及实际计算样式确认：减少动效时证据抽屉无位移与过渡；两种实体分支下选择器和证据抽屉均无 `backdrop-filter`、为不透明底（强制色白底，显式实体 `rgb(239, 247, 252)`）。显式外观开关在登录页也以键盘单独核 `aria-pressed`，正式读链使用同一个浏览器本地偏好，不更改服务端账号设置。
- **观察范围。** 最终轮 10/10 PASS、零浏览器异常、零观察到的跨源或非读请求尝试；仅 Session 登录走认证 POST。没有采集、导出、收藏或治理操作。此前同一标签反复重导航有两项未通过（1440 px 未观察到正常入口挂载；320 px 选择后未观察到精确响应，截图仍在选择器）；按档换新标签且保留同一 Session，并在截图后复核焦点后，复验与最终轮均未复现。不能据此断定先前超时的业务根因，失败仍留在原收据。

**证据与复验。** 仓外私有 `~/.local/state/air-quality-s09/evidence/daily-accessibility-Q89Bj0/` 共 20 张 PNG 和 `result.json`，包含视口、矩形边界、焦点、模式、修订、响应状态和内部滚动；用户名在截图被遮盖。回执 SHA-256 `7a00b5d66d5ed9676ab983cfdb240b2df4e4716ca1f2d0daaa8f0bb9257b84b2`。上轮故障记录在同级 `daily-accessibility-7lydDM/`。脚本 SHA-256 `fd9a1143988ff4a92ab907172d50892812ffa5d1c91be889d3abdbbe2f4cc130`，`node --check` 和该文件 ESLint PASS。前端仓根目录运行：

```sh
node scripts/verify-live-daily-accessibility.mjs \
  ../air-quality-platform/docs/integration/09/evidence/live-a06-first.json \
  "$HOME/.local/state/air-quality-s09/evidence" \
  < "$HOME/.local/state/air-quality-s09/reader.json"
```

**NOT RUN：**非 Chrome 引擎、真机触摸、读屏软件、实际像素对比度、减少透明度媒体分支和浏览器无滤镜分支。不签收全页设计、全站无障碍或全站终审；七档不重复 A06 全指标和历史日对账。
