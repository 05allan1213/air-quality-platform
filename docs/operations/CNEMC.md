# CNEMC 小时与日报采集

**第 09 阶段本机运行说明**：每个产品用 `products[].source_reference: {dataset, version}` 选择[全国来源资料](../../backend/observations/data/cnemc_a01_sources.json)或[城站及日报来源资料](../../backend/observations/data/cnemc_sources.json)。操作者需 `manage_collection`，执行者需 `run_collection`。清单不自行填写适用范围，也不传 `grants`、`validation_allocation` 或 `validation_terms_version`。新 Run 与 Batch 固定对应来源版本，旧北京样本边界不变。现行本机研究版本、实际调度及首次采集见[09.2 采集记录](../integration/09/02_REAL_DATA_COLLECTION.md)。A10 暂不开放 `backfill_policy`。

真实采集使用固定 HTTPS、全源滚动预算、并发上限、暂停及退避。[采集方案](../backend-remediation/08.10/03_CNEMC_COLLECTION_PLAN.md)

登记和运行都使用已有 Django 应用、Celery 采集队列和 PostgreSQL。`CNEMC_MODE` 默认为 `off`；只有在核实来源范围并使用独立 Compose 项目、专用 Worker 和出口网关时，才在 `compose.yaml` 与 `compose.cnemc.yaml` 的组合中显式设为 `periodic`。运行开关不替代资料核验。`limited` 会被拒绝，旧 `compose.cnemc.once.yaml` 已退役。可复现输入使用 `cnemc.fixture` 合成来源，正式命名空间为 `cnemc`。

| 产品码 | 入口 | 采集内容 | 查询实体 |
|---|---|---|---|
| `city-list-hour` | A01 | 全国城市 AQI、六个污染物等级 | `city` |
| `city-list-day` | A02 | 上一个上海自然日的全国城市 AQI 摘要 | `city` + `local_report_date` |
| `city-live-hour` | A03 | 指定城市的 AQI、SO₂、NO₂、CO、O₃、PM₁₀、PM₂.₅ | `city` |
| `station-city-hour` | A04 | 指定城市的站点七项 | `site_epoch` |
| `city-trend-hour` | A05 | 指定城市近 24 个小时的 AQI | `city` |
| `city-trend-day` | A06 | 一个城市近期已完成自然日的 AQI、五项日均浓度及日最大 8 小时平均 O₃ | `city` + `local_report_date` |
| `station-national-hour` | A07 | 全国站点最新包，各站七项 | `site_epoch` |

## 登记与运行

A06 清单选 `CNEMC city rolling daily observations / local-thesis-city-daily-v1`，使用目录在当前时刻有效的 `city_code`、`selection: {"mode":"all"}`、`cadence: 86400`，按需 Job 不传 `first_due`。一次请求接收一个滚动包，不逐日循环，也不承诺返回 14 天。所有 CNEMC 产品共用单并发、45 秒最短间隔及一小时 6 次预算。取得 Run 后查原命令、Run 和 Batch；不因页面过时而重新采集。M02 选定 D 产品后在 M06 读报告日；相同城市的 A02 和 A06 不替代彼此。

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

## 目录变更登记

运维人员核对独立目录材料的发布者、文件条款、官方代码、具体变化和生效时间后，可由具备 `accounts.manage_catalog` 与 `observations.review_observation` 的具名管理员登记。正式 CNEMC 城市代码用六位数字字符串。CLI 使用本机管理环境，M09 现有 HTTP 动作继续提供质量治理和站点别名登记。

```sh
python backend/manage.py catalog_evidence --actor USER --record /private/directory-change.json
python backend/manage.py catalog_evidence --actor USER --show ACTION_ID
```

登记字段见双仓接口基线第 6.6 节。`city_code_change` 切分同一城市的代码期。`relocate` 用现有站址和目标城市开启新站址期，`reuse_code` 用独立建档的目标站址切分站码期。请保留返回的 `action_id` 和原 `request_id`。若执行结果未收到，用原文件重试会读回原回执。实物材料存放位置遵循其适用范围。目录更正若与观测归属冲突，回执返回 `mapping_review_required`，原观测保留。缺材料时以 `evidence: null` 记录待核。现阶段的验收材料为 F 和注入目录事实。[双仓接口基线](../frontend/CONTRACT_BASELINE.md)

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

北京 A03/A04 的 12 月 4 日个人研究资料覆盖北京时间 20:00、21:00。临时实例按登记时点请求北京城市与同城站点，在本人认证会话中核对。遇错误发布时次立即暂停。接续运行及数据回收见[进度](../backend-remediation/08.10/progress.md)，持续积累与答辩的适用依据见[来源核对](../backend-remediation/08.10/evidence/cnemc-source-scope.md)。

## S04 已有读接口

`GET /api/v1/observations/current/` 需要同源已登录 Session。用登记返回的 `product` 主键、`city` 或 `site_epoch` 主键、`indicator`、`report_kind=hourly`、`window_definition=hourly_label_unspecified`、`standard_series` 和明确带时区的 `observed_at` 查询。F 数据另传 `scope=synthetic`。AQI 和等级按实际标准系列选择，普通浓度取 `not_applicable`。CO 使用 mg/m³，其余浓度使用 µg/m³。本地 API 读操作只访问存储。`reason` 可区分显式空窗、争议和现行质量原因。

具名审阅角色可用 `GET /api/v1/admin/collection-windows/<id>/` 核 E/O/V、采集时刻、Run、Batch、格与回执。`object_code` 和 `indicator` 可缩小返回范围。原时标、源等级和描述只有在该批来源可追溯且有可用记录时返回。普通读者只读符合来源边界的精确观测。
