# 城市空气质量平台 · 后端

Django 提供同源观测、研究和治理 API。安装者需要一个专属 PostgreSQL 数据库和一套专属 Redis；它们可以是已有服务，不需要项目代为安装。首次运行不会导入演示观测，也不会启动 Docker。

## Windows 快速开始：已有服务，无需 Docker 或 WSL

在 Windows PowerShell 中打开本仓库。准备 Windows x64 Python 3.13、uv、PostgreSQL 16（含 `btree_gist` 扩展文件）和兼容 Redis 7 的服务；前端另需 Node.js 24。真实原生验证使用 Windows 11 build 26300、CPython 3.13.11、PostgreSQL 16.16、Memurai 4.1.2（Redis API 7.2.5）。这是实测组合，不是对所有兼容服务器或版本的保证。

**1. 分配资源。** 请管理员在已有 PostgreSQL 服务上创建普通登录角色和由它拥有的专属空库。下面是 `psql` **交互会话中的示例**，不是日常启动脚本；替换为你选定的名称。`\password` 交互输入密码，不把密码写进 SQL 或命令历史。

```sql
CREATE ROLE air_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
\password air_app
CREATE DATABASE air_quality OWNER air_app TEMPLATE template0;
```

角色不得属于其他角色。Redis 需单独分配**整个实例**，开启认证和持久化（建议 AOF）、禁用键淘汰，为任务和登记留足容量。DB 0 或前缀不是共享 Redis 的隔离手段。ACL 账号须能执行真实队列、握手、Lua 和 `INFO`；调度使用 Redis 7 `redis.acl_check_cmd` 在入队前核对队列 `LPUSH` 和去重记录 `HSET` 的权限；首次认领会核对所有逻辑库为空。不要用真实业务库或队列尝试安装。

**2. 首次配置、初始化和创建管理员：**

```powershell
uv sync --locked
.\.venv\Scripts\Activate.ps1
python scripts/configure.py --existing
notepad .runtime\backend.env
python main.py init --claim-empty
python main.py admin
python main.py check
```

`--existing` 私下询问已分配的 PG 和 Redis 密码，不会重设服务端密码。编辑器里核对数据库、账号和两端地址后，才执行 `--claim-empty`。可在生成时传 `--pg-host localhost --pg-port 5432 --pg-database air_quality --pg-user air_app --redis-host localhost --redis-port 6379`。已有文件只保留，不覆盖；修改它后重启。PowerShell 不能执行激活脚本时，将下文的 `python` 换为 `.\.venv\Scripts\python.exe`，无需改变系统执行策略。

**3. 日常启动、停止和重启：**

```powershell
python main.py
```

等 `ready web`、`ready worker`、`ready beat` 三项齐全。默认 `http://127.0.0.1:8000/health/ready/` 返回 `{"web":"ok","pg":"ok"}`，**只**代表 Web 和 PG。第二个 PowerShell 按[前端说明](../air-quality-frontend/README.md)执行 `npm ci`、`npm run dev`，从前端同源地址登录。按 **Ctrl+C** 停止本终端监督的进程，再执行同一命令重启。日常不迁移、不建用户、不清队列，也不关闭外部基础设施。

## 配置总览

[中文模板](.env.example)是完整的常用参数表。应用配置为 `.runtime/backend.env`；可用 `--env-file FILE` 或 `AQ_HOST_CONFIG` 指定。无项目配置时兼容既有用户级 XDG 路径。**受支持的进程环境变量 > 所选文件 > 默认值**；不加载仓库根 `.env`。值是 UTF-8 单行字面值，不作 shell 展开，不加引号。`#`、`$`、`@`、空格及反斜杠等密码字符不必转义。未用于应用启动的代理和 PG 客户端环境不传给服务。

| 用途 | 参数和边界 |
| --- | --- |
| PostgreSQL | `POSTGRES_HOST/PORT/DB/USER/PASSWORD`；默认 `127.0.0.1:5432`。远程用证书 DNS 名、`POSTGRES_SSLMODE=verify-full` 及必要的 `POSTGRES_SSLROOTCERT`。连接超时 1–30 秒。 |
| Redis | `REDIS_HOST/PORT/USERNAME/PASSWORD/DB`；默认 `127.0.0.1:6379`、DB `0`。远程须 `REDIS_TLS=1` 并验证主机名，可配 `REDIS_CA_CERT`。或只用 `CELERY_BROKER_URL`，删除模板中 Redis 连接字段，URL 用户名/密码作百分号编码；`REDIS_CONNECT_TIMEOUT` 两种方式均适用。 |
| Web/浏览器 | `WEB_HOST/PORT` 默认 `127.0.0.1:8000`，`WEB_THREADS` 1–32；端口范围 1–65535。`DJANGO_ALLOWED_HOSTS` 填实际浏览器主机名；必要时 `DJANGO_CSRF_TRUSTED_ORIGINS` 填精确的浏览器源。HTTP 回环用 `COOKIE_SECURE=0`，HTTPS 入口用 `1`。不要对不受信网络开放开发服务器。 |
| 目录及模式 | `configure.py --directory "绝对路径"` 可选私有目录；启动时指定该目录的 `backend.env`。支持本地固定卷上的中文、空格路径；不用网络盘、重解析点或共享目录。Windows 校验 ACL；Linux 目录 `0700`、私有文件 `0600`。`AQ_HOST_ROOT` 默认配置所在目录；`AQ_STATIC_ROOT` 只可为其下独立静态子目录。原生强制 `CNEMC_MODE=off`，业务 Worker 单槽。 |

不使用生成器也可以：用你的 Windows Python 3.13 在**尚不存在**的位置执行 `python -c "from pathlib import Path; Path('.runtime').mkdir(mode=0o700)"` 建私有目录，`Copy-Item .env.example .runtime\backend.env`，按模板填专属端点、账号密码以及随机 `DJANGO_SECRET_KEY`（至少 32 字符）。Linux 使用所有者独占的目录和文件。生成器默认不带 `--existing` 时为**新的**基础设施生成秘密；`--compose` 额外创建容器专用的 `compose.env`，不复制应用凭据。保管整个私有目录（尤其 `instance.id`、Windows `history.volume`）及两端的备份，不手填锁身份。

## Linux / WSL2 原生运行

在后端目录执行 `uv sync --locked`、`. .venv/bin/activate`，再依次执行 `python scripts/configure.py --existing`、`python main.py init --claim-empty`、`python main.py admin`、`python main.py`；Ctrl+C 停止。只在首次初始化或显式迁移时用 `init`。原生可连接回环、验证 TLS 的网络服务，或受检私有目录下的 PG/Redis Unix socket。Windows 使用 Waitress，Linux/容器使用 Gunicorn；任务、PG 模型和 Beat 调度表相同。Windows Celery 5.7.0 使用真实 `solo` Worker，不是 eager；[Celery 官方 FAQ](https://docs.celeryq.dev/en/stable/faq.html#does-celery-support-windows)不承诺 Windows 支持，升级 Python/Celery/Kombu 后须重跑投递、恢复和停机验证。

## 完整容器部署

仅主动选用容器时才需 Docker Engine（isolated bridge）、Compose profiles 和 Linux 容器。本仓的 `deploy` 是 Python 入口；PowerShell 执行 `python deploy`，Linux 也可执行 `./deploy`。同版本前端默认在 `../air-quality-frontend`，或在 `compose.env` 填 `AQ_FRONTEND_DIR`。以下命令使用**新实例**：

```powershell
python scripts/configure.py --compose
python deploy up -d --wait db redis
python deploy build web frontend
python deploy run --rm --no-deps setup
python deploy admin
python deploy up -d --wait
python deploy ps
```

默认只发布回环 `http://127.0.0.1:8080/`（`compose.env` 的 `FRONTEND_PORT`）。Nginx 与 Django 两类应用镜像；Web/Worker/Beat/初始化复用 Django 镜像。`python deploy stop` 停止、`python deploy up -d --wait` 保留数据恢复。不要把 `down -v` 当成停止命令。

| 需要的拓扑 | 如何选择 |
| --- | --- |
| 原生应用，两项基础设施任选 | 两项都已有时不用 Compose。仅需内置 Redis：`compose.env` 设 `EXTERNAL_POSTGRES=host.docker.internal`，执行 `python deploy --native up -d --wait redis`；仅需内置 PG 则设 `EXTERNAL_REDIS=host.docker.internal` 并只启动 `db`。两项都要时不设两个外置字段，执行 `python deploy --native up -d --wait db redis`。应用统一使用 `backend.env` 中自己实际可达的地址/端口；内置服务只映射回环。 |
| 应用容器 + 外部 PG 和/或 Redis | 逐项在 `compose.env` 设 `EXTERNAL_POSTGRES`、`EXTERNAL_REDIS`：同宿主用 `host.docker.internal`；网络服务填固定目标 IP，并在 `backend.env` 填证书 DNS 名和验证 TLS 的参数。宿主服务须实际可从 Docker host-gateway 到达；容器内 `localhost` 不是宿主。先 `python deploy up -d --wait infra-link`，有内置项则在此命令再加 `db` 或 `redis`；再执行上例 build、setup、admin、up。只允许固定目标和端口，普通 Worker 无通用出口。 |
| 授权的在线采集 | 仅限**专属、内置双基础设施**的 `python deploy --online …` 实例。每一步用相同模式；`compose.env` 中显式 `CNEMC_MODE=periodic` 才启用周期模式。受限 Worker 取代普通 Worker，经固定 TLS 网关；部署不授予来源、预算或 Job 权限。见[登记与采集边界](docs/BACKEND_DESIGN.md#作业窗口与投递)。 |

同一实例换拓扑前，等在途作业完成，停本实例原生应用，再用**旧模式、同一目录**执行 `python deploy [旧模式参数] down --remove-orphans`，不加 `-v`；新模式串行启动。不要更换原卷、私有目录或连接到其他项目的服务。

## 诊断与恢复

- `python main.py check` 核对配置、库、队列及迁移；可单独启动 `web`、`worker`、`beat`，`web --dev` 使用 Django 开发服务器。错误端点/密码先检查提示所列服务、监听端口、认证/TLS；勿公开私有文件。端口占用请选择其他端口或由服务所有者处理。403/丢会话时核对前端浏览器源、Allowed Hosts、Cookie 与当前 CSRF。
- 新安装误选非空库或非空/错 Redis 会拒绝，不会清理。迁移与业务使用的每个新 PG 连接也核验配对；若地址切换至另一套同名库，修复端点，不应重新认领。原始正确配对成功后，停 Beat 再 `python main.py init` 可显式重跑所需迁移。若首次登记中断，用**原目录和两端原实例**重试 `init --claim-empty`；仅当新库登记未完成、同一原端点的空 Redis 已重启，才在确认目标后执行 `python main.py init --claim-empty --recover-pending`。已经运行过的实例不能用此入口换队列。
- **v1.0.1 离线升级：** 先备份并停旧 Web/Worker/Beat，保留原配置、数据库、Redis 标记和数据卷。原生执行 `python main.py upgrade-v101`；容器在原基础设施就绪后执行 `python deploy run --rm --no-deps setup python -m config.instance_setup upgrade-v101`。交互提供一次性 PG 管理员，不写配置。两端旧身份核验、旧会话退出后才废止旧 Beat；随后对原实例执行显式 `init --claim-empty` 或 `setup`。遇错先核对身份，不清空、不重绑。
- Beat 冲突时检查在任发布者，不删文件、不重置代次。宿主重启不需登记 boot ID。显式 `web` 在已登记队列暂时下线时仍可提供 PG 读取，不代表异步可用。认证与身份错误不会降级；真实任务连接每次重连也要验证队列配对。完整启动要求队列可用。正常 Windows 停止先等待 Worker 完成在途任务；超时或强杀后按原实例重启，由消息确认、业务租约和对账恢复，并非所有失败都能立刻重投。
- H 仅接收获准的官方本地 UCI ZIP。`python main.py stage-history --actor 用户名 --archive "绝对路径"` 返回暂存 ID，后续仍须按权限通过 API 提交。Windows Worker须在线，原文在其容量受限的易失内存中；进程退出后原字节不可恢复。应用不将原文写入普通文件、PG 或持久化 Redis；不承诺操作系统不分页。Linux 原生需独占的 `rw,nosuid,nodev,noexec`、32 MiB、`0700` tmpfs 配为 `S02_STAGE_DIR`；容器 Worker 已配置私有 tmpfs。
- [逻辑备份](scripts/r0810_local_backup.py)有适用范围，不是任意 PG 的完整备份。备份可能含账号口令哈希，不提交 Git，不在运行实例演练恢复。

## 定向验证

`uv run --locked ruff check backend scripts tests deploy main.py`、`uv run --locked mypy`。Linux/WSL 专属故障回归：`python scripts/verify_runtime_identity.py --pgbin /path/to/postgresql/bin` 启动并清理自己的 PG/Redis。若有 Docker、`bwrap` 和锁定 PG 镜像，`.venv/bin/python -B scripts/verify_s06.py pytest tests/test_s07_contract.py tests/test_release_readiness.py` 使用独立网络命名空间和一次性 PG。`python deploy config --services` 只显示当前模式的服务；`scripts/verify_cnemc_egress.py` 使用私有 DNS/TLS fixture，无真实来源访问。正式接口正本为 [OpenAPI](docs/api/openapi.v1.json)。

## 单仓获取共享知识

本仓可独立初始化和运行后端，完整容器前端构建另需匹配的前端仓库。公共知识在父目录独立维护；此后端 Git 交付仓库分发同一 Git 对象，而不是复制一套文档。在**新的空位置**执行 `git clone --branch "$KNOWLEDGE_TAG" --single-branch "$BACKEND_GIT" air-quality-workspace`，`KNOWLEDGE_TAG` 取交付的知识标签（如 `knowledge-v1.0.1`），`BACKEND_GIT` 指向含此标签的本地交付仓库或已发布的后端仓库。按标签克隆默认是 detached HEAD，适合只读查阅。若要恢复可维护的父目录，在该新检出中从这个已核对的快照建立本地分支：`git -C air-quality-workspace switch -c shared-knowledge`。继续较新版本的开发应先从交付仓的 `shared-knowledge` 引用取得相应提交，仅允许快进，不强制覆盖分叉。再把配套应用分别克隆到其下的 `air-quality-platform/`、`air-quality-frontend/`；无需改变现有检出。正式应用标签记录三个提交；[公共入口](../AGENTS.md)按任务导航，未发布时不要假定远端已有新标签。
