# 城市空气质量平台 · 后端

Django 提供同源观测、研究和治理 API，PostgreSQL 保存证据，专属 Redis、Worker 和唯一 Beat 负责异步作业。以下均从后端仓库根执行；不用共享或已有业务库做安装测试。

## 原生运行

以下命令从本仓库根执行。验证环境为 Linux/WSL2、Python 3.13.18、uv 0.13.6、PostgreSQL 16 和 Redis 7。使用 ext4、xfs 或 btrfs 保存私有实例和调度锁。首次安装需要锁文件所列的软件包或可用缓存。提供基础设施的 Compose 路径要求本机 Docker 支持 isolated bridge 与 Compose profiles；本地验证组合为 Engine 29.10、Compose 5.8。

```sh
uv sync --locked
. .venv/bin/activate
python scripts/configure.py
./deploy --native up -d --wait
python main.py init
python main.py admin       # 按提示创建本实例的首个管理员
python main.py
```

看到 Web、Worker、Beat 各自 `ready` 后打开 `http://127.0.0.1:8000/health/ready/`，应该返回 `{"web":"ok","pg":"ok"}`。在前端仓库启动 npm 后，普通用户从同源的 `/app/register` 注册。新库只含迁移和全国产品目录，实际观测由有来源和权限的采集或导入提供。

**日常使用**　在同一虚拟环境执行 `python main.py`。按 Ctrl+C 退出，再执行同一命令重启。系统检查配置、库和队列身份、迁移状态、HTTP 就绪和服务心跳。调度器同时持有受保护的文件锁和 PG advisory lock。独立调试可执行 `python main.py web`、`worker`、`beat` 或 `check`，开发 HTTP 服务使用 `python main.py web --dev`。停止自建基础设施用 `./deploy --native stop db redis`，下次用原启动命令恢复。

### 配置与已有服务

`scripts/configure.py` 只创建新的私有目录。默认 `.runtime/compose.env` 用于本机 Compose，`.runtime/backend.env` 用于应用。默认 PG、Redis、Web 和容器页面端口依次为 `55432`、`56379`、`8000`、`8080`。首次创建可指定 `--pg-port`、`--redis-port`、`--web-port`、`--frontend-port` 和 `--directory`。自选目录须配套 `./deploy --directory /绝对路径 …` 与 `AQ_HOST_CONFIG=/绝对路径/backend.env`。配置文件限属主读写，目录限属主访问。`COOKIE_SECURE=0` 对应回环 HTTP，本项目交付配置服务于本机。另见[环境模板](.env.example)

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

访问 `http://127.0.0.1:8080/`。只有 Nginx 发布回环端口；Web、PG、Redis 不发布端口。健康探针分别检查 DB 登记、认证的 Redis、Web/PG、当前 Worker/Beat 代次和经前端代理的就绪。`./deploy stop` 停止同一安装，`./deploy up -d --wait` 使用原容器/卷恢复。

### 运行模式、在线采集与切换

| 入口 | 默认常驻进程 | 网络边界 |
| --- | --- | --- |
| `./deploy --native` | 仅 db、redis；宿主另行运行 `python main.py` 与前端 npm | 额外覆盖只给两项基础设施增加回环映射与 `host_access`；不向局域网发布 |
| `./deploy` | frontend、web、worker、beat、db、redis | 常规 Worker 仅内部网络；采集模式强制 off |
| `./deploy --online` | 同一 Web/Beat/基础设施，`worker-cnemc` **取代**普通 Worker，另有固定网关 | Worker 只有隔离内网及到网关的内部连接，无外部 DNS/默认出口；仅网关有上行网络，限固定源、端口与 TLS 主机名，无主机发布端口 |

在线采集请使用**另行配置、经授权的专属新实例**。按完整容器的初始化顺序，在每条 `./deploy` 后加 `--online`（自选目录同时给 `--directory`）。仅在该实例私有 `compose.env` 设置 `CNEMC_MODE=periodic`；不设仍为 off。按[登记与采集边界](docs/BACKEND_DESIGN.md#作业窗口与投递)审核来源、范围与预算；`./deploy --online exec worker-cnemc python backend/manage.py cnemc_register --help` 查看登记入口。启动受限拓扑不等于授予资格或启用某个 Job。默认与原生模式不消费这个线上开关。

**同实例换拓扑或从未带模式标签的旧版本升级：** 确认在途任务已妥善结束，先退出本实例的宿主进程，再用**旧模式、同一私有目录**执行 `./deploy [旧模式参数] down --remove-orphans`（例如 `./deploy --native down --remove-orphans`）。这会移除容器与网络而保留卷；**不要加 `-v`，不要更换原锁或私有配置**。再以新模式启动。`stop` 或 `restart` 不是切换拓扑；入口检测到旧模式容器会拒绝混跑。同一实例的模式切换必须串行执行：启动前的标签检查不是并发部署锁。不要对其他安装执行这些命令。

## 诊断与恢复

- 403 或会话丢失：核对同源地址、`DJANGO_ALLOWED_HOSTS`、`COOKIE_SECURE` 与 Vite 的 `AQ_API_PORT`；先取当期 CSRF。原生入口会拒绝不安全的继承环境，按错误码检查，不导出整份私有配置。
- DB 不健康或迁移未就绪：核对实例、角色、原卷和登记；用同模式 `./deploy logs db` 排查，显式 `init`/`setup` 后重新启动。Redis AOF、PG 卷、私有文件和原锁一起保管。不要用删除卷或重新认领其他队列来恢复。
- Beat 拒绝：检查是否已存在发布者。宿主重启更改 boot ID 时，停止本实例应用、核对在途任务，再 `./deploy exec -T db sh /install/renew-lock.sh` 登记原锁；独立 PG 由管理员按[恢复脚本](docker/renew-lock.sh)提供受控 PG 连接与同一锁。不接受替换设备/inode/属主的锁。
- H 导入：仅允许经核验的来源文件；原生模式另需在实例根为 `S02_STAGE_DIR` 挂独立 `rw,nosuid,nodev,noexec`、32 MiB、运行账号独占 `0700` 的 tmpfs。已有待处理输入时保留同一存储代次；容器 Worker 已有私有 tmpfs。
- 逻辑备份与离线恢复演练的适用域、排除表及私密性见[维护工具](scripts/r0810_local_backup.py)。它不是任意 PG 的完整备份；需私有输入、单独校验摘要与隔离目标，包可能含账号口令哈希。不要把它提交 Git 或对在线实例试恢复。

## 定向验证

```sh
python main.py check
uv run --locked ruff check backend scripts tests deploy main.py
uv run --locked mypy
.venv/bin/python -B scripts/verify_s06.py pytest tests/test_s07_contract.py tests/test_release_readiness.py
```

最后一条使用一次性 PG 集群与 Linux 网络命名空间，需要本机 Docker、`bwrap`、锁定的虚拟环境和可用的 PG 镜像。`./deploy config --services` 查看选中模式，勿公开完整 `config`（包含私有值）。`scripts/verify_cnemc_egress.py` 只以本地 DNS/TLS fixture 核对网关，不需真实来源。正式接口正本为 [OpenAPI](docs/api/openapi.v1.json)。

## 单仓获取共享知识

本仓可独立初始化和运行后端，完整容器前端构建另需匹配的前端仓库。公共知识在父目录独立维护；此后端 Git 交付仓库分发同一 Git 对象，而不是复制一套文档。在**新的空位置**执行 `git clone --branch knowledge-v1.0.1 --single-branch "$BACKEND_GIT" air-quality-workspace`，`BACKEND_GIT` 指向含此标签的本地交付仓库或已发布的后端仓库。按标签克隆默认是 detached HEAD，适合只读查阅。若要恢复可维护的父目录，在该新检出中从这个已核对的快照建立本地分支：`git -C air-quality-workspace switch -c shared-knowledge`。继续较新版本的开发应先从交付仓的 `shared-knowledge` 引用取得相应提交，仅允许快进，不强制覆盖分叉。再把配套应用分别克隆到其下的 `air-quality-platform/`、`air-quality-frontend/`；无需改变现有检出。应用 `v1.0.1` 标签记录三个提交；[公共入口](../AGENTS.md)按任务导航，未发布时不要假定远端已有新标签。
