# 第 08 阶段真实数据源审计

2026 年 12 月 4 日复查。正式库已有北京一个小时的 CNEMC C，共七个当前指标。全国 L 的产品、观测和周期运行数均为零。当前 CNEMC 公开入口可达。适配器、曾运行的一次额度、尚未登记的用途及缺少的样本分别有据可查。此次新接入深圳市生态环境局城市日报 D，并在 UCI 北京历史站点 H 的既有导入链上补验真实导出。正式地图和分时汇总的后端、地理资产和机器契约可以在本地交付，真实 L 的验收还需要首批时次。以下收据均注明了数据域。

## 采集与历史库存

| 核查对象 | 实现、配置和实际结果 |
|---|---|
| 来源与数据产品 | `observations.models.Source/Product/UseGrant` 记录命名空间、产品形态、源时区、许可操作、字段、对象、受众及期限。`collection.registration.install` 和 `manage.py cnemc_register` 登记源、产品、目录、配额和初始禁用 Job。`collection/adapters/cnemc.py` 对六个端点配置 HTTPX、方法、整包解析、大小/时标/标识检查。|
| 任务和入库 | `collection.admission` 核操作者、端点、配额、目标窗和名册。`services.scheduled/execute`、Celery `execute_run/reconcile_due`、`collection.writer` 记录 PG 的 Window、Run、Batch、Receipt、修订及质量状态。一个 Beat 派发，Worker 执行。手动/重投复用业务窗。默认 `CNEMC_MODE=off`，正式库与服务本轮没有启动常驻采集。 [运行说明](../operations/CNEMC.md) |
| 当前数据库 | 03:13:52 UTC 对已退出标准卷使用只读挂载、无外网、易失写时复制的 PG 16，在 `REPEATABLE READ READ ONLY` 事务运行聚合 SQL。源 `pg_control` 前后相同。已应用 `collection.0008`、`observations.0010`。CNEMC C 有 1 城、1 时、7 键、7 当前修订、7 Receipt、1 个完成 Run。唯一 A03 Job 禁用，无 `next_due`，累计请求上限 1，预留并响应 1，当前有效获取许可 0。正式 L/S/T/D/H 均为 0 个产品。隔离试验的 H、D 不计进原卷。[SQL](evidence/CNEMC_DB_INVENTORY.sql) · [盘点收据](evidence/CNEMC_DB_INVENTORY.json) |
| 历史正式运行 | 2026-11-22 北京 `110000` A03，观测时刻 17:00、抓取时刻 17:30:19（UTC+08）。真实 Worker 经 HTTPX 收到 200，对账 7 个有效指标，本地登录精确读与关源冷启后读回均通过。依据是当次操作者声明的单次北京个人开发许可，仅含规范化写入及本地认证精确读。逐行的 `raw_value/raw_unit` 非空计数均为 0。原运行以规范化回读验收。研究目录的历史样本名列在端点矩阵中，正式仓库只引用其名称。[真实采集收据](../verification/CNEMC_FIRST_REAL_COLLECTION_ACCEPTANCE.md) · [接入服务验证](../verification/CNEMC_IMPLEMENTATION_ACCEPTANCE.md) |

## CNEMC 现场和产品

北京时间 2026-12-04 11:06–11:07，本机验证 TLS 的普通 HTTPS GET，无登录、无额外重试。三处指定入口、公开页面和下表中的 JSON 实测范围分别记录。只保留公开说明和不可还原业务响应的结构/运行元数据。

| 公开请求 | HTTP | 取得内容 |
|---|---:|---|
| [总站首页](https://www.cnemc.cn/) | 200，65,538 B | 导航到实时数据与空气平台。 |
| [空气发布平台](https://air.cnemc.cn:18007/) | 200，6,060 B | 城市、点位、24 小时变化趋势及发布说明导航。 |
| [总站实时数据](https://www.cnemc.cn/sssj/) | 200，22,844 B | 城市空气日报索引。其 `sssj/qgkqzlyb/` 返回 200、111 B HTML，脚本指向空气平台。 |
| [城市](https://air.cnemc.cn:18007/CityPublish/Index) · [站点](https://air.cnemc.cn:18007/StationPublish/Index) · [分时](https://air.cnemc.cn:18007/HourChangesPublish/Index) | 各 200，12,494 / 13,173 / 3,530 B | 城市实时、日报、单城 24h 和七指标，站点实时和分指数，站点分时展示。HTML 只有界面标签，未含可验时次和数值。 |
| [发布说明](https://air.cnemc.cn:18007/About/Index) | 200，11,631 B | 每小时更新，通常整点后约 20 分钟。当前说明指向 GB 3095—2026、HJ 633—2026。SO₂、NO₂、CO、O₃ 为参比状态，颗粒物为监测时实况。检修可缺测，部分点位未开展监测的 SO₂、CO 标 `/`。 |

下表的 JSON 样本结构、行数和回看界限来自 **2026-11-22 同源历史核验**。其中只有 A03 另有正式 Run/Receipt。12 月 4 日三入口全部可达，新增 CNEMC 业务 JSON 请求 **NOT RUN**。国家整包获取、连续处理与存储的适用依据尚未登记，A03 的单次额度已使用。新业务请求停在项目的用途准入环节。A02 与 A06 各自是 D 候选。[逐端点历史收据索引](../design/CNEMC_ENDPOINT_MAPPING.md) · [准入规则](../operations/CNEMC.md)

| 产品 | 机器入口（相对于 `air.cnemc.cn:18007/`） | 样本粒度与工程结论 |
|---|---|---|
| L | GET `CityData/GetAllCityRealTimeAQIModels` A01 | 338 城同刻，`CityCode/Area/TimePoint/AQI/Quality/*Level`。六个 `*Level` 为等级。已实现最新包适配，正式库无 L 登记、Job 或积累时次。 |
| C | POST `CityData/GetAQIDataPublishLiveInfo?cityCode=…` A03 | 单城最新 AQI 及六浓度。北京的七项有正式入库收据。其他城市、时次与持续获取各自登记。 |
| S | GET `CityData/GetAQIDataPublishLive?cityName=…` A04，POST `HourChangesPublish/GetAllAQIPublishLive` A07 | 历史北京 23 站、全国 1,601 唯一站码。代码/站址期和窗口决定身份。已有适配，正式标准库无 S。 |
| T | POST `HourChangesPublish/GetCityRealTimeAqiHistoryByCondition?citycode=…` A05 | 单城近期 24 小时 AQI，已适配。独立于全国 L 与城市 C。 |
| D | GET `CityData/GetAllCityDayAQIModels` A02，POST `HourChangesPublish/GetCityDayAqiHistoryByCondition?citycode=…` A06 | A02 最近一个源地方日的全国 AQI，无日浓度。A06 单城约 14 日，可能乱序，有五项日均及 O₃ 日最大 8 小时。二者未进小时采集白名单。深圳独立 D 见下。 |
| 其他历史 | POST `HourChangesPublish/GetAQIHistoryByConditionHis` A10（表单 `date`），A08/A09 单站近期，A11/A12 导航目录 | A10 历史 −23h 有记录，−24/−25h、−7d 空，已有受限的 S 补采适配。A08/A09 仅见近期，目录为当前身份线索。常规历史需有据的历史交付。总站 2016 通知说明审核月/年报共享，面向系统内单位。部委月报也可引用，报告粒度见各期说明。[总站通知](https://www.cnemc.cn/gzdt/wjtz/201603/t20160315_648691.shtml) · [生态环境部月报](https://www.mee.gov.cn/hjzl/dqhj/cskqzlzkyb/) |

A01–04 无偏移 `TimePoint` 按 `Asia/Shanghai`。A05–10 的 `/Date(ms)/` 按 UTC 毫秒解码，再投影到源地方时或报告日。缺独立源发布时间、修订序号时留空。AQI 无量纲，CO 用 mg/m³，其余五项用 µg/m³。空、`NA`、`/`、`<3` 和 0 分别保留其质量语义。当前发布说明可作为有适用范围的标准证据。旧数据按当期证据，未知系列只保留获准的源描述。HJ 633—2026 §4.2、§5.1–5.2 分列日报/小时和发布主体、地方自然日及发布时限。[生态环境部标准正文入口](https://www.mee.gov.cn/ywgz/fgbz/bz/bzwb/jcffbz/202602/t20260225_1144441.shtml)

## 用途判定

CNEMC 主站法律声明 §二(1–2) 涵盖数据库、图表、会员个人使用、商业转载与署名，§二(3–4) 指向第三方权利主体，§三(2) 要求镜像经允许，§五涉及正常服务秩序。该声明中的书面投诉程序见 §四。对于具体产品，项目可采信适用公开许可、在适用条件内的法定使用、或权利人/获准操作者的可核依据。没有从条款查到对 A01 全国整包的持续机器获取、规范化库和跨时发布的具体授权及频率。著作权法第二十四条的个人研究、适当引用和教学科研条款有署名、受众、使用量及正常利用等条件。以下是本项目操作判定。[总站法律声明](https://www.cnemc.cn/flsm/) · [著作权法第二十四条](https://www.gov.cn/guoqing/2021-10/29/content_5647633.htm)

| 操作及受众 | 可执行范围与还需登记的条件 |
|---|---|
| 平台身份和本机开发 | Session、具名资格及对象权由 Django 判断。`policy.applicable` 再查来源、产品、操作、受众、地域、字段、数据日期、有效期及撤回。F 可自编。已有 C 可按原精确读许可使用。UCI H 可按 CC BY 4.0 署名登记。深圳 D 可按无条件开放预览及非排他使用条款作最小本地研究。 |
| 校内教学或答辩 | 可链接官方原页，引述必要材料并注明来源。可用 F 明示演练或按公开许可署名展示 H、合法底图。向评委展示 CNEMC 实际图点、跨时统计或深圳原始行时，按实际受众及条款核相应用途。历史单人读权限限定原受众。 |
| 连续接入与本地分析 | 按 L 全国整包、C 指定城、S 的按城/全国/补采、T 指定城、D 两类日产品分别核获取范围、总额、间隔、并发、处理、规范化留存与撤回。单独登记应报/账本与统计字段。许可充分后经 `cnemc_register` 建禁用 Job，先跑有界人工验证，再按获准范围激活。 |
| 对外公开、镜像、备份 | 对外的展示受众、派生统计、缓存和物理副本需要各自依据。可公开 Natural Earth 地形素材。深圳平台要求来源署名、标明自有分析、下线后处置，镜像另需同意。正式业务数据和本地 H 附件没有随本次代码发布。 |
| 受控原值导出、再分发 | 申请与下载分别按用途/版本核权。UCI H 的已登记两窗获准明细与汇总已实测，保留原作者、许可、加工说明。深圳平台禁止有偿/无偿转让所获资源，当前原值附件关闭。CNEMC 的当次北京声明也未包含导出。 |

## 原五个 BLOCKED 项的裁定

### BG-002　正式地图

- **原因、代码与配置**　正式 L 快照与其获准源城码仍缺。底图、点位来源和后端契约已解决。`observations/national_places.py`、`s04_national.py`、`CityIdentifier.map_place_id` 和迁移 `0020` 将源、稳定城市 ID、`code` 有效期、当前修订与点位绑定。`collection/registration.py` 要求源证据、代码、名称及全期目录/坐标留存依据。
- **调查与数据证据**　冻结端 `src/mocks/sample-cities.json` 有 46 个 `neId`，原始 Natural Earth v5.1.2 GeoJSON 的 `geometry.coordinates` 已核。39 个点另外核对民政部公开区划代码和城市名，存 `city_places_ne_5_1_2.csv`，作为候选表，待具体来源身份期绑定。冻结端 46 个 ID 均命中上游，其四舍五入点位的最大轴差为 0.00005°。新 CSV 的 39 组坐标与上游几何数值逐个相等，登记仍需有效期相符的源身份。北京 A03 已有 `110000` 的来源证据。[点位与目录核对收据](evidence/GEO_CITY_IDENTITY.json) · [Natural Earth 点数据](https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson/ne_10m_populated_places.geojson) · [民政部区划目录](http://xzqh.mca.gov.cn/map) · [Natural Earth 公有领域条款](https://www.naturalearthdata.com/about/terms-of-use/)
- **本地交付与替代**　独立地形底图覆盖 `[73,3,136,54]`，CRS84，经度在前。北京、上海两点完成像素独立复算。`home=1&map_version=points-v1&map_limit=100` 返回同源底图、版本、真实地理坐标和获权观测修订。列表分页不缩小地图全集。身份未核的城市仍可按列表访问。地图素材和后端契约均无需 CNEMC 提供。[资产复算](evidence/GEO_NATURAL_EARTH_RELIEF.md) · [HTTP 和镜像取图](evidence/GEO_NATURAL_EARTH_HTTP.md) · [后端契约](../api/v1.md)
- **外协及剩余验收**　需获准的 A01 数据及对应城码目录、规范化留存和本地展示依据。收到首个同刻 L 后与已核源代码期显式登记，仅发布命中城市。09 用同版页面核点选、图表与列表 ID、部分覆盖、许可撤回。当前 **BLOCKED** 限真实 L 同批落位，软件、地理资产和本机服务已验证。

### BG-003　全国分时趋势

- **原因、代码与配置**　正式标准库无 L，单个 C 时刻不能产生全国时序。`collection/adapters/cnemc.py` A01、Window/Run/Receipt、`s04_national._hourly_shares` 和新登录路由复用同刻 L 口径。`policy.EXPLICIT_FIELDS` 要求 `process_local` 与 `display` 各自明确 `national_hourly_share`。仅有普通读取或 `overview_summary` 时拒绝。
- **调查与数据证据**　真实库已按产品、城市、不同观测时刻计数。隔离自编 A01 的两次发布各由 Redis 和 Worker 消费，PG SQL 与登录 HTTP 对出 `1/2`、空槽、`1/1`，末槽应报 2、部分覆盖。真实地理资料、F 数值和模拟推进的时钟均有独立标识。[库存](evidence/CNEMC_DB_INVENTORY.json) · [全链收据](evidence/L_CHAIN.md)
- **本地交付与替代**　`GET /api/v1/overview/national/hourly/` 按源地方整小时及一个已知系列，逐槽返回优良城市数、实际可比城市数、比例、独立应报覆盖和当槽适用署名。受限槽不披露计数，缺槽不补值。`method=platform_authorized_comparable_cities` 标明平台自算。前端可以直接消费该契约。
- **历史档案的替代调查**　Quotsoft 标明全国数据来自总站，欢迎研究，按日提供小时 CSV。其城市文件以城市名为列，发布方称为城市平均数据。公开说明未把这些值追溯到 A01 的同刻发布包、源城市代码和标准系列，也未明确代来源方授予本项目跨时展示权。若能补齐这三类证据，可按历史交付验证。WAQI 对自身平台的观测标注为未充分核验，并限制正式比较及缓存档案再分发。目前两者均只作线索。[Quotsoft 数据说明](https://quotsoft.net/air/) · [WAQI 使用条款 §1–2](https://aqicn.org/data-platform/tos/)
- **外协及剩余验收**　获取覆盖全国 A01 响应的有界额度、规范化留存和跨时加工/本地登录发布依据，按自然发生的至少两个可比小时采集，然后逐槽对账。可接受获许可交付的同源原始时刻档案，需另外核历史身份、时区与许可。**BLOCKED** 限真实 L 积累及对应使用范围，毋须上游提供全国汇总接口。

### BG-007　正式城市日报

- **原因、代码与配置**　历史缺少可合法入库的城市 D。`observations.normalization` 的 `local_daily` 和 `observations.queries` 的地方日精确读已可用。A02/A06 仍是独立的候选。深圳市生态环境局在深圳政府开放平台按日发布全市和各区数据。
- **调查与数据证据**　2026-12-04 03:30:04 UTC，对无条件开放资源 `29200/01003608` 的官方详情与预览 GET 均 200。预览 50 行，用源码 `440300000000` 与 `深圳市` 双重过滤，得到 12 月 1 日、2 日两个自然日全市 AQI。`JCSJ` 为深圳地方日标签，`UPDATETIME` 在私有输入中单列为更新时间，未作为可信修订序号或源发布时间入库。源含 AQI、等级和首要污染物，当前标准系列保留 `unknown`。缺适用单位及 O₃ 统计窗的浓度不投影。[深圳官方目录](https://opendata.sz.gov.cn/data/dataSet/toDataDetails/29200_01003608) · [深圳服务条款第四项](https://opendata.sz.gov.cn/maintenance/forward/toTermOfService)
- **本地处理与替代**　深圳无条件开放预览配合第四项（一）1、3、6，可在本机最小范围取得、非排他使用，标注“深圳市政府数据开放平台”及独立处理者。第四项（二）2、5 分别涉及镜像及注册用户权利。预览只取必要市行，无代行注册或扩大下载。武汉生态环境局有两份实名认证日报目录，协议要求署名、备案和控制原始转让。三亚日报本机 403，沙县 7 月 21 日样例限城区，温州目录限点位，均按原粒度看待。[武汉日报目录之一](https://data.wuhan.gov.cn/page/data/data_set_details.html?cataId=f37dc2a73d494f20972e66eeec3d00cd) · [武汉另一份日报目录](https://data.wuhan.gov.cn/page/data/data_set_details.html?cataId=8c91f871410f4f2a8cac8c6566016c9e) · [三亚 11 月 9 日官方日报](https://hbj.sanya.gov.cn/sthjsite/hjzl/202611/0d2b44de65dc45baa5bbd8aa3a689998.shtml) · [沙县区样例](https://www.fjsx.gov.cn/zwgk/hjbh/hjzl/kqzlxx/202607/t20260722_2261940.htm) · [温州目录](https://data.wenzhou.gov.cn/jdop_front/detail/api.do?iid=10904)
- **运行结果**　`manage.py register_shenzhen_daily` 从空迁移库登记产品、经核实的五项用途和有据的深圳城市标识期。同一确认重试复用原许可 ID，撤回后重放旧确认返回冲突。`manage.py import_shenzhen_daily` 先核产品、操作者与整个声明区间的文件获取、加工、目录及规范化留存，再读私有文件，经既有服务逐行规范化和入库。批次在同一事务写入执行人、理由、时刻与状态变化。当天的两个最小样本保存在忽略的本机私有文件 `tmp/r08-source/shenzhen-d-aqi-sample.json`，访问权限 `0600`。仓库收据只登记日期、字段、签收结果。`s07-b-3e4948dca9f3` 核对两个源地方日的登录精确读、空日、小时隔离、错对象、禁导出、审计回滚和处置。`s07-b-7a3c6cf2a4e9` 单独撤回目录留存，观察到数据库清理前两个有数日与空日均已拒读。[正式 D 入库和 HTTP 收据](evidence/SHENZHEN_D.md)
- **外协及剩余验收**　深圳这两个正式 D 的本地研究和精确阅读可由项目完成。深圳原始行导出和对外转让没有本轮许可，PD-06 的正式 D 附件继续单验。CNEMC A02/A06 如需替换来源，需要各自获取及留存范围，并核日报日期、字段与标准证据。不得合并两个发布方。

### BG-027　按产品的真实数据和用途

- **原因、代码与配置**　来源级约束进入 `observations.policy`、`collection.admission`，研究附件另走 `accounts.research_exports`。逐个产品判定如下，整行 **BLOCKED** 限未具备相应用途的在线产品与字段。

| 产品/使用 | 已调查、可执行部分及替代 | 外协与验收余项 |
|---|---|---|
| L / C / S / T | 一个真实北京 C 的历史精确读 PASS。当次接受七项和标准库库存相符。已验证 A01 等适配与 F Worker 流程。 | L 需全国整包与上述发布范围，C 再取需新额度，S 按城/全国/补采分别登记，T 按城登记近 24h。实采后核观测、抓取、供数覆盖和复读。 |
| D | 深圳全市两个正式自然日取得。地方源按自己登记的 D namespace 呈现。 | 只对所需的新城市/字段/受众和 CNEMC 日产品另核用途。原始附件及浓度扩展待独立依据。 |
| H | [UCI 501](https://archive.ics.uci.edu/dataset/501/beijing+multi+site+air+quality+data) 的 CC BY 4.0 允许附条件分享和改编。已按本轮两站两窗另登记用途，真实原件→Worker→PG→登录研究附件 PASS。1,152 个键与 CSV 对账。两窗 CO 有效配对 47、44。下载 192 行明细、12 行汇总，撤权后旧票与重新申请均 403。[UCI 许可及署名](../verification/S07_H/RIGHTS.md) · [本轮附件收据](evidence/H_EXPORT.md) | 本轮 H 验收通过，可按相同公开许可重新登记；校内、公开和备份按各自操作控制。H 的站点历史保持其独立数据集身份。 |
| 地理资产 | Natural Earth 图像和城市点能独立使用，版本、许可、CRS、源归档摘要和配准可核。 | 真实 L 行的时态关联按 BG-002，公开地图发布按实际地域和用途另验。 |

若项目操作者已有覆盖具体范围的许可，可按产品、端点、时段/额度、受众和可保存字段作实登记。需要取得额外依据时可向总站询问有限开发/教学用途或申请已有公开材料。公开申请只解决对应记录的提供问题。[总站联系](https://www.cnemc.cn/lxwm/) · [生态环境部信息公开指南](https://www.mee.gov.cn/xxgk/list/index.shtml?id=1)

### BG-029　平台治理和官方更正

- **原因、代码与配置**　`observations.quality_governance` 按事件、review 权、经办人和版本裁决。普通认领/保留隔离/结案可作用于正式域。`correct_source` 和正式站址映射另需来源签发的可验证证据，当前签名注册表只接纳 F。
- **调查与实证**　`test_r08_quality_governance.py` 用自编数据在隔离 PG 和正式域选择器，经两个登录会话及 CSRF 验认领、重放、冲突、隔离、普通结案、角色和撤权。统计 `O=1,V=0`，争议、候选、当前修订与来源水位保留。F 签名用于正式域被拒。F 有据修订另外复验受影响组、旧票失效和新值精确读。[10 项运行收据](evidence/QUALITY_GOVERNANCE.md)
- **本地交付与替代**　PD-09 明确允许无正式来源证据时走 B 路径。本平台有权执行的内部治理分支 **PASS**，可用 F 演练正式更正流程和下游失效。没有把审核人结案转换成权威数据的新版本。
- **外协及剩余验收**　仅 A 路径（发布方正式更正）**BLOCKED**。需要逐源明确签发人职责、可信候选、受影响对象、适用版本、期限及撤销办法，然后在该产品接入验签，验过期/错对象拒绝、精确读和附件失效。本轮没有这一来源事件或签发输入。
