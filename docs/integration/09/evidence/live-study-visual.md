# 09.6-B 真实研究结果：七档视口补验

## 修正后复验：PASS

**2026 年 12 月 5 日 09:07:20–09:07:51 UTC，Chrome 158.0.8127.36。** 本地集成站点 `127.0.0.1:8099`，页面 `/app/analysis`，中文界面、浏览器时区 `Asia/Shanghai`。使用流程 B 的 UCI 501 H 库存和两个已有的无管理权限账号，从表单操作，不拦截或替换 API 响应；这不是 F 或 real 注入测试。

| 检查 | 结果 | 证据 |
| --- | --- | --- |
| 脚本语法、定向 ESLint、`git diff --check` | PASS | `node --check scripts/verify-live-research.mjs`；`node_modules/.bin/eslint scripts/verify-live-research.mjs`；`git diff --check -- scripts/verify-live-research.mjs` 均退出 0。 |
| 三种真实结果、七档视口 | PASS | 趋势与分布、对象对比、Pearson 各 `7/7`；三种方法各一次初始计算，两个 POST 到 `/api/v1/analysis/statistics/`、一个到 `/api/v1/analysis/compare/`。缩放和恢复视口期间三组均为零额外分析 POST。之后原流程的下钻、方案复跑和修改不计入截图请求数。 |
| 流程 B 与资源清理 | PASS | 退出 0。支撑数据往返、保存与复跑、CSV 下载、第二账号隔离、票据详情、方案改名和更新均通过。只在本轮创建的 1 份方案和 1 张票据上执行生命周期操作；均收到删除 `204`，所有者复读及票据下载为 `404`。 |
| 仓外文件核对 | PASS | 21 个 PNG 文件的宽度、全页高度下限、私有权限及 SHA-256 均核对通过。各文件摘要、几何及结果见回执。 |

从前端目录运行 `node scripts/verify-live-research.mjs --visual-results --resource-lifecycle`，沿用流程 B 的两账号 stdin 输入；清理模式要求首账号是专用测试账号。核验器按现有站点目录顺序选择「监测站点 → H 产品 → 所属城市 → 站点 → 指标」，失败诊断只记录控件阶段及白名单 API 路径和状态码。

每种方法在计算结果已加载后原地切换 `1920×1080`、`1440×900`、`1366×768`、`1280×800`、`768×1024`、`390×844`、`320×720`，待字体和布局更新后截图，最后恢复原视口。21 档的根元素和 `body` 横向滚动宽度均等于视口宽度，结果容器及外框没有跨出边界。`320×720` 下三种主图画布均为 `282×210` CSS px，趋势与分布的浓度分布图为 `282×146`；趋势统计表、对比统计表、Pearson 覆盖表的 `clientWidth / scrollWidth` 分别为 `280/578`、`280/729`、`280/469` px，横向滚动局限在表格容器。

本次日粒度结果没有热图画布，Pearson 没有时间桶明细表；未验图表弹窗、交互、键盘与辅助技术、特殊媒体模式、跨引擎或截图像素级差异。

复验私有目录：`~/.local/state/air-quality-s09/evidence/live-study-visual-jZJWmF/`（`0700`）。截图文件名为 `{statistics,compare,pearson}-<宽>x<高>.png`，遮盖账号显示名称。`receipt.json`（`0600`）SHA-256：`a0954139f4c3d56c8ad6a635ac6817acf8c2f15856aa380a424b07165dec8c81`。实收页面 HTML SHA-256：`849d47cf181b67e23617b238a15d243911d5fd18a85e84bf6378d5390814cd3d`；执行脚本 SHA-256：`1e2eac1f5ddc03a5b4fcbf87442851302b4af5780e6be4faca112435f0dfd5fc`。

## 首轮尝试：FAIL

**同日 09:00:25–09:00:33 UTC，同一浏览器和 HTML。** 第一用户登录、能力检查和日期选择通过；在 `趋势与分布/series` 阶段中止，首轮回执未记录具体失败控件。源码比对发现旧脚本只在双站对比时选择所属城市，而当前 H 单站分析也需先选城市；补齐步骤后复验通过。首轮截图 `0/21`，未创建或删除方案、票据，第二账号隔离检查 `NOT RUN`。

首轮私有回执：`~/.local/state/air-quality-s09/evidence/live-study-visual-YrYP6S/receipt.json`，SHA-256：`5585a3859fa6356dfbc80590d0c866cd74c4078a497e033ae623d962e8743f6d`；执行脚本 SHA-256：`bed5500edeb539d9aefa70ad0f3a1f962d8247a5bf62edac275832092a9ba12e`。
