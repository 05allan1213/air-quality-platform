# 后端的持久边界

产品含义、授权与统计口径只在[公共业务规则](../../docs/BUSINESS_RULES.md)维护；HTTP 见[公共契约](../../docs/API_CONTRACT.md)。本文件说明改动哪一层可能影响哪些账本和运行保护。

## 从来件到一次获权读取

- `observations` 保存 `Source → Product`、版本化 `SourceReference`、城市/站点来源标识的有效期及 `SiteEpoch`。先解析来件在报告时段的身份，再归一化观测键；小时键与地方报告日分开，数据库用约束维持唯一身份。改外部代码映射须一起检查站址期和现有修订，不能仅按名称重新绑定。
- 一个 Batch 属于来源材料、运行和产品语境，逐项 Receipt 区分新增、重投、质量事件等；观测身份与修订分表。同键不同来件在事务内锁定并按来源顺序判定，争议和更正保留原证据，不能更新一行覆盖历史。模型的可见关系还受迁移中的约束、触发器约束；只改 ORM 会破坏并发或旧数据行为。看[模型](../backend/observations/models.py)、[写入](../backend/observations/revisions.py)、[水位回归](../tests/test_observation_revisions.py)、[迁移](../backend/observations/migrations)。
- [读取集合](../backend/observations/dataset_reads.py)、[选择](../backend/observations/selection.py)与[投影](../backend/observations/projection.py)根据实际贡献建立当前可见集合，之后才能选窗、排序、分页和汇总。精确查询、研究与质量审阅不共用一个无限制 queryset；[研究输入与锁](../backend/observations/research_access.py)和导出下载均须复核。北京旧批的具名精确读边界不适用于任意历史，受监督的有限日期样本也不是长期采集许可。
- `accounts` 管 Session、会话代次、具名资格、本人资源及命令回执。工作区见[能力投影](../backend/accounts/profile.py)；写操作另锁定主体/目标与当前版本并复核管辖。质量由[事件与裁决](../backend/observations/quality_governance.py)处理。受控 Admin、SPA 能力与主机维护命令各有边界；已封存的历史模型不表示仍有对应写 API。`samples` 隔离合成夹具。

## 作业、窗口与投递

[Job、计划模板/时段、WorkWindow、Run 与 RunItem](../backend/collection/models.py)分开：计划变更不能改写既有窗；同一窗可能经历多个尝试。有版本的预览和激活见[计划入口](../backend/collection/s08_schedule.py)。[对账与领用](../backend/collection/services.py)先在 PG 登记，再在事务提交后投递；Worker 领租约、核当前 owner，在源预算/暂停与有效期内处理，完成时核归属。消息重复、投递不确定、租约过期均回到原窗/Run 对账，不把 Celery 消息当新业务意图。Beat 周期唤醒扫描，不是每次唤醒都访问来源。

固定端点白名单和读入大小/行数上限见[CNEMC 适配器](../backend/collection/adapters/cnemc.py)。A01/02/03/04/05/06/07 对应已登记产品；A10 只作对已有整点批次的受控比较，不能补写 A07，其他研究过的端点不自动成为适配器。登记需受审清单、操作者与 `products[].source_reference` 的数据集及版本；[登记命令](../backend/collection/management/commands/cnemc_register.py)拒绝过大或重复键的输入，不访问网络，新作业默认关闭。固定地址并不授予使用权；预算、范围、签发和来源材料须分别满足要求。实际传输检验 TLS，不跟随重定向或继承任意代理。

`config` 负责实例登记、HTTP 和进程监督。Web、单槽 Worker、Beat 共享 Django 业务及迁移；Windows Worker 采用非 eager 的 `solo` 池。首次明确认领专属空库及整套空队列，在[双端登记](../backend/config/instance_identity.py)下关联实例、pair 和失败可恢复的中间状态。日常启动验证登记，不自动迁移或重绑。[Django 连接守卫](../backend/config/registered_pg/base.py)在实际物理连接返回给迁移或业务前复核配对；重连也不能沿用旧会话的检查结果。[Kombu 连接守卫](../backend/config/paired_redis.py)在实际 Redis 会话认证后、队列使用前复核相同配对，覆盖生产者与消费者的重连。唯一 Beat 持有 PG 会话锁、单调代次与匹配的队列栅栏；[实际入队](../backend/config/beat_guard.py)先核对实际 ACL 的两项写权限，再原子核验发布者与调度槽去重，[调度写回](../backend/config/scheduler.py)核当前 PG 归属，交接不能沿用旧代次的心跳。业务任务仍按自身回执与租约对账。

原生 Windows 的 H 暂存由[Worker 易失存储](../backend/observations/windows_stage.py)保管：只接受受限的本机认证操作，原文不进入 PG、持久化 Redis 或普通暂存文件；DPAPI 保护的身份绑定 Windows 账号与机器，清理与旧代次有别。进程丢失意味着必须重取获准输入，不表示可伪造一次成功导入。Linux/容器沿用受约束 tmpfs。在线采集仍须专属容器出口，Windows 不因可运行 Worker 而增加来源权限。

## 地图与来源材料

- 正式地图为 Natural Earth 1:50m Shaded Relief Basic 2.0.0 裁剪（[公有领域条款](https://www.naturalearthdata.com/about/terms-of-use/)）。[元数据](../backend/observations/data/national_relief.json)与 WebP 一起分发：CRS84 经度在前，外边界 `[73,3,136,54]`，1008×816；左上原点，`x=(lon−73)×16`、`y=(54−lat)×16`，`contain` 时还要算实际图像偏移。以同一原始 ZIP、Pillow 13.0.0 执行 `python docs/sources/generate_relief.py /path/to/SR_50M.zip backend/observations/data --check` 可离线复算。底图不是行政边界或空气质量。
- [城市定位清单](../backend/observations/data/city_places_2026_12_04.json)记录 Natural Earth 5.1.2（公有领域）和 GeoNames（CC BY 4.0）等来源、修改及署名；保留[身份核对材料](sources/GEO_CITY_IDENTITY.json)。行政代码不自动等于 CNEMC 标识，必须有源绑定和同刻记录；位置清单不是应报名册。
- UCI 501：Chen, S. (2017), *Beijing Multi-Site Air Quality Data*, UCI Machine Learning Repository，DOI `10.24432/C5RK5G`，[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。[导入器](../backend/observations/import_uci.py)核原档，限奥体中心/昌平、两个 48 小时窗、六项浓度，规范化时间、单位及缺测，署名须随获准输出。深圳开放数据的 D 以[来源登记](../backend/observations/management/commands/register_shenzhen_daily.py)和[导入核验](../backend/observations/management/commands/import_shenzhen_daily.py)为边界，保留城市、地方报告日、有限样本与批次，不与 CNEMC 日产品互换。
