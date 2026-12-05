# CNEMC 采集与数据口径

运行与登记见[采集手册](operations/CNEMC.md)。

## 2. 采集端点、适配器与页面映射

业务端点在 `https://air.cnemc.cn:18007`。历史响应中 A03 返回单对象，其余业务端点返回数组。A03/A05/A06/A08/A09 的参数在 Query，POST 正文为空。A07 为空 POST。A10 用表单字段 `date`，按北京时间 `YYYY-MM-DD HH:00:00`。现有 `cnemc.ENDPOINTS` 只登记 A01/A03/A04/A05/A07/A10，`PRODUCTS` 映射五个主产品，`cnemc_jobs.endpoint_for` 在整改前曾将带恢复策略的 A07 补采转到 A10。08.10 运行路径返回 `backfill_unavailable`。其余六个接口见历史研究资料。项目现有 D/H 文件导入走独立服务。 [历史端点矩阵](design/CNEMC_ENDPOINT_MAPPING.md) · [适配器](../backend/collection/adapters/cnemc.py) · [端点路由](../backend/collection/cnemc_jobs.py)

| ID 与请求 | 2026 年 11 月 22 日所见及整改起点 | 对应产品、页面及使用顺序 |
|---|---|---|
| A01 `GET /CityData/GetAllCityRealTimeAQIModels` | 338 城市记录、共同观测时次。已适配 `city-list-hour`（L），上限 512 行 / 1 MiB。正式库无 L，F 已验多时次 | 优先。一包服务 M01 全国同刻列表、榜单、地图、优良占比趋势，兼作城市下钻入口。AQI、源等级/描述、首要污染物与六项 `*Level` 依实际有效字段投影 |
| A02 `GET /CityData/GetAllCityDayAQIModels` | 最新一个自然日、338 条。未见指定日期、日浓度或官方排名参数。无适配器 | 独立 D（全国日报摘要）候选。先核日报字段/日期后，将已有日值接入 M02 日报和 M06 精确读。全国行政城市日报比较只用选定的兼容产品 |
| A03 `POST /CityData/GetAQIDataPublishLiveInfo?cityCode=…` | 北京单城最新小时，AQI 和六浓度。已适配 `city-live-hour`（C），1 行 / 64 KiB，历史正式北京一次通过。其他城市完整性待测 | 优先从少量代表城市起步。供 M02 七项、M06 精确/历史、M04/M05 研究与导出。用连续采集形成 C 历史 |
| A04 `GET /CityData/GetAQIDataPublishLive?cityName=…` | 北京 23 站，ISO 时间，`CityCode` 有 0。已适配 `station-city-hour`（S），256 行 / 512 KiB | A07 全国获取范围未落实时，按已核城市全称采集。M02 站址目录、M03 站点实况/历史，供 M04 对比和 M06 查询 |
| A05 `POST /HourChangesPublish/GetCityRealTimeAqiHistoryByCondition?citycode=…` | 北京 24 个近期小时，有 AQI 和六浓度，未见日期选择。已适配 `city-trend-hour`（T），48 行 / 128 KiB 且最多 24 个不同小时。产品只投影 AQI | 供 M02 近 24 小时源 AQI。一次整段获取，重叠时次正常去重。C 的小时浓度与历史趋势仍取 C |
| A06 `POST /HourChangesPublish/GetCityDayAqiHistoryByCondition?citycode=…` | 北京约 14 个地方日，可能乱序，有 AQI、五项日均及日最大 8 小时平均 O₃。无适配器 | 独立 D（单城日报明细）候选。面向 M02 日报和 M06 日读，先核字段窗口。与 A02 保留两个产品和来源标签 |
| A07 `POST /HourChangesPublish/GetAllAQIPublishLive` | 最新全国站点包，1,601 个唯一站码、341 个不同 `Area`，正文约 1.25 MB，有非零城码及坐标。已适配 `station-national-hour`（独立 S），2,048 行 / 2 MiB | 全国站点优先候选。一包供 M02/M03 与同城 S 对比、M06 和合适的导出。同城 A04 只在补充覆盖且调用不重叠时启用。点位坐标需另外核 CRS |
| A08 `POST /HourChangesPublish/GetAqiHistoryByCondition?stationCode=…` | 一站实测近 24 小时 AQI 与浓度，缺城码。无适配器 | 站点近期来源的独立候选。优先让 M03 消费累计 S 历史，确有短窗获取需要时再接。A04/A07 的缺槽继续标记 |
| A09 `POST /HourChangesPublish/GetIAqiHistoryByCondition?stationCode=…` | 一站近 24 小时分指数，可能乱序，含 `*Level`。无适配器 | 独立 IAQI 指标与产品的后续项。M01 全国浓度/IAQI 的 F 画面保留为演示，正式显示走有证据的独立接口。A01 的六项等级保留为等级 |
| A10 `POST /HourChangesPublish/GetAQIHistoryByConditionHis`（表单 `date`） | 对最新已发布小时回看 −1/−3/−23 小时有数据，−24/−25 小时和 −7 日返回空数组。缺城码。已有精确时次适配，2,048 行 / 2 MiB | 在 A07/A10 产品、口径与身份等价且可获取全国响应时作为 A07 恢复路径，复用原窗口。否则维持独立对照证据。M03 及历史查询读取数据库 |
| A11 `GET /CityData/GetProvince` | 34 条导航字典，无观测时间。无正式目录适配 | 目录初始化与低频核对，不跟随空气小时任务。供 A12 查字典键 |
| A12 `GET /CityData/GetCitiesByPid?pid=…` | 一个省级项实测，`pid` 取 A11 的 `Id`。无正式目录适配 | 复核 CNEMC 源城市代码与全称，`pid`、`ProvinceCode`、`CityCode` 分别解析。供 M01/M02/M06 导航、A03/A04/A05/A06 参数。同刻应报分母和历史身份另取有效期证据 |

`China.json` 属于发布站静态资产。历史矩阵仅有结构摘要。正式地图沿仓库已有 Natural Earth 资产和坐标映射。城市 AQI 取 C 或 L 的各自已发布值，城市历史 T 与全国逐时统计也各自保留产品口径。一个自然时次可以含同城 L、C、T 三种值，界面可并列标注，统计与导出均需要明确选定产品。 [产品与字段规则](design/CNEMC_ENDPOINT_MAPPING.md#字段投影与质量规则)

## 3. 配置边界与已知外部约束

| 类型 | 依据与当前边界 | V4.0 运行方式 |
|---|---|---|
| 外部服务与实际使用范围 | 仓库历史记录中公开页面可访问，一次 A03 已成功。来源发布说明记载更新节奏和缺测说明。既有调查未找到全国 A01 整包持续机器获取、规范化存储、跨时展示的具体范围和频率，也未确定源站自动化速率、长期公开档案和各城覆盖。历史北京操作者声明仅覆盖该次验证。数据获取、校内展示、本地存储和附件的适用范围沿事实确认 | 每个来源保留简明说明和证据引用，明确请求范围、允许的本地用途、署名和真实访问限制，产品记录只补充确有差异的条件。范围涵盖采集、处理、留存和本地展示时，采集成功进入自动流水线。范围只允许一项操作时仅提供相应能力。未能证实可持续取得的接口保持关闭，页面说明现有覆盖。 用途历史记录 |
| 外部拒绝、限流、网络 | 当前 transport 对 401/403、429、异常跳转、TLS 分别分类。到达 429 时尊重 `Retry-After`。域名出口、证书与有效接入方式需按实际部署验证。公开页面的 200 与单个请求成功只证明对应请求结果 | 固定 origin/端点，保留 TLS 校验、无重定向、无代理环境继承和受控 Worker 出口。禁止凭据代用、镜像转发、切 IP 重试或改变请求方式绕过限制。Web/Beat 不直接出网。出口、解析和访问异常明确归因。 [运输实现](../backend/collection/adapters/transport.py) · [既有出口运行说明](operations/CNEMC.md#验收项目与出口) |
| 项目运行保护 | `.env.example` 与 `settings.CNEMC_MODE` 默认为 `off`。`cnemc.fetch` 现只在 `limited/periodic` 发实源请求，`CNEMC_FIXTURE_HTTP` 走专用 F 入口。旧模型另有 `UseGrant`、端点—行—日期检查、`validation_allocation`、Job 累计额度及多阶段上线审批。这些属于应用内部制度 | 改为简单来源与产品的运行开关、实际范围、可用采集计划。默认关、按需人工核验与常规定时可保留为运行机制。删除逐用途发权、累计试验份额和固定 168 小时的旧生产验收。真实外部有明示间隔或配额时，用公共限频和停止配置直接遵守。PG 保留技术性请求预留、时间和失败原因。 [准入](../backend/collection/admission.py) · [旧清单](operations/CNEMC.md#登记与运行) · [环境模板](../.env.example) |
| 未验证接口能力 | 历史单次样本中的 338 城、1,601 站、23 小时、14 日均只记录当时可见情况。A07/A10 等价、A03 全量城市有效、A08/A09 长期回溯、A02 指定日期、全国全时同一标准、城市置信名册及站点坐标系都缺相应证据 | 通过日后小范围取证、实测报告和有依据的档案补齐。能力落地前保留明确空槽与未知信息。收据以端点、时次、样本和用途范围为可验证单位。 [端点映射](design/CNEMC_ENDPOINT_MAPPING.md) · 历史回执 |

来源或数据集采用版本化资料卡，记录发布者、源地址、署名、证据引用与核对日期、适用于当前场景的限制和实际启用范围。采集或导入 Batch 固定关联当时所依据的资料卡版本，目录及事实的产品身份继续独立。历史北京 C 单独登记原精确读边界，迁移不会为这 7 条观测推导新的用途。仅有地方或单城取得范围时，选择该城端点。A01/A02/A07/A10 请求返回全国整包，响应过滤用于本地投影与负载控制，收包范围仍须满足实际使用条件。保留请求计数、时间、端点代号和不可复原错误码。需要保留原始材料时使用场景明确的私有路径和保留期限，默认不保存上游响应，HTTPX/httpcore 的请求细节日志继续关闭。已有证据原件可据需复核，候选方案无需录入审批链。 [现行限额与出口](operations/CNEMC.md) · [传输日志策略](../backend/collection/adapters/transport.py)

## 4. 采集批次、调度与恢复

### 优先级与频率

1. 启用符合实际范围的 A01。按 `Asia/Shanghai` 小时安排一次全国包，整点后约 25–30 分钟可作首轮本地调度参数，实际值按试点回执中的源时次和抓取时刻调整。记录目标观测时刻、真实 `TimePoint` 和取得时刻。按观察到的发布时间延迟选择偏移，至少记录 `source_lag`、空窗、成功率和实际请求数。
2. A03 从少量已核源城市代码的试点城开始，A05 只对有明确页面或研究需求的城市定时获取。每个启用城市每小时至多安排一次同端点常规读取，结合滚动响应重叠决定是否降低 A05 的频率。将这些城市任务错峰进入同一来源配额。浏览器刷新只查询 PG。
3. A07 可整包运行时每小时取得一次，优先积累全国站点。A04 用于有城市范围、无全国包范围的场景。启用两种模式前根据城码与站址期排除重叠定时请求。A04/A07 与 A08 的产品和版本独立保存。
4. 日产品用独立的日历任务或现有文件导入入口。A02 每日一次，发布时间依据首批实证设置。A06 优先对试点城市每日一次，缺报恢复复用单次滚动窗口。为 A02、A06 分别增加 D 端点契约和按地方日计算的 Job 窗口，复用 `normalization.valid_selector` 的 D `daily/local_daily` 约束，明确日最大 8 小时 O₃ 与五项日均的统计量元数据。深圳 D 可复用 `register_shenzhen_daily` → `import_shenzhen_daily` 的本地文件导入路径。已核两个地方日所在的隔离实例和暂存均已清理。将来取得文件、常规导入、持久保存或答辩展示，应按各自实际使用范围核实并保留署名。A11/A12 低频手动初始化或按变更维护。 [日报导入](../backend/observations/shenzhen_daily.py)
5. 定时预算优先现行 A01 → 主站点任务 → A03 → A05/D → 恢复。来源初始用单并发，最小间隔和滚动上限按来源实际条件以及试点数据设置。小时请求预算按 `A01 次数 + A07 次数或 A04 城数 + A03 城数 + A05 城数 + 分摊的 D 请求 + 重试/补采储备` 计算。还要校验整个队列能在当前发布窗口处理。若尝试在 30 分钟内逐个更新 338 个城市的 A03，仅常规请求就需平均约 5.3 秒内完成一次，且尚未计入其他端点和退避。全国覆盖先由整包 L/S 提供，C/T 覆盖按实际预算、延迟和来源范围逐步扩大。限制预算时公开 C/T 的实际覆盖，在 M01 继续呈现能可靠使用的 L。

**本机试点算例。** 假定实际来源范围涵盖该组任务，且没有更紧的外部频次要求，首轮可取 `max_concurrent=1`、`min_interval_seconds=60`、`period_seconds=3600`、`max_requests=12`。1 次 A01、1 次 A07、3 城各 1 次 A03 和 A05，合计 8 次，余 4 次供退避后尝试或补采共享。A04 按城替代 A07 时重算预算。所有进程共享同一个来源计数，收到 `Retry-After`、触及预算或实测延迟过大时顺延或缩小覆盖。上述数字是可调算例。源方更严的限制优先，不能据此启动实采。

当前 `services.scheduled/reconcile_due`、`tasks.execute_run/reconcile_due`、单 Beat、PG 行锁与 `WorkWindow` 唯一键可复用。当前最新包只在 `end - HOUR <= now < end` 范围内取得，T 用与目标绑定的近期 24 小时窗。启动或重启后按持久时钟推进，过时最新包请求记过期或漏采，留下原因。`cnemc_jobs.ensure_schedule` 的重复时钟与重叠 S 模式约束是节流和正确性要求，随简单调度保留。定频仍应让窗口、计划生效边界和已跨过的小时可核查。 [调度](../backend/collection/services.py) · [可获取窗口与预算](../backend/collection/admission.py) · [CNEMC Job](../backend/collection/cnemc_jobs.py)

### 失败与回补

| 场景 | 实施行为与证据 |
|---|---|
| 连接超时、瞬态网络或 5xx | 仅在目标仍可取且来源还有预算时有限退避重试。现有 `MAX_ATTEMPTS=3`、`MAX_DELIVERIES=8`、租约 60 秒和执行期限 10 分钟可作起始配置。`HTTP_DEADLINE=15` 秒，库传输重试为 0，重试统一交给 Job。保留 `unsent/possible/responded` 以处理已派发但结果不确定的请求。`possible` 消耗来源预算，避免超量。PG 发生可重试写入失败时，优先恢复本地工作进度。丢失内存响应且可取时才再抓取 |
| 429、401/403、异常跳转或 TLS 失败 | 走来源暂停。429 记录 `Retry-After` 并把下一次执行推迟到约束之后。持续禁止或 TLS/契约异常由操作员重新核对来源和运行配置。接口结构变更只暂停受影响产品，已存数据按原条件继续展示。网页提供陈旧时间和失败原因 |
| 同小时新包未发布、返回旧时刻或部分字段缺失 | 仅保留符合该窗的真实观测。符合目标窗的可用字段照常入库，记录质量和覆盖。窗内允许一次受限确认时，仍遵守来源预算与尝试上限。过窗后记录缺槽或部分覆盖。一个旧 `TimePoint` 的最新包仍属于旧时刻 |
| A10 补 A07 | `cnemc_jobs.anchor/exact_available` 目前取最近有效且带 Receipt 的 A07 发布锚，锚新鲜期小于两小时，候选回看至多 23 小时。确认等价后沿此有界策略，独立设置回看和扫描上限。按 `recovery.scan_gaps` 游标先恢复接近可取边界的缺槽，每候选整点只安排一组有界尝试。先验证整包每行精确时标，同一目标写原 S 窗。空数组保留缺槽，错槽整包拒绝。未知应报名册时仅确认明确采集失败的窗口，避免扫遍不明历史。已上报的无效/争议与缺报分别记录 |
| T/A06 滚动范围内补入 | 每次请求核实各行自己的整点或源地方日，按各自产品写入，重叠交给幂等与修订。A05 对应 T，A06 对应自己的 D 明细产品。关联展示可以提供另一产品的数值及时间选择，原产品缺口保持可见 |
| L/C/S/D 超出已确认回看 | 依靠持续积累或有证的独立历史交付。L/C 常规端点当前无可验证的任意日期查询。Quotsoft、WAQI 的元数据与使用条件按已有调查记录为线索。正式档案需验证产品、原始标签、对象身份、标准和使用范围。UCI H 使用独立的数据集身份与统计范围 |

校验 Worker 重启、消息重复、队列拥塞、429 和短暂断源时，分别观察请求计数、窗口状态、当前修订、每个 `batch/ordinal/rule_version` 的回执唯一性和重新读取。只有新自然时次实际到报才增加已积累小时数。 [恢复扫描](../backend/collection/recovery.py) · [执行与重试](../backend/collection/services.py) · 现行补采验证

## 5. 解析、入库与地理身份

### 字段、窗口和质量

- HTTPX 保持单次流式请求、TLS、固定 JSON MIME、响应体和行数上限，保留重复 JSON 键、深度、数字长度与必需字段保护。将坏行原因、`outside_target`、`identity_unresolved` 等映射为质量或任务状态。单对象 A03 缺身份/时间无法入库。数组中能可靠识别的行可处理，整包结构异常或精确补采时标混入则拒绝，避免把错误时次当作部分成功。 [传输](../backend/collection/adapters/transport.py) · [线格式](../backend/collection/adapters/wire.py) · [正式小时投影](../backend/collection/adapters/cnemc.py)
- A01–A04 历史无偏移标签按 `Asia/Shanghai` 解释，ISO 带偏移换算为 UTC。A05–A10 历史见 `/Date(ms)/`，按 UTC 毫秒解码并恢复源地方时或地方报告日。每端点以实证确认允许的表示。观测或地方报告日、计划执行、实际取得、源独立发布时间分别保存。源发布时间/可信修订序号缺失时留空。小时左右边界不明时保留 `hourly_label_unspecified`。日报使用 `local_daily` 和源地方日期的半开 `[D,D+1)`，A06 的五项日平均及 O₃ 日最大 8 小时分别登记。 [规范化](../backend/observations/normalization.py) · [历史字段投影](design/CNEMC_ENDPOINT_MAPPING.md#字段投影与质量规则)
- `Decimal` + 单位白名单。AQI 无量纲，L 的六项 `*Level` 是级别。C/S 的 CO 为 mg/m³，其余五项为 µg/m³。小时 O₃ 取小时主列。处理空、`NA`、`/`、低于检出限（如 `<3`）、0、非法值及显式缺字段各自的质量语义。可输出合法的实际读数和源描述。查明适用产品和地方日期的来源证据后赋 `HJ633-2012` / `HJ633-2026`，无适用证据时为 `unknown`，在前端用中性样式、源描述与版本提示。全国统一排行、AQI 颜色和全国优良比例使用单个已知可比系列。2026 年 12 月 4 日历史公开说明指向 GB 3095—2026、HJ 633—2026，可作为后续按产品确认适用期间的证据之一。 [归一化规则](../backend/observations/normalization.py) · 历史发布说明核查
- 保留 `writer.manifest → chunks → commit_chunk`、`revisions.apply_observation` 及 PG 事务。每块绑定目标窗、拥有者和 Run，写入 Batch/Receipt、质量事件、城市或站址期的逻辑键与当前/待审修订。逻辑键保留产品、对象（站点为 `SiteEpoch`）、时刻/地方报告日、统计窗口、指标和标准系列。同内容重放不增加当前事实，可信更新的未变化值仍推进源水位，迟到旧版本不回滚，无序冲突留候选。默认查询使用可读当前修订，统计以有效可比样本为分母。内部治理可以标注、隔离、复核及凭证据形成审计记录。 [写入链](../backend/collection/writer.py) · [修订](../backend/observations/revisions.py)

### 目录缺项与部分成功

- 前置校验目前会把目录完整性变成全国请求门槛。`cnemc_jobs.resolved` 在任意所选代码未解析时抛出 `identity_unresolved`，`expected` 在配置显式名册时调用它，`scopes` 在 `mode=include` 时按选择集调用它。`mode=all` 且无应到名册允许未知 E。建议将行政目录、采集覆盖、应报名册分开。固定整包端点按来源允许范围运行。只有完整可核的独立名册提供 E，目录未齐时继续拉取允许的整包并记 `E=null`。按城任务依赖唯一可核的源城市代码，缺请求参数时仅跳过对应城市。 [前置目录检查](../backend/collection/cnemc_jobs.py)
- 现行 `writer.manifest` 通过 `identify → catalog.resolve/resolve_city` 发现未知代码、归属不符、跨身份期时会跳过 L/S 的该行，C 单对象错误会失败。现行问题集合按错误码汇总。V4.0 保留逐行隔离，并记录端点、批次、观测时刻、未解析数量和适用范围内可记录的源标识码，供目录复核而无需保存原响应。`cnemc.parse` 目前对数组中的非对象抛 `invalid_row`，可将普通 L/S 的单条异形行改成跳过并计质量事件。A10 的整包精确时标校验仍失败闭合。`write_cell` 的二次身份检查继续保护目录并发变更，发生冲突时用单元回滚或重建受影响分块保留有效同伴。 [正式线格式](../backend/collection/adapters/cnemc.py) · [逐行识别及写入](../backend/collection/writer.py) · [时态目录](../backend/observations/catalog.py)
- 处理前可按已核 A11/A12 目录和源标识期批量对照。可靠的新城站自动建当期目录，歧义、归属冲突或疑似迁址记为质量问题，该小时其余可识别对象继续入库。身份补齐后优先使用可取的原产品窗口或有范围依据的原批次，超过上游能力的时次保留缺口。后续混合整包用例同时加入已确认与未知城站，核已确认行有 Receipt、未知行有质量计数、页面和统计分母只用相应有效对象，并验证未知站点不遮蔽同城既有 C/T/D。

### 城市、站点和地图

1. 首次接入可先导入可用目录，再对公开导航做低频核对。空目录时可先为 A01 从范围允许的 A11/A12 或已核实的本地目录取得唯一城码与全称，按证据日期开启当前代码期。即使导航未取到，第一包 L 中唯一且无冲突的有效源城码和全称也可自动建立观测当期的目录。无需逐城市审批。首次观测只能证明该时点出现，不能倒推历史代码期、独立名册或地图点位。如果本次只有无法核证的身份，则显示未知身份计数并保留可补条件。导入后，通过具备获取范围的 A11/A12 导航，或后续 A01/A03/A07 的源代码与源全称复核。`City` 作为内部稳定 ID，`CityIdentifier` 保存源代码、名称证据及生效区间。A04 按对应有效城市全称请求。未知或与既有名称冲突的源标识码暂进目录核查，已解析其他城市继续入库。历史区划或码映射需有同期证据。历史应报名册取同期有据的名录，观测包仅提供实际上报范围。
2. `StationIdentifier` 用源站码和有效期关联 `Station`，`SiteEpoch` 保存所属城市、站址及有效区间。首批 S 的站址期可以批量导入。复用 `registration.catalog` 的目录约束，从有出处、有效期覆盖目标观测的站点名册取得站码、站名、所属源城码和站址依据，按来源幂等登记。A07 收包后交叉核非零 `CityCode`、站码和当期站名。首见站有当期无冲突的源站码、站名和明确所属源城市时建立当前站点与观测所需的当期站址记录，坐标可空。缺失或相互矛盾的归属单独记质量问题。A04 的 0 与 A08/A09/A10 的无城码从已核站码和站址期解析。迁站建新站址期。缺可信关联的站记录进入质量队列。A07 坐标需核来源 CRS、精度与有效时段，已核的点才进入空间应用。 [模型](../backend/observations/models.py) · [目录解析](../backend/observations/catalog.py) · [适配器身份解析](../backend/collection/adapters/wire.py)
3. **BG-002** 复用 `national_places.verified_place/map_points` 和 `CityIdentifier.map_place_id`（迁移 `0020`）。历史上冻结前端演示拥有 46 个 Natural Earth ID，后端已核对其中 39 个候选点与公开区划代码、名称。`city_places_ne_5_1_2.csv` 是代表点目录。第一批真实 A01 到报后，以当期源代码、名称、标识期与稳定城市 ID 对照候选，明确绑定。北京 `110000` A03 的已证源码可协助比对，地图值来自同刻 L。逐城市记录已映射数、观测城市数、未知坐标和歧义的原因。新增点同样核对几何及源身份。 [点位身份证据](sources/GEO_CITY_IDENTITY.json) · [地图逻辑](../backend/observations/national_places.py) · [身份期迁移](../backend/observations/migrations/0020_cityidentifier_map_place_id.py)
4. 底图 Natural Earth 1:50m Shaded Relief Basic 2.0.0，候选点 v5.1.2，分别保留来源、版本与公有领域说明。复用同源 WebP，`OGC:CRS84` 经度在前。范围 `[73,3,136,54]`，实际图像 `1008×816`，归一化 `(lon-73)/63` 与 `(54-lat)/51`。定位以实际图像内容框为准，计入 CSS `contain` 留白。API 返回 `geometry_version`、`snapshot_version`、ID、源归属与当前 AQI 修订。全国页用 `home=1&map_limit=400&map_version=points-v1` 取图点，列表页游标不决定地图集合。点位超限披露 `has_more`。按真实 A01 到报全集逐项检查并扩展合法点位目录，计数分别给出观测、映射、未定位、输出、截断。超过接口上限须明确披露。已观测未映射的城市继续显示于列表。正式验收用真实 L 同批点位、点击下钻、榜单/列表同 ID 与同修订，分别验证未绑定城市、边缘裁剪和部分覆盖。 [资产计算](sources/RELIEF.md) · 同源 HTTP · [API](api/v1.md)

## 6. 读服务与页面接入

`collection.services.wake_scanner` 登记每 5 秒一次的对账任务。单 Beat 经 Redis 投递 `collection.reconcile_due`，Worker 调 `reconcile_due → scheduled → register` 将到期业务窗和 Run 登记在 PostgreSQL。手工入口从 `register` 进入。两条路径均由 `enqueue` 在事务提交后调用 `publish` 投递执行任务。执行 Worker 走 `tasks.execute_run → services.execute`，先 `claim/reserve`，再由适配器取得并解析数据，事务写入修订、质量事件和回执。Django 从库中提供 JSON，Vue/ECharts 据此渲染。5 秒是本机对账间隔，外部请求由 Job 到期时间及源级预算决定。 [调度与投递](../backend/collection/services.py) · [Worker 任务](../backend/collection/tasks.py)

管理者用 `/api/v1/admin/collection-windows/{id}/` 和 `/api/v1/admin/collection-runs/{uuid}/` 核目标、状态、接收格、部分失败、有效观测及适用 Receipt。用户界面为每块数据分别处理有值、缺测、标准未知、部分覆盖、陈旧和来源范围等状态。一项来源关闭或范围待核仅影响依赖它的读路径，例如 C 仍可读时正常显示七槽，S 或独立 D 显示各自状态。查询图表、表格和导出使用统一的产品、版本、时间参数与结果集合。 [后端路由](../backend/config/urls.py) · [API](api/v1.md)

| 页面 | 可复用读路径与最小接入 |
|---|---|
| M01 全国总览 | `GET /api/v1/overview/national/` 已有同刻 L 列表、排行、摘要及可选点位。封版真实客户端送 `home=1,page_size=100,map_limit=100` 与已实现的筛选/聚焦/分页参数，地图尚缺 `map_version=points-v1`，正式页面保留地图/趋势待联调提示。将现有地图、趋势视图接后端真实 DTO，保留素材比例、布局和交互，F 继续单独运行。 客户端 · 正式首页 |
| M02 城市详情 | `GET /api/v1/cities/{city}/` 取 C 七槽，`/cities/{city}/trend/` 取 T 24 槽，`/cities/{city}/stations/` 取对应 S 目录。C/T/S 分别使用各自产品链接、选择时刻和数据状态。T 图缺槽断线，C 有值仍显示。独立日报卡当前写死「暂未开放」，最小适配为按同城 D 发现提供地方日精确读或进入 M06。 封版请求 · 城市页 |
| M03 站点详情 | `GET /api/v1/stations/{station}/` 返回指定 S/H 对应站址期及站点历史入口，`GET /api/v1/observations/query/` 按原窗取时序。站址、产品、源地方时、窗口和质量保持在图表及表格中。按所选观测时刻的站址期解读历史，已有退役期继续可读。 站点客户端 · [站点服务](../backend/observations/s04_station.py) |
| M04 对比、M05 研究统计、M06 查询 | `GET /api/v1/catalog/objects/`、`/catalog/series/`，`/observations/current/`、`/observations/query/` 和 `/analysis/{action}/` 保持产品选择、版本显式和 SQL/服务端处理。比较按兼容观测与共同有效槽。D 首先接现有地方日精确读，正式 D 批量历史和导出在已有契约扩展时单验。 页面—API 映射 · [后端契约](api/v1.md) |
| M07 个人资源、M08–M10 管理 | `/api/v1/me/exports/` 保留个人附件、CSV 域标识、来源署名、观测时刻/报告日、窗和修订口径。已存的可导数据可走现有结构。实际无转让或导出范围的来源不生成原值附件。采集、质量、运行页继续用现有路由和角色，收敛对来源审批状态的提示字段。页面需看得出来源停用、设备/传输故障及缺观测的差异。 研究客户端 · 采集客户端 |

**BG-003** 复用 `s04_national._hourly_shares` 与 `GET /api/v1/overview/national/hourly/`。现有接口以同一产品、同一已知标准、同一小时口径和 `[start,end)` 源地方整点工作，单次最多 24 小时。每槽用该时次有效、可判级、可比较的城市去重数作分母，以其中 1/2 级城市数作分子。分母为零则 `ratio=null`，标出 `no_data` 或 `no_comparable`。`expected` 用可证的应报名册，未核实为 `null`，覆盖标 `unknown`。名册有证时分别展示预期与到报、可比覆盖。保留同屏列表中未知标准的描述性读数。当前 `method=platform_authorized_comparable_cities` 是既有契约标识，候选版可保留为兼容字面量再按共享契约同步，统计意义以公式及实际范围说明为准。前端按槽直接画点和断线。 [逐小时服务](../backend/observations/s04_national.py) · F SQL 与 HTTP 对账证据
