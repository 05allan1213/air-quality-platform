# BG-007 · 深圳市正式日报 AQI

2026 年 12 月 4 日 11:30:04（北京时间），深圳市政府数据开放平台公开预览 `GET /data/dataSet/getPreviewData` 返回 HTTP 200，共 50 条市区混合记录。资源 `29200/01003608` 由深圳市生态环境局发布，目录标记为无条件开放、按日更新。按 `CDBM=440300000000` 和 `CDMC=深圳市` 确认 **2026 年 12 月 1 日、12 月 2 日** 两条全市 AQI 日值。`JCSJ` 对应 `Asia/Shanghai` 的自然日零点，`UPDATETIME` 是数据更新时间。源记录的 AQI 标准依据待核，按 `unknown` 存读并保留来源等级文本。 [开放目录](https://opendata.sz.gov.cn/data/dataSet/toDataDetails/29200_01003608)

平台服务条款第四项（一）1、3、6 涉及免费非排他使用、署名、加工说明和平台数据资源转让。第四项（二）2、5、6 涉及注册用户用途、镜像书面授权和下线处置。本次登记的应用用途限一次性验证环境中的 AQI 文件接入、本地处理、规范化留存和登录显示，匹配深圳市源标识、AQI 和限定的地方日期范围。API 返回平台和发布方署名、目录和条款链接以及投影说明。明细导出、再分发等用途默认拒绝。 [平台服务条款](https://opendata.sz.gov.cn/maintenance/forward/toTermOfService)

| 验收 | 实际结果 |
|---|---|
| 两个真实地方日 | PostgreSQL 16.16 中形成 1 个批次、2 个地方日键、2 个当前修订、2 条批次收据。经 `import_shenzhen_daily` 导入，同一采集时刻重放复用原批次，内容有变返回 `batch_conflict`。普通账户、区级、站级和超出声明日期的文件均被拒绝。声明区间未获权时，使用不存在的路径也先返回 `use_denied`。两日的 AQI 值、来源等级和单位分别与本地发布样本对账。原始值、单位和行定位字段未入库。 |
| 批次审计 | 每个已提交批次在同一事务写入一条 `GovernanceAction`，包含操作者、固定理由、实际执行时间、批次 ID 和 `absent → imported` 状态。把审计写入替换为故障后，批次和观测键均回滚。重放及拒绝未增加成功记录。 |
| 登录精确读 | 两日分别返回 HTTP 200、1 行。核对地方日窗、`unknown` 标准、无推导色级、来源等级、AQI 和署名。匿名、其他来源的城市标识均返回 403。2026 年 12 月 3 日作为本地授权窗口内的空对照，返回 HTTP 200、0 行、`no_observation_at_time`。 |
| 小时隔离 | 同槽 C 形状 F 样本可按小时在合成范围读取。日报选择拒绝小时形状，深圳 D 拒绝合成范围。 |
| 导出与撤权 | 明细导出 HTTP 403、未签票，普通用户和操作者分别通过独立用途检查验证导出和再分发均被拒绝。撤回展示用途后，原登录会话的精确读返回 403，规范化修订仍在 PostgreSQL。分别撤回文件接入、本地处理和规范化留存用途，同批重放和不存在的路径均返回 `use_denied`。执行留存处置后，报告批次与观测被删除，仍有权限的目录保留。再次撤回目录留存后，目录也被删除。治理审计只保留操作元数据。 |
| 单撤目录留存 | 独立运行 `s07-b-7a3c6cf2a4e9` 保留 AQI 留存与登录展示，只撤目录。处置前 PostgreSQL 仍有两条修订和目录，同一会话读两份日报及空日均为 403。处置后查不到观测和城市标识，原批次的操作审计仍在。 |
| 环境与清理 | `s07-b-3e4948dca9f3` 和 `s07-b-7a3c6cf2a4e9` 分别从空数据库执行迁移，PostgreSQL 只开放专用 Unix socket，应用网络仅有 loopback，`CNEMC_MODE=off`。两次结束时容器、卷、网络和本轮暂存均已清理。仓库收据只含技术元数据。 |

## 从空库登记来源与用途

在已配置的本地 Django 实例执行迁移。登记产品及确认用途需要具有 `observations.manage_grants` 的账户。登记城市目录另需 `accounts.manage_catalog`。导入账户需要 `observations.import_history`。空库可以先通过 Django `createsuperuser` 建立本地管理账户。隔离复验从空迁移库经同一管理命令完成这些登记步骤。相同依据版本、用途、范围和截止时间重试会返回原确认 ID。撤回旧确认或更改其有效期会得到 `registration_conflict`，经办人取得新的用途依据后可登记新版本。

将 `SHENZHEN_D_RIGHTS_OPERATOR`、`SHENZHEN_D_CATALOG_OPERATOR` 分别设为具备相应权限的用户名。`SHENZHEN_D_DATE_FROM`、`SHENZHEN_D_DATE_UNTIL` 为经核验的北京时间地方日半开区间，格式为 `YYYY-MM-DD`。`SHENZHEN_D_VALID_UNTIL` 为用途有效期，使用带时区的 ISO 8601 时间。`SHENZHEN_D_USE_BASIS` 填写操作者已核实、可追溯的用途依据编号。对每项用途单独确认，采用各自适用的日期窗、有效期和依据。以下命令使用五项用途共用同一核验范围的配置。隔离复验的范围为 `[2026-12-01, 2026-12-04)`，依据编号为 `r08-shenzhen-local-verification`。

```sh
(
  set -e
  .venv/bin/python backend/manage.py migrate
  .venv/bin/python backend/manage.py register_shenzhen_daily \
    --actor "$SHENZHEN_D_RIGHTS_OPERATOR" product

  for use in acquire_file process_local retain_normalized retain_catalog display; do
    .venv/bin/python backend/manage.py register_shenzhen_daily \
      --actor "$SHENZHEN_D_RIGHTS_OPERATOR" confirm-use --use "$use" \
      --date-from "$SHENZHEN_D_DATE_FROM" --date-until "$SHENZHEN_D_DATE_UNTIL" \
      --valid-until "$SHENZHEN_D_VALID_UNTIL" --basis "$SHENZHEN_D_USE_BASIS"
  done

  .venv/bin/python backend/manage.py register_shenzhen_daily \
    --actor "$SHENZHEN_D_CATALOG_OPERATOR" city \
    --date-from "$SHENZHEN_D_DATE_FROM" --date-until "$SHENZHEN_D_DATE_UNTIL"
)
```

`product` 登记 `opendata.shenzhen/city-aqi-daily`、发布方、时区和署名。每次 `confirm-use` 明确登记一个用途。`city` 检查目录留存用途，并按已核标识 `440300000000` 登记 `shenzhen` 范围的城市目录。`display` 可按本地登录读需求独立确认。登记路径仅支持上述用途。

## 本地文件入库

命令先核验完整声明区间的文件接入、本地处理、规范化留存和目录留存，再打开文件。文件内的记录须落在该区间内，命令会再次逐行检查权利。文件是最多 50 条、16 KiB 的所有者私有 JSON，逐行给出 `city_source_code`、`city_source_name`、`local_report_date`、`source_monitoring_time`、`source_update_time`、`aqi` 和 `source_quality_text`。文件头记录 `obtained_at_utc`、`publisher`、`source_resource_id`、`access_classification`、`catalogue_href`、`terms_href`、`source_tz`、`http_method`、`http_status` 和 `aqi_standard_basis`。源标准证据在此入口为 `null`。源文件由操作者按条款另行取得并核验。

```sh
.venv/bin/python backend/manage.py import_shenzhen_daily \
  --actor "$SHENZHEN_D_OPERATOR" --file "$SHENZHEN_D_LOCAL_SAMPLE" \
  --date-from "$SHENZHEN_D_DATE_FROM" --date-until "$SHENZHEN_D_DATE_UNTIL"
```

命令通过现有规范化与修订服务提交，提交前再次检查当前权限。输出包含批次 ID 及 `imported` 或 `replayed`。批次使用已持久化的采集时刻实现幂等。常规入库与显示、导出和撤权由隔离脚本复验。

```sh
.venv/bin/python scripts/r08_shenzhen_daily.py "$SHENZHEN_D_LOCAL_SAMPLE"
.venv/bin/python scripts/r08_shenzhen_daily.py "$SHENZHEN_D_LOCAL_SAMPLE" --catalog-first
```

真实 D 隔离复验、Ruff lint 和格式检查 **PASS**。定时采集、其他污染物、正式浏览器页面和 T11 **NOT RUN**。 [复验代码](../../../scripts/r08_shenzhen_daily.py) · [本轮收据](SHENZHEN_D.json)
