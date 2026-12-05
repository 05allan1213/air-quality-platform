# 09.4 历史导入命令与 Worker 分发

对照[管理命令和任务反向清单](admin-cli-tasks.md)。本专项区分正式 UCI 留存收据、一次性 PostgreSQL/Redis/Worker 演练和未覆盖项；不重投任何正式 Attempt。

| 编号 | 结论 | 证据及范围 |
|---|---|---|
| CLI-07 `s02_register_uci` | **PASS（命令）** | 隔离库中，无目录管理权限的账号被拒绝，目录仍空；具名操作者两次执行得到同一 H Product，核对固定来源版本和两个站址，未建 Batch。正式 Product 4 的登记另有[原收据](../03_DATA_VERIFICATION.md#093-h-01-正式历史产品导入pass限库存)。 |
| CLI-08 `s02_stage_uci` | **PASS（正式历史收据、隔离拒绝）** | 正式收据记录 UCI 501 官方内包从 stdin 通过命令写入 Worker 私有 tmpfs。同一命令在本次隔离收到无效替身时退出 1，报 `archive_fingerprint_mismatch`，暂存记为 `cleared`，无残留文件、无 Attempt。**NOT RUN**：本轮未配置 `S02_UCI_ZIP`，没有重新核 ZIP 原字节或执行正向暂存。 |
| CLI-09 `s02_redeliver` | **PASS（命令、实际 Broker 重投）** | 隔离库准备一条指向无效替身的 `ready` 暂存，正常认证 API 提交得到 202。Worker 尚未启动时，从任务自有 Redis 取走首个信封模拟投递丢失；命令输出原 UUID 与 `sent`。重投队列有且仅有一个消息，任务名、Celery task ID、唯一参数均与初次相同，数据库仍只有原 Attempt。待 Worker 拒绝后再次运行命令，只回显原终态 `rejected`，不新排消息。**NOT RUN**：有效原包重投后成功入库；未在正式库重投。 |
| TASK-03 `observations.import_history` | **PASS（正式首次消费；隔离重投消费及拒绝）** | 正式 Attempt `03aa6a0a-e181-423f-b4d4-82343db088fa` 一次投递、12.34 秒后成功，Batch 2 对账 1,152 条首次回执（1,130 有效、22 缺测），暂存清除；曾出现的状态读取 503 已由同一 Attempt 的 200 `succeeded` 收据覆盖，未重投。隔离重投 Attempt `0f2f33b6-7209-4c33-8a05-43f3f185d9a1` 由实际 Celery Worker 消费一次：拒绝无效替身并清理暂存，认证状态接口返回 200 `rejected`，零 Batch、零 Receipt。本次没有替换 Worker 的指纹校验。 |
| TASK-06 `samples.process_fixture` | **PASS（独立 Worker 消费）** | 隔离普通账号 POST 403，获权账号 POST 202；`FixtureRun` `268c2f38-0ba3-4ca4-97e7-adaee22ab4a0` 经真实 fixture 队列进入 `succeeded`。认证旧查询读到恰好一条 `synthetic=true` 观测。不是 `collection.execute_run` 或正式采集；也与既有 `s07-b-0a7c59c4a811/V12/admin.json` 的结果一致。 |

**本轮收据：** `tmp/s06-evidence/s06-6b8cc798f936/V01/cli-worker-closures.json`，状态 `PASS`，只读源码快照 SHA-256 `d4a3800f08d0a3cb061a1a94522e0a7c175a309d4c20ac36eebee9ea2a7b1120`。隔离仅有回环网络；PostgreSQL 和 Redis 为任务专用 Unix socket，暂存为私有 tmpfs。消费队列为该运行专属的 `.history` 和 `.fixture`，分别对应标准配置的 `s02.history` 与 `s01.fixture`。Worker、Web、Redis 和 PG 均已回收，剩余子进程和容器均为零。未连接正式库、读取私人数据或下载／复制 UCI 正式包。

后端仓库根执行下列命令可复现**隔离**验收；不需要正式 ZIP：

```sh
env -i HOME="$HOME" PATH="$PATH" LANG=C .venv/bin/python -B scripts/s09_cli_worker_closures.py
```
