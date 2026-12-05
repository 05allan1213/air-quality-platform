# 本地使用指南｜从现有真实库存开始

**站点已经在运行时，直接打开 `http://127.0.0.1:8099/app/login`。** 使用自己的普通账号（可从 `/app/register` 注册）。登录后在全国地图选城 →「查看城市详情」→「城市监测站点」→ 站点详情；历史查询用 `/app/query`，统计用 `/app/analysis`。正式 SPA 和 API 同源，不必另开 Vite、使用演示账号或手工发采集请求。查询业务库存不消耗 CNEMC 的请求预算。

以下命令针对**本机已有实例**。正常业务所在项目是 `aq-s09-business`，库 `aq_s09_business`，卷 `aq-s09-business_pgdata`。不要对旁边的旧卷、`s06/s07` 测试项目或默认 Compose 项目照搬这些命令。

## 第一次打开终端

在现有 Docker 引擎的本机 Linux / WSL 终端运行；不要使用远程 Docker 上下文。保留仓外的 `compose.env`（0600）、`beat.lock`、已核实的 real 静态目录和本机镜像；不要打印或 `source` 私有配置。不要让其他项目的 `COMPOSE_*`、数据库或 `CNEMC_MODE` 环境变量覆盖此配置。

```sh
cd "$HOME/graduation-design/air-quality-platform"
AQ09="$HOME/.local/state/air-quality-s09"
s09() {
  docker compose -p aq-s09-business --env-file "$AQ09/compose.env" \
    -f compose.yaml -f compose.offline.yaml -f compose.cnemc.yaml -f compose.s09.yaml "$@"
}
# 只读 SQL：复用容器内本实例的非超级用户，无须复制密码。
dbro() {
  s09 exec -T db sh -c 'export PGOPTIONS="-c default_transaction_read_only=on -c statement_timeout=4000 -c lock_timeout=250 -c timezone=Asia/Shanghai"; exec psql -X -v ON_ERROR_STOP=1 -P pager=off -U "$APP_DB_USER" -d "$POSTGRES_DB" "$@"' sh "$@"
}
# 只启动本项目已存在且唯一的指定容器，不创建/重建、不改镜像或卷。
start09() {
  for svc in "$@"; do
    cid=$(s09 ps -aq "$svc") || return 1
    [ -n "$cid" ] && [ "$(printf '%s\n' "$cid" | wc -l)" -eq 1 ] || { echo "缺少或不止一个 $svc，停止" >&2; return 1; }
    running=$(docker inspect -f '{{.State.Running}}' "$cid") || return 1
    [ "$running" = true ] || docker start "$cid" || return 1
  done
}
s09 ps -a
docker volume inspect -f '{{.Name}} {{index .Labels "com.docker.compose.project"}}' aq-s09-business_pgdata
docker inspect -f '{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql/data"}}{{.Type}} {{.Name}} {{.RW}}{{end}}{{end}}' "$(s09 ps -aq db)"
```

卷应为 `aq-s09-business_pgdata aq-s09-business`；PG 挂载应为 `volume aq-s09-business_pgdata true`。不匹配就停在这里，不创建空库。正常常驻六项：`db redis cnemc-gateway web worker-cnemc beat`；`migrate` 是一次性容器，`Exited (0)` 正常。普通 `worker` 数量应为 0。**不要叠加历史 `witness-worker.yaml`。**

## 平时怎样启动、确认和停采

- **完整项目（原容器均保留）：** 若只停了应用、PG/Redis 仍是原代次，核对卷、Redis 登记和 Beat 锁仍匹配后，执行下面的启动顺序。若电脑或 Redis 重启过，先走[关机后恢复](#关机后恢复)。

```sh
start09 db redis cnemc-gateway
s09 ps -a                         # 三者健康；不要在 DB 未就绪时继续
start09 web
curl --noproxy '*' -fsS --max-time 5 http://127.0.0.1:8099/health/ready/
s09 exec -T web python -B backend/manage.py migrate --check   # 只检查，不应用迁移
# 仅当就绪为 {"web":"ok","pg":"ok"}、无待应用迁移、实例登记无误：
start09 worker-cnemc               # 不启动普通 worker
docker inspect -f '{{.State.StartedAt}}' "$(s09 ps -q worker-cnemc)"
dbro -c "SELECT observed_at,subscribed_queues FROM accounts_servicepulse WHERE component='worker';"
# 确认心跳来自本次启动，且含 s03.collection 后再执行下一行，无需等来源发布。
start09 beat                       # 最后启动唯一调度器；不手工补发上一窗
```

- **确认正常：** `s09 ps -a` 核数量；有诊断权限的账号从「我的空间」→ 管理工作区 →「系统运行」(`/app/manage/operations`) 看 Web/PG/Redis/Worker/Beat 五项及时间。就绪接口只证明 Web/PG。下面三条分别查模式、队列订阅/心跳和**实际自然写入**。心跳应新鲜，Worker 应订阅 `s03.collection`；不要仅凭容器 `Up` 或空队列判断成功。

```sh
s09 exec -T worker-cnemc sh -c 'printf "%s\n" "$CNEMC_MODE"'   # periodic
dbro -c 'SELECT component, observed_at, now()-observed_at AS age, subscribed_queues, consumed_at, queue FROM accounts_servicepulse ORDER BY component;'
dbro -c "SELECT endpoint,job_id,window_id,batch_id,attempt,result,finished_at FROM collection_run WHERE reason='scheduled' AND batch_id IS NOT NULL AND status='finished' ORDER BY finished_at DESC LIMIT 10;"
```

- **看计划和失败：** 有对应管理权限的账号进入 `/app/manage/collection`，看任务、任务的周期预览、业务窗口和运行详情。需要排错时先看原 Run/Window/Batch、失败原因与后继 attempt；`finished/partial` 有时是已接受的批次含缺测，并非请求完全失败。普通账号不应访问管理页。命令行等价入口：

```sh
dbro -c 'SELECT j.id,p.code,j.plan_state,j.enabled,j.cadence_seconds,j.next_due_at FROM collection_job j JOIN observations_product p ON p.id=j.product_id WHERE NOT j.disposed ORDER BY j.id;'
dbro -c "SELECT id,job_id,window_id,endpoint,reason,attempt,status,result,error_code,next_retry_at FROM collection_run WHERE status IN ('failed','expired') OR error_code<>'' ORDER BY created_at DESC LIMIT 20;"
```

  签收时的正常排期（北京）：A03 北京 C 每小时 `:30`、A01 全国 L `:40`、A07 全国 S `:49`，A05 北京 T 每 6 小时 `:24`，A02 全国 D 每日 `13:15`；以实际 `next_due_at` 为准。`enabled=true` 但无时钟不等于周期任务。单个计划可在管理界面暂停/恢复，不需关数据库。**不要看到失败便重复提交**，先查原账本。

- **停全部正常采集但保留查询：** 自己计划停机时，先查下次到期，在有余量的时段 `s09 stop beat` 阻止新调度；让现有 Worker 处理已投递任务。再执行以下守卫。各计数须均为 0，且没有其他人在导入/发任务，才 `s09 stop worker-cnemc`。有在途或不明回执时不要强杀、清队列或手动重投。Web、PG、Redis、网关保持原样。恢复时 `start09 worker-cnemc`，就绪后 `start09 beat`；不改原计划。

```sh
dbro -c "SELECT (SELECT count(*) FROM collection_run WHERE status IN ('pending','running') OR next_retry_at IS NOT NULL OR occupied_until>now()) AS runs, (SELECT count(*) FROM collection_workwindow WHERE owner IS NOT NULL) AS held_windows, (SELECT count(*) FROM observations_importattempt WHERE state IN ('pending','running')) AS imports, (SELECT count(*) FROM observations_stagedinput WHERE state<>'cleared') AS staged;"
for q in s01.fixture s02.history s03.collection; do s09 exec -T redis redis-cli LLEN "$q"; done
s09 exec -T redis redis-cli HLEN unacked
s09 exec -T redis redis-cli ZCARD unacked_index
```

## 查看真实数据库存

`/app/query` 可按产品、城市/站址、指标和时间查询原有观测，不要选择合成演示。地图用 L；城市七项用 C；站点用 S；官方近期 T、地方日 D 各自独立。「无城市观测」不表示没有站点观测。以下按正式来源/产品计数，包含明确缺测，排除退役键和候选修订；不是应到覆盖率：

```sh
dbro <<'SQL'
WITH n AS (
  SELECT k.product_id,count(*) AS rows FROM observations_cityobservation k
  JOIN observations_cityrevision v ON v.key_id=k.id
  WHERE NOT k.retired AND v.is_current AND NOT v.candidate GROUP BY k.product_id
  UNION ALL
  SELECT k.product_id,count(*) FROM observations_stationobservation k
  JOIN observations_stationrevision v ON v.key_id=k.id
  WHERE NOT k.retired AND v.is_current AND NOT v.candidate GROUP BY k.product_id
)
SELECT s.namespace,p.code,p.shape,coalesce(sum(n.rows),0) AS current_rows
FROM observations_product p JOIN observations_source s ON s.id=p.source_id
LEFT JOIN n ON n.product_id=p.id WHERE NOT p.synthetic
GROUP BY s.namespace,p.id,p.code,p.shape ORDER BY s.namespace,p.id;
SQL
```

若日后确实需要另一城市的 C/T：先用全国目录核实 CNEMC 城码、名称和身份期。具名管理者可按[现有 CNEMC 登记说明](../../operations/CNEMC.md)为**一个已识别城市**使用适用产品和 `city_code` 登记停用 Job，再按需配置或用模板预览、错峰启用。当前全源共用单并发、最短间隔 45 秒、滚动 3,600 秒最多 6 请求；既有计划、失败重试也占预算。预算不足不加排程，不能给每座城另算 6 次，不能沿用旧北京限时资料。不开启全国逐城轮询，也不把站点均值补作 C。

## 关机后恢复

此实例没有配置 Docker 自动重启策略；关机期间不会采集。**正常关机前**按上面先停 Beat、排空后停 Worker，再 `s09 stop web cnemc-gateway redis db`。保留容器、卷、镜像和私有配置。**开机后**先启动本机 Docker，重新定义 `s09/dbro/start09`，复核 PG 卷。现在只 `start09 db redis cnemc-gateway`，待健康；先不启动 Worker/Beat。

1. **核实例。** `dbro -Atc "SELECT current_database(),current_setting('airquality.s07_instance'),current_setting('airquality.beat_mode');"` 应为 `aq_s09_business|aq-s09-business|compose`。确认没有第二个 Compose/宿主 Beat，核上次未结束的 Run、PG 窗口及原回执。不要以重建 Job 或清理旧记录处理异常关机。
2. **核 Redis。** `s09 exec -T redis redis-cli --raw GET airquality:s07:instance` 应为 `aq-s09-business`。此 Redis 不持久化；**仅限上次本机 Redis 已退出、原项目新代次、DB 0 确认是空库**（`s09 exec -T redis redis-cli DBSIZE` 为 0），才可由机主执行 `s09 exec -T redis redis-cli SET airquality:s07:instance aq-s09-business NX`，再 GET 核对。不覆盖其他值，不清空非空库。身份不明就停在此步；PG 历史并未因此丢失。
3. **核 Beat 锁。** 在本机 Docker 引擎所在的 Linux 系统，用下列两行计算原文件身份、读取登记。两者相同不做写入。若**仅内核重启导致 boot ID 改变**，先核原文件路径/属主/设备号/inode、旧发布者确已退出且 PG 无占用锁，再由机主按下面的条件登记。若文件丢失、介质变了、存在不明发布者或身份对不上，不新造锁、不自动换代，见[实例与锁的恢复手册 §1、§4–5](../../operations/S07.md)。

```sh
newlock="$(cat /proc/sys/kernel/random/boot_id):$(stat -Lc '%d:%i:%u' "$AQ09/beat.lock")"
oldlock=$(dbro -Atc "SELECT current_setting('airquality.beat_lock');")
# 仅满足上述冷启动前提而且同一文件三元组不变时才执行；常规应用重启直接跳过。
if [ -n "$oldlock" ] && [ "$oldlock" != "$newlock" ] && [ "${oldlock#*:}" = "${newlock#*:}" ]; then
  s09 exec -T db sh -c 'exec psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v oldlock="$1" -v newlock="$2"' sh "$oldlock" "$newlock" <<'SQL'
SELECT format('ALTER DATABASE %I SET airquality.beat_lock TO %L',current_database(), :'newlock')
WHERE current_database()='aq_s09_business' AND current_setting('airquality.s07_instance')='aq-s09-business'
  AND current_setting('airquality.beat_mode')='compose' AND current_setting('airquality.beat_lock')=:'oldlock'
  AND NOT EXISTS (SELECT 1 FROM pg_locks WHERE locktype='advisory' AND classid=1095840852 AND objid=1 AND granted)
\gexec
SQL
fi
# 新 PG 会话须返回一致；否则不要启动 Beat。
[ "$(dbro -Atc "SELECT current_setting('airquality.beat_lock');")" = "$newlock" ] && echo 'Beat 锁登记一致'
```

4. **恢复服务。** 若宿主重启，先在**与本机 Docker 引擎同一网络命名空间**的终端用 `stat -Lc '%i' /proc/self/ns/net` 核对原 `compose.env` 的 `AQ_HOST_NETNS`。如该值已变，仅更新私有配置这一项并保留 0600；确认 Web 镜像仍为 `43d86a7f…`、挂载仍为对应 real 产物后，用 `s09 up -d --no-deps --no-build --pull never web` 使**已停的 Web** 读入新配置，不重建其他服务。登记全部相符后按上方 `start09 web` → 就绪/迁移检查 → `start09 worker-cnemc` → `start09 beat`，核新心跳、已知批次及实际账本。Worker 启动有原生到期工作核对；不承诺关机的每个历史小时均可补回。若容器而非仅进程缺失，`start09` 会拒绝；先核原项目、原卷、私有文件、当前引擎宿主网络命名空间 `AQ_HOST_NETNS` 和[冻结镜像/产物](RELEASE_HANDOFF.md)，不要拿另一台机器的空环境冒充恢复。

**保护历史数据：** 不执行 `down -v`、`docker volume rm`、带卷的 prune、`flush`、重新灌种或批量重采；不要删 `compose.env`、改 Django 密钥、覆盖 real 静态挂载或把真实数据卷带进测试。保卷启停不是灾备。旧受限北京批、混合 CNEMC 实库均不能照搬隔离 F/H/深圳 D 的备份还原流程；没有正式混合库存整库恢复的验证，不绕过备份器拒绝，不把私有库、原值或凭据打包发布。**本次只核对运行态与已有恢复证据，未对正常服务演练上述启停或换代。**
