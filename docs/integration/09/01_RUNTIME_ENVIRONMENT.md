# 09.1 本地持久联调环境

**运行基线**：前端 `7b86b724`，`VITE_API_MODE=real npm run build` 的独立产物。后端 `2873cff` 加本次 `config/spa.py`、`settings.py`、`urls.py` 及 `compose.s09.yaml`。Compose 镜像构建清单 `sha256:03646c54585ac148dcf565581b17a29358438144ba7cf59864122eb77d97e11f`。以下是本轮运行时结果，不是最终版本验收。

| ID | 检查与预期 | 实际结果 |
|---|---|---|
| 09.1-01 | 新项目仅用自己的卷和 Redis，迁移成功；不启动旧卷 | PASS。`aq-s09-business`、`aq-s09-business_pgdata`。初始 SQL：`aq_s09_business`、非默认应用属主 `aq_s09_app`、PostgreSQL 16.16、public 表数 0；Redis DBSIZE 0。迁移容器正常退出 0。|
| 09.1-02 | real SPA、Django 和静态资源同源，Beat 身份可核 | PASS（启动）。Web、`worker-cnemc`、Beat、专用网关、PG、Redis 在运行。Beat 使用 `config.scheduler.ObservedScheduler`，未启动普通 Worker。`http://127.0.0.1:8099/health/ready/` 返回 Web/PG ok；`/app/login` 返回包含 real 构建入口的 HTML。此健康端点不证明上游采集。|
| 09.1-03 | 浏览器公开注册、登录、刷新；缺失 CSRF 的写操作被拒绝 | PASS。Chromium 通过实际注册表单 201、登录表单 200；Session Cookie 为 HttpOnly，登录后 CSRF 轮换，`/api/v1/me/` 返回当前注册用户，刷新之后仍为 200。省略 CSRF 的退出 POST 返回 403 `csrf_failed`。无业务响应注入、跨源请求或页面未捕获异常。|
| 09.1-04 | 前端的路由回退不得接管 API、探针、Admin 或不存在的静态文件 | PASS。`tests/test_s09_spa.py` 两项通过，覆盖 HTML 与 JSON 内容协商、旧入口、深链、静态文件字节、404、非读取方法及不完整产物；Ruff lint 和格式检查通过。这两项未连接业务库。|

**当前实例操作**（后端仓库根执行）。凭据仅在仓外私有目录，不输出完整 Compose 配置；`site/` 为已构建前端，`beat.lock` 是 PG 与 Redis 登记实例的一部分。

```sh
s09() {
  docker compose -p aq-s09-business --env-file "$HOME/.local/state/air-quality-s09/compose.env" \
    -f compose.yaml -f compose.offline.yaml -f compose.cnemc.yaml -f compose.s09.yaml "$@"
}
s09 ps -a
curl --fail http://127.0.0.1:8099/health/ready/
```

`CNEMC_MODE=off` 是本次启动检查的实际配置；本收据不证明持续采集。不要用 `down -v` 回收本业务库。专用 Redis 重启会丢失内存身份标记，须按[运维手册](../../operations/S07.md)核对实例归属、新代次并重新登记后启动唯一 Beat。原标准卷继续就地保全，不做全卷复制。
