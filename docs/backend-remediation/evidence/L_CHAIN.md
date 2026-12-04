# BG-003 A01 采集与分时接口验收

运行 `s07-b-7d795d35e4d4` **PASS**。自编 F 的 A01 在仅回环网络的命名空间中提供两个时次的 HTTP 200 包。登录操作者通过现行采集接口提交，两次均由专用 Redis / Celery Worker 消费并入库。独立 SQL 查得两个业务窗、两个 Run、两个 Batch、三个 Receipt 和三个当前可比城市小时观测。两个 Run 各投递一次。应用时钟与适配器的完成读时钟在沙箱内推进，源时刻由各响应包单独提供。数据日期使用 `Asia/Shanghai`，标准 `HJ633-2026` 来自本轮 F 合约声明。

最终的署名和账本守卫合入后再次执行 `s07-b-b58c568b7530`，仍有两个独立发布时次、三个 Receipt 和相同的逐槽对账结果。最终源码 `e5279e0b…c9499` 的 `s07-b-ec1e7e8bca59` 再次对出下表。下附 JSON 对应该次运行，包含当槽署名及资源清理结果。

普通登录会话请求 `GET /api/v1/overview/national/hourly/` 并校对返回字段、时区、许可口径和 SQL 汇总。`synthetic=true`，`method=platform_authorized_comparable_cities`。`process_local` 和 `display` 各以一条明确许可覆盖规范化字段、溯源、`overview_summary` 及 `national_hourly_share`。预期分母另取采集前登记的 F 名册。

| 源地方时刻 | 优良 / 实际可比 | 已披露应到城市 | HTTP 状态字段 | 覆盖 |
|---|---:|---:|---|---|
| 2026-12-04 13:00 UTC+08:00 | 1 / 2，50% | 2 | `ok` | `complete` |
| 2026-12-04 14:00 UTC+08:00 | 0 / 0，比率空 | 空 | `no_data` | `unknown` |
| 2026-12-04 15:00 UTC+08:00 | 1 / 1，100% | 2 | `ok` | `partial` |

定向脚本、隔离证据和响应均可复核。PostgreSQL 16.16、Redis 7.0.15、Worker 正常退出，残余容器、卷、网络及沙箱进程均为 0。首轮 `s07-b-548220615b43` 在登记许可时将假时钟应用到 PostgreSQL 的真实登记见证，被不可变触发器拒绝。复验在推进沙箱时钟前完成许可登记。真实 CNEMC L 的全国分时验收 **NOT RUN**，剩余条件见专项审计。 [脱敏收据](L_CHAIN.json) · [复验脚本](../../../scripts/r08_l_chain.py)

```sh
.venv/bin/python scripts/r08_l_chain.py
```
