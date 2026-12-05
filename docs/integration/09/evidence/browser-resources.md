# 09.8-RES-01 浏览器导航回收与传输取消

19:20 北京时间复验：使用前端 `e4a7c6e…` 的 F/real 冻结产物，20 个导航周期完成，`faults=[]`。早/晚样本：documents 3→3，DOM 节点 2,220→2,220、监听器 645→645，堆 +2,018,676 B（限 2,097,152 B）；观察目标/相关 interval 末值 0。`/tmp/aq-s09-final-resource.Nko2O8/result.json`，不是长期实库浏览器内存证明。

**PASS，限两次有界隔离 Chromium 测量。** 2026-12-05（北京时间），Chrome `158.0.8127.36`、1440 × 900、减少动效。`unshare -Urn` 内只启用 `lo`；脚本启动两套随机端口静态服务和无痕浏览器，结束按各自句柄关闭。无真实凭据、Django、持久 PG、源站或采集应用请求；不占用自然采集窗口。两套页面均来自 [338 项通过的冻结构建](frontend-route-coverage.md)：F 入口 SHA-256 `78a3a1c3128e16956ae89119e3bd3fcd4c09ef8ace6678d7b1def5adcf153955`，real 入口 SHA-256 `ae9cd9b0cdfc1ce9e627bae8b70009cdabbb51df5469c4ebae07e4fd071ce246`。

## 测量及判据

F 使用应用自带数据及合成管理会话；同一 SPA 文档从说明页出发，经 M01（46 地图点，放大、复位）、M02、M03、M04/M05 分析默认统计视图、M06、M10（运行诊断两个 canvas）再回说明页。用实际路由切换，每轮验证 `performance.timeOrigin` 不变；不通过重载释放资源。ECharts 所用 `_echarts_instance_` 标记对应库的初始化和销毁路径，探针只追踪标记 ID，不保存已脱离 DOM 的节点。回到同一个说明页并跨两帧后，通过 CDP 执行 GC，记录文档、DOM 节点、JS 事件监听器、`JSHeapUsedSize`、显式 ResizeObserver 目标及活动 interval。样本不包括非周期性 `setTimeout`、GPU 或原生进程内存。

- 每轮回到说明页必须无存活图表标记、图表 canvas 和地图点；累计初始化与销毁一一对应。预热三轮后，回收点的 observer 目标数和 interval 数不得漂移。
- 对 CDP 全局计数比较正式样本前、后各三分之一的中位数；预设上限为文档 +0、节点 +128、监听器 +16、堆 +2 MiB。阈值仅用于本定向回归，不是产品承诺或泄漏判定。保留逐样本尾段趋势，不用单次堆峰值定性。
- real 构建用本机合成 HTTP API 让产品 7 的旧查询持续挂起；同文档切到产品 8 后，要求仅发送一次 `7`、一次 `8`，新数据可见，Chrome 报 `net::ERR_ABORTED`，服务器在未发送正文时观察到旧响应连接关闭。两轮各重复五次；这证明浏览器传输确实中止，不证明 Django/PG 已执行的工作立即停止。脚本同时拒绝跨源和非读 HTTP，并检查 HTTP 错误、控制台 error 与未捕获页面异常。

## 已有收据

|正式周期（另有 3 轮预热）|图表标记初始化 / 销毁|回收时文档 / DOM / 监听器|回收时 observer 目标 / interval|堆中位数变化，字节|real HTTP 取消|
|---|---:|---|---|---:|---|
|20|207 / 207|3 / 2,220 / 645，前后相同|0 / 0|17,903,590 → 19,772,656（+1,869,066）|5/5 PASS|
|30|297 / 297|3 / 2,220 / 645，前后相同|0 / 0|19,003,498 → 20,648,104（+1,644,606）|5/5 PASS|

两次均无残留画布、地图节点、错误响应、控制台 error 或未捕获异常。30 轮末六个 GC 后堆样本从 20,614,792 到 20,786,904 字节，上升尚未停止，且没有对应 DOM、监听器或图表标记增长。**短程阈值通过不能证明堆已进入平台期，更不能宣称无泄漏。** 后续如需签收长时间运行，应用更长的固定导航循环、在同一卸载点做定时堆快照，并与不导航基线比较；仅在发现保留路径后再修改业务代码。地图只验证 46 个 F 点上的缩放和复位，未由此替代 338 城实库或拖动帧间隔验收。

原始 JSON：`/tmp/aq-s09-navigation-resources.A0fYCQ/result.json`（20 轮，SHA-256 `f1cf7cb63738132b15c997c7c16ef504678c61ce8f541231bacbafe26214bcac`）；`/tmp/aq-s09-navigation-resources.JcdGd5/result.json`（30 轮，SHA-256 `805e6fe2c9eb51468688f67136708bee218e7d99acd470cc20e4ea25ba0aca24`）。两次退出 0。首个探测脚本曾误用路由标题作说明页 H1，未进入采样；改为实际 `#about-title` 后才运行以上两组，不是应用修复。

在前端仓根目录复验（F 与 real 产物需从同一已核定的源码快照分别构建）：

```sh
unshare -Urn sh -c 'ip link set lo up && exec node scripts/verify-s09-navigation-resources.mjs "$@"' sh \
  /path/to/fixture-dist /path/to/real-dist 20 > /private/evidence/navigation-resources.json
```

[核验脚本](../../../../../air-quality-frontend/scripts/verify-s09-navigation-resources.mjs)：SHA-256 `18d308ec2cf81a9fb7d364e1e6e9fd6cab184220c339bd3e9fe0dad5e403e6d7`，`node --check` 和定向 ESLint **PASS**。**NOT RUN：**正式库长期导航、生产后端在途事务取消、跨浏览器资源释放、持续堆快照及归因、GPU/能耗、首屏/拖动帧预算和长表格负载。不是全站性能终验。
