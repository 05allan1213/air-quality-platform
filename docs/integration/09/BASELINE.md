# 09.1-B01 双仓起点

|项目|开始现场|核对方法|
|---|---|---|
|后端|`main`，`2873cff95c3a1c00a573477596bad0c3000f095a`|`git rev-parse HEAD`、`git status --short --branch`，启动时工作区和暂存区无改动|
|独立前端|`main`，`7b86b724ba05cf77bb42ed7efae03366c51a30bd`，之前的视觉封版 `93b4116`|同上；现行规范以该前端的 `DESIGN.md` 为准|
|接口|两仓 `docs/api/openapi.v1.json` 字节相同，SHA-256 `ef77731310d9f82c16fbe925b5d768ea7b127c22a14021ae1183c42805d2afef`|用各自起始 SHA 执行 `git show <sha>:docs/api/openapi.v1.json` 后取 SHA-256|

以 [V4.0](../../backend-remediation/08.10/02_SYSTEM_DESIGN_V4.md)、[来源和采集计划](../../backend-remediation/08.10/03_CNEMC_COLLECTION_PLAN.md)及 [08.10 移交](../../backend-remediation/08.10/INTEGRATION_HANDOFF.md)为起点。历史 PASS 不计本轮。后续本地提交、未提交改动和实际容器分别记在[进度](progress.md)与[运行说明](01_RUNTIME_ENVIRONMENT.md)，不要用 HEAD 代替运行产物。

本轮保全标准卷并建立新的 S09 持久库；PG、同源会话、Web、Worker 和唯一 Beat 的实测见 [09.1](01_RUNTIME_ENVIRONMENT.md)。旧北京批的单独使用范围不会随新批次扩大，不以整库复制或恢复旧标准卷来验证迁移。
