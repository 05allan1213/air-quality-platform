# 在独立实例启用固定出口采集

V1 的日常启动使用 `CNEMC_MODE=off`。已存的正规数据可继续查询。在线采集使用专用 Worker，部署入口为 `./deploy --online`。该 Worker 只接内部网络，HAProxy 将固定主机名的 TLS 流量送往登记端点。标准 Worker 在此模式缩为零。实际适配器检查 TLS、来源状态、配额与返回结构。详见[采集规则](../COLLECTION.md)和[端点映射](../design/CNEMC_ENDPOINT_MAPPING.md)。

先按项目 README 初始化**专属新实例**并构建两种镜像。在 `.runtime/compose.env` 追加 `CNEMC_MODE=periodic`。切换前停止同一实例的常规应用，确认没有在途任务，再运行下面的命令。`--online` 在受限拓扑上消费此设置。库内作业仍由有对应权限的操作者登记、预览和启用。

```sh
./deploy stop frontend web worker beat
./deploy --online up -d --wait
./deploy --online ps
./deploy --online exec worker-cnemc python backend/manage.py cnemc_register --help
```

操作员在「采集任务」检查 Job、最近 Run、业务窗、计划和下一到期时间。遇到限流、来源暂停或结构变化时查看原始原因和预算，按适用来源条件恢复。停止在线应用使用 `./deploy --online stop`。切回常规模式时先停止专用 Worker 及网关，确保原发布者退出，沿用同一 PG、Redis 和原锁。

原有第 09 阶段业务安装继续使用自己的私有配置、镜像和运维手册。该手册可由 `git show 0ead51d:docs/integration/09/LOCAL_RUN_GUIDE.md` 查阅。新实例指引适用于新卷。
