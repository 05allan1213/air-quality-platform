# CNEMC 小时采集与 S04 交接

**08.10 当前运行说明**　A01、A03、A04、A05、A07 登记均使用 `products[].source_reference: {dataset, version}`。程序按产品及端点匹配[全国来源资料](../../backend/observations/data/cnemc_a01_sources.json)或[城站来源资料](../../backend/observations/data/cnemc_sources.json)，不接受清单自行填写适用范围。迁移旧清单时移除 `grants`、`validation_allocation` 和 `validation_terms_version`，操作者需 `manage_collection`，执行者需 `run_collection`。登记固定 Run 和 Batch 的来源版本，新资料不追溯到历史批。当前正式 A03/A04/A05/A07 未发现覆盖其持续采集、留存和展示的适用资料，实源不能登记；A10 的 `backfill_policy` 也不可登记。A01 有自己的范围限制，见 [08.10 验证](../backend-remediation/08.10/VERIFICATION.md)。

真实采集使用固定 HTTPS、全源滚动预算、并发上限、暂停及退避。[采集方案](../backend-remediation/08.10/03_CNEMC_COLLECTION_PLAN.md)

登记和运行都使用已有 Django 应用、Celery 采集队列和 PostgreSQL。`CNEMC_MODE` 默认为 `off`；只有在核实来源范围并使用独立 Compose 项目、专用 Worker 和出口网关时，才在 `compose.yaml` 与 `compose.cnemc.yaml` 的组合中显式设为 `periodic`。运行开关不替代资料核验。`limited` 会被拒绝，旧 `compose.cnemc.once.yaml` 已退役。可复现输入使用 `cnemc.fixture` 合成来源，正式命名空间为 `cnemc`。

| 产品码 | 入口 | 已登记的小时投影 | 查询实体 |
|---|---|---|---|
| `city-list-hour` | A01 | 全国城市 AQI、六个污染物等级 | `city` |
| `city-live-hour` | A03 | 指定城市的 AQI、SO₂、NO₂、CO、O₃、PM₁₀、PM₂.₅ | `city` |
| `station-city-hour` | A04 | 指定城市的站点七项 | `site_epoch` |
| `city-trend-hour` | A05 | 指定城市近 24 个小时的 AQI | `city` |
| `station-national-hour` | A07 | 全国站点最新包，各站七项 | `site_epoch` |

## 登记与运行

先在独立 PostgreSQL 演练迁移，真实原卷另行保全。`python backend/manage.py cnemc_register /private/manifest.json --actor <用户主键>` 以一个事务登记来源、产品、离线目录和禁用的 Job。合成清单见 [A01 链路](../../scripts/r08_l_chain.py)和[城站链路](../../scripts/r0810_station_chain.py)。

| 清单字段 | 用途 |
|---|---|
| `namespace`、`collection_limits` | 来源标识与全源共用的最小间隔、并发上限、滚动周期及周期请求数 |
| `products[].source_reference` | 匹配既有的资料版本，随后由 Run 和 Batch 固定 |
| `cities[]`、`stations[]` | 带时区的 `from`、可选排他 `until`、来源身份和证据；站址、坐标系和应报名册使用独立证据 |
| `jobs[].selection` | 选定对象、指标或接收可用整包；不把处理选择当作上游请求范围 |
| `expected`、`roster_basis` | 仅有适用独立名册时登记，未知 E 时覆盖率为 `null` |
| `standard` | 有源标准依据时记录系列、依据和地方日期适用区间；未知时不推导排行和等级 |
| `executor`、`city_code`、`first_due`、`cadence` | 执行身份、按城入口、首次到期和周期。省略 `first_due` 为人工 Job |

人工提交带 Session、CSRF、Job、整点 `target`、`reason`、`request_id`。遇超时先查原命令回执。周期计划走模板预览和启用，保持单个 Beat。Job、Product、Source 的暂停和恢复按实际目标提交 `expected_version`，不改旧窗口或批次边界。原 UUID 只重投未预留的 Run，不重新请求来源。详见 [API 契约](../api/v1.md)。

## 离线验收

```sh
.venv/bin/python -B scripts/r08_l_chain.py
.venv/bin/python -B scripts/r0810_station_chain.py
.venv/bin/python -B scripts/verify_s06.py collection
.venv/bin/python -B scripts/verify_cnemc_egress.py
```

前两项验证 A01、A03、A04、A05、A07 对应的 F 实际 Worker 链。第三项在回环来源和独占 PG、Redis、Worker 上验证 S03 持久化、质量、失败及重投，收据为 `tmp/s06-evidence/<run>/runtime.json`。第四项以独立 Docker 项目和私有 DNS/TLS 服务检查专用出口，检查 `periodic` Worker 与离线 `off` 切换，不登记或运行采集 Job。这些检查均不请求真实 CNEMC。历史网络探针结果见[原验收](../verification/CNEMC_IMPLEMENTATION_ACCEPTANCE.md)。

## 真实数据边界

原北京 A03 单次批准仅适用于[既有批次](../verification/CNEMC_FIRST_REAL_COLLECTION_ACCEPTANCE.md)，不用于现行授权或无法查证的新批次。`cnemc_verify_once`、一次性额度运行器和旧清单已退役。2026 年 12 月 4 日的 A01 两个自然时次由 [08.10 隔离入口](../../scripts/r0810_live_national.py) 完成，并按本次资料边界回收；其固定时间窗已结束，不重跑或移时。后续真实采集须先核验可用材料与实际条件，不能复用本次临时取样范围。[验证与限制](../backend-remediation/08.10/VERIFICATION.md)

## S04 已有读接口

`GET /api/v1/observations/current/` 需要同源已登录 Session。用登记返回的 `product` 主键、`city` 或 `site_epoch` 主键、`indicator`、`report_kind=hourly`、`window_definition=hourly_label_unspecified`、`standard_series` 和明确带时区的 `observed_at` 查询。F 数据另传 `scope=synthetic`。AQI 和等级按实际标准系列选择，普通浓度取 `not_applicable`。CO 使用 mg/m³，其余浓度使用 µg/m³。本地 API 读操作只访问存储。`reason` 可区分显式空窗、争议和现行质量原因。

具名审阅角色可用 `GET /api/v1/admin/collection-windows/<id>/` 核 E/O/V、采集时刻、Run、Batch、格与回执。`object_code` 和 `indicator` 可缩小返回范围。原时标、源等级和描述只有在该批来源可追溯且有可用记录时返回。普通读者只读符合来源边界的精确观测。
