# 城市空气质量监测数据分析平台 · 后端

本项目面向毕业设计中的空气质量观察、历史研究和采集治理。Django/DRF 提供同源 API，PostgreSQL 保存观测、来源、修订、作业和质量回执，Redis 负责投递，Celery Worker 执行任务，一个 Beat 负责调度。V1.0 工程基线与同级目录 `air-quality-frontend` 的 `v1.0.0` 配套。两仓各自可独立开发和构建。

## 原生运行

以下命令从本仓库根执行。验证环境为 Linux/WSL2、Python 3.13.18、uv 0.13.6、PostgreSQL 16 和 Redis 7。使用本地 Linux 文件系统保存私有实例和调度锁。首次安装需要锁文件所列的软件包或可用缓存。提供基础设施的 Compose 路径使用本机 Docker Engine 和 Compose v2 以上，验证版本为 Engine 29.10、Compose 5.8。

```sh
uv sync --locked
. .venv/bin/activate
python scripts/configure.py
./deploy --native up -d --wait db redis
python main.py init
python main.py admin       # 按提示创建本实例的首个管理员
python main.py
```

看到 Web、Worker、Beat 各自 `ready` 后打开 `http://127.0.0.1:8000/health/ready/`，应该返回 `{"web":"ok","pg":"ok"}`。在前端仓库启动 npm 后，普通用户从同源的 `/app/register` 注册。新库只含迁移和全国产品目录，实际观测由有来源和权限的采集或导入提供。

**日常使用**　在同一虚拟环境执行 `python main.py`。按 Ctrl+C 退出，再执行同一命令重启。系统检查配置、库和队列身份、迁移状态、HTTP 就绪和服务心跳。调度器同时持有受保护的文件锁和 PG advisory lock。独立调试可执行 `python main.py web`、`worker`、`beat` 或 `check`，开发 HTTP 服务使用 `python main.py web --dev`。停止自建基础设施用 `./deploy --native stop db redis`，下次用原启动命令恢复。

### 配置与已有服务

`scripts/configure.py` 只创建新的私有目录。默认 `.runtime/compose.env` 用于本机 Compose，`.runtime/backend.env` 用于应用。默认 PG、Redis、Web 和容器页面端口依次为 `55432`、`56379`、`8000`、`8080`。首次创建可指定 `--pg-port`、`--redis-port`、`--web-port`、`--frontend-port` 和 `--directory`。自选目录须配套 `./deploy --directory /绝对路径 …` 与 `AQ_HOST_CONFIG=/绝对路径/backend.env`。配置文件限属主读写，目录限属主访问。`COOKIE_SECURE=0` 对应回环 HTTP，本项目交付配置服务于本机。模板和项目入口列出了允许的变量。[环境模板](.env.example)

**已有 PG/Redis 或无 Docker 的主机**可使用同一原生入口。为应用分配专属 PG 数据库、无超级权限且拥有该库的应用角色、独立的 Redis 实例和密码。连接支持带认证的专属回环非默认 TCP 端口，或私有目录内的 Unix socket。远端服务可通过运维方提供的受保护回环转发连接，仍需匹配登记的实例。PG 允许部署所需扩展和迁移。Redis 使用 DB 0，独立实例启用持久化。Unix socket 模式要求 Redis 关闭 TCP，socket 属本账号且模式为 `0700`。

1. 运行 `python scripts/configure.py`，按实际端点编辑 `backend.env`，或拷贝 `.env.example` 至私有目录，补上随机值并设为 `0600`。`POSTGRES_PASSWORD` 属于业务角色，`DJANGO_SECRET_KEY` 至少 32 字符，Redis URL 使用 URL 安全的独立密码。原生入口也保留 `--env-file` 及用户级 XDG 配置入口。
2. 请锁的保管账号在私有实例的 `custody` 目录创建一个空的 `beat.lock`，文件 `0444`、目录 `0755`，两者属保管账号。此文件在 ext4/xfs/btrfs 上长期保留。初次配置 PG 时，用应用实际所在主机的 `cat /proc/sys/kernel/random/boot_id` 和 `stat -Lc '%d:%i:%u' /绝对路径/custody/beat.lock` 拼成 `boot_id:设备:inode:属主`。
3. PG 管理员在已确认的专属业务库设置数据库参数 `airquality.s07_instance` 为 `AQ_INSTANCE_ID`，`airquality.beat_lock` 为上述身份，`airquality.beat_mode` 为 `host`。可在 `psql` 会话设置 `db`、`instance`、`lock` 变量后执行下列 SQL。配置专属 Redis 后执行 `python main.py init`，再创建账号和日常启动。初始化仅认领全空 Redis 实例或已有匹配标记的实例。

```sql
ALTER DATABASE :"db" SET airquality.s07_instance TO :'instance';
ALTER DATABASE :"db" SET airquality.beat_lock TO :'lock';
ALTER DATABASE :"db" SET airquality.beat_mode TO 'host';
```

本机附带的 PG 容器在首次创建专属卷时完成这些登记。PG、Redis 分别使用标有实例身份的 `pgdata` 和 `redisdata` 卷，Redis 使用 AOF。`./deploy` 固定配置所属的项目并校验卷归属。请一起保管数据卷、私有配置和原始调度锁。

## 完整容器部署

把同版本前端仓库放在 `../air-quality-frontend`。若位置不同，在 `compose.env` 设置 `AQ_FRONTEND_DIR`。在一个**新的实例**先执行 `python scripts/configure.py`，然后运行：

```sh
./deploy up -d --wait db redis
./deploy build web frontend
./deploy run --rm --no-deps setup
./deploy admin
./deploy up -d --wait
./deploy ps
```

访问 `http://127.0.0.1:8080/`。Nginx 提供 Vue 正式构建并将 API、Admin、静态文件和健康检查按原 Host 转给 Gunicorn。Web 只连接内部网络。Web、Worker、Beat 使用同一后端镜像的三个角色，便于限定 Worker 的出口、维持唯一调度器并分别重启。容器内 Worker 的历史输入使用私有 tmpfs。

`./deploy stop` 停止同一安装，`./deploy up -d --wait` 使用原卷恢复。切换运行模式前先退出当前实例的原生进程或停止相应应用容器。选用 `--native` 时只启动 `db redis`，前后端进程在宿主运行。在线采集需配置专用固定出口和合法的作业，详见[采集手册](docs/operations/CNEMC.md)。

## 业务与演示路线

- 普通账号登录后，从全国总览的一次 L 发布进入城市，查看城市实测 C、官方趋势 T 和站点 S。 L 污染物等级、C 浓度、地方日报 D、同源历史 H 各有独立口径。
- 在「数据查询」按来源、城市或站点、时段检索。在「分析工作台」进行条件相容的统计或双站对比，将获准查询保存至「我的空间」，按权限生成和下载导出件。
- 管理员按权限进入「采集任务」「数据质量」和「系统运行」，沿 Job → Window → Run → Batch → 事件回执查看一次作业。真实来源、明确缺测、来源暂停和 F 演示在界面分别标记。空库下可演示登录、权限、空态与组件健康。已有历史数据时再演示实测统计。

## 工程与验证

| 位置 | 职责 |
| --- | --- |
| `main.py`、`backend/config/` | 原生进程监督、就绪检查、Django 配置与受控调度 |
| `backend/accounts/` | Session/CSRF、授权、个人空间和管理操作 |
| `backend/collection/` | 来源适配、任务窗、限频、租约与恢复 |
| `backend/observations/`、`backend/samples/` | 数据目录、修订、质量、查询分析、独立 F 域 |
| `docker/`、`compose*.yaml`、`deploy` | 专属基础设施、角色部署、在线出口及恢复 |
| `scripts/`、`tests/` | 配置、维护、隔离测试驱动和回归用例 |
| `docs/` | 系统设计、业务口径、API 契约和数据出处 |

```sh
python main.py check
uv run --locked ruff check backend scripts tests deploy main.py
uv run --locked mypy
.venv/bin/python -B scripts/verify_s06.py pytest
```

最后一条在独立 Linux 网络命名空间和一次性 PG 集群运行，可在 `pytest` 后追加测试路径。需要 Docker、本机 `bwrap`、锁定的 `.venv` 和可用的 PG 基础镜像。使用本地代码阅读 [REST 接入说明](docs/api/v1.md)、[OpenAPI JSON](docs/api/openapi.v1.json)、[系统设计](docs/SYSTEM_DESIGN.md)和[采集数据规则](docs/COLLECTION.md)。

## 常见问题与来源

- **端口占用、403 或登录后掉线**　检查 `WEB_PORT`、前端 `AQ_API_PORT`、`DJANGO_ALLOWED_HOSTS`、`COOKIE_SECURE` 和浏览器地址。通过前端同源地址获取 CSRF 后登录。代理和 PG 等继承环境可能被原生入口拒绝，请在干净终端按明确的错误码排查。
- **数据库不健康或迁移待执行**　确认项目、原卷、应用角色及实例登记。新卷第一次初始化中断时查看 `./deploy logs db`。保留已有卷，由管理员核对角色、库属主与实例登记。完成登记后显式运行 `init` 或 `setup`。启动入口不会重置数据库。
- **Beat 拒绝启动**　检查是否有另一发布者，保留原锁文件。内核重启会改变 boot ID。先停止本实例应用、核对旧发布者和在途任务，再执行 `./deploy exec -T db sh /install/renew-lock.sh`，重新启动。使用独立 PG 时由该库管理员使用同一脚本和原锁，提供 `AQ_BEAT_LOCK_FILE`、`AQ_INSTANCE_ID`、`POSTGRES_DB`、`POSTGRES_USER` 及受控 PG 连接。恢复只接受原设备、inode 和属主。
- **导入 H**　正式 UCI 输入经来源核验后由维护 CLI 暂存，交给 Worker 处理。原生导入另需在实例根下为 `S02_STAGE_DIR` 挂独立的 `rw,nosuid,nodev,noexec`、32 MiB、运行账号独占 `0700` 的 tmpfs。已有待处理输入时保持同一存储代次。
- **数据边界**　CNEMC 取决于来源发布时间、可用性及实际覆盖，历史缺口保留原状。深圳日报、UCI 与 CNEMC 分来源展示。地图使用带出处的坐标和 Natural Earth 地形，仅供本地研究展示。详见[城市定位出处](backend/observations/data/city_places_2026_12_04.json)、[地形资料](docs/sources/RELIEF.md)、[UCI 许可](docs/sources/UCI.md)和[深圳地方日报](docs/sources/SHENZHEN.md)。
