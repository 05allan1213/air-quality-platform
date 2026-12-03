# 验证索引

整改前 `ddf2ff3`：全量 `s06-9db3d546c1f9` 697 PASS / 33 NOT RUN；专用恢复 `s06-95965814e7bf` 33 PASS。两个 `pytest.json` 逐 `nodeid` 集合相减，两向差集均为空。管理端真实 HTTP 契约 `s07-b-090964c4bd38` PASS，异步采集与回执 `s06-fdcbfa8be7dd` PASS。四轮隔离清理完成。F/注入故障证据，不代表正式源。原始收据位于 `tmp/s06-evidence/<run>/` 或 `tmp/s07-evidence/<run>/`。

| 整改 | 复现及修复证据 |
|---|---|
| 投递认领 | `s06-1d4815ab5147` 分别注入无认领和有认领的 ACK 丢失，前者通过，后者失败。修复后 `s06-378e8f48b5bd` 和真实 `s06-101b103b0d80` 通过。L2 追加时序及复验见下。 |
| 暂停换段 | `s07-b-9b200604c0b7` 在旧段跳过账本断言失败。修复后的两轮分别发现验证器用错 `resume_source/product` 理由码。采用既有命令构造器后，`s07-b-c83386947d2f`（source）和 `s07-b-18653a27f64a`（product）均通过，旧新两段各有准确半开范围，暂停时 Run、Window 及源访问无增加。正常换段 `s07-b-2b3a7352955b` 通过。 |
| 研究与附件 | `s06-0c1368087ebd` 的部分均值为空、零配对仍有入口均失败。`s06-9bc8652763b4` 研究及私有资源 53/53 通过，涵盖部分均值、排名、差值、旧票重生字节和撤权。 |
| 契约及诊断 | `s06-087f2f170035` 的实际拒绝/机器允许冲突及混合授权日测试均失败，修复后 `s06-378e8f48b5bd` 管理与契约 64/64 通过。L2 追加的筛选、目录及复核时钟见下。 |
| 逐时 L | `s06-9fb60e27a2d9` 21/21 通过。F 跨源地方午夜的三个槽分别为 1/2、0/1、0/0。撤去次日汇总权后保留首日，其余槽分子分母为空。`s07-b-b600225f0d09` 的 51 城 F 诊断另验 23/51 与两侧缺槽。 |

### 复核发现的定向取证

| 发现 | 整改前 | 整改后与旁路 |
|---|---|---|
| L2-R08-01-01 | `s06-885dd6b683d1` 保留最后一条已发布消息，阻塞人工重投的提交后发送。Worker 完成后 Run、诊断和本人回执均为 `pending`。此前 `s06-5f49730fd180` 因另一个 F 窗的到期重试进入同一队列中止，已在场景内隔开原故障的重试时刻。 | `s06-df398c3c164e` 三处均为 `sent`。沿用原 Run、原 Window，新增投递 0，访问 F 源 1 次，接受 7 项。另验扫描器先于回调、无消费者的发送故障。 |
| L2-R08-06-01/02 | `s06-57e7220f8f8a` 两个真实 HTTP 节点分别在不适用筛选与部分可见空日断言处失败。 | `s06-452100f9dd5c` 管理目录、窗口趋势、采集共 27/27 PASS。包含不存在、外产品和受限 Job，T 的非法指标，地方日内变更的城市代码和站址，合法零桶/整日拒绝，以及响应末尾授权变化。 |

`verify_s06.py upgrade` 运行 `s06-c414da6f4c1c`，从隔离历史 F 库升级，完成 Django `check`、`makemigrations --check --dry-run`、重复迁移和既有会话/数据核对。`verify_s07_host.py startup` 的 `s07-b-a346fe274244` 及 `offline` 的 `s07-b-6fab45c81227` 均 PASS，临时容器、卷、网络及子进程完成清理。

后续复审 L2-R08-06-03 发现有真实窗口时，C 产品支持但该 Job 未选择的指标仍会计入窗口。`s06-915ea1d71095` 复现，`s06-3d3910d8a873` 验证趋势与 Run/Window 列表，31/31 PASS。处理选择决定有资格的对象和指标，独立名录只决定 E。已选且名录外的站点或指标仍能按权进入统计范围。

## 终审诊断与回归

- 历史站址。在 `s06-e8af6d449ec8`，F 窗首已冻结的 AQI 单元在站址移入另一城市后被算成零窗。`s06-f3f1d712d7a5` 复查三种 HTTP 入口。原站 AQI 为 1 窗、E=1，同对象已选的 O₃ 为 1 窗、E=0。仅余原站 AQI 审阅权时保留部分窗，Run 列表收回。撤去最后的审阅权后，趋势 403，两个列表均为空。
- 共享窗口。同一 F Window 的两个 Job 分别存在成功响应和合并尝试。修前 `s06-e8af6d449ec8` 的响应率与按 Job 筛选的 PG 终态尝试不符。修后 `s06-f3f1d712d7a5` 对无 Job 过滤和两个单 Job 的结果以独立 SQL 复算响应率及三类时延。仅有一条 `coalesced` 尝试的第二个 Job，其 E/O/V 为 7/7/7，业务窗 1、首次观测窗 1、响应 0/1。Run 列表仅返回该尝试。
- 同一修前收据另有两个 PASS。站点目录在显式与省略 `at` 时均保持分页时点，变更条件返回 `400/invalid_cursor`。三个创建时间相同的本人收藏跨页按 ID 降序，删除游标锚点后返回 `409/page_changed`。修后隔离定向共 44 PASS、0 FAIL，PG 和临时资源已清理。源码指纹 `ac0f9e6f98604345cc86c40f9206023be15387b448cdaa64b98fed9602e1638d`。

### 最终业务源码的全量回归

| 运行 | 命令（使用 `.venv/bin/python -B`） | PASS | FAIL | NOT RUN |
|---|---|---:|---:|---:|
| `s06-a8469e2f89b6` | `scripts/verify_s06.py pytest` | 711 | 0 | 33 |
| `s06-cee355acf83c` | `scripts/s06_restore_verify.py` | 33 | 0 | 0 |

两轮的 `pytest.json`、V01 的启动和清理后源码指纹均为 `ac0f9e6f98604345cc86c40f9206023be15387b448cdaa64b98fed9602e1638d`，实际退出码均为 0。普通全量环境缺少独立的恢复目标和保管人，涉及 `test_s06_backup.py`、`test_s06_backup_preparation.py` 的 33 个节点在专用环境补跑。恢复环境使用两个隔离目标、独立角色与只读签认材料。全量未运行集与专项通过集按完整 `nodeid` 取双向差集，均为空。合并后 **744 个不同节点全部通过**。两次 `guard=PASS`、`cleanup=true`。

在仓库根执行以下命令可复核两个集合。节点排序后以换行分隔并保留末尾换行，其 SHA-256 为 `2d785ea4b8ebafc1b9b0e2bba47c0a7f33bc5d12e0edabd52b79762152516aa9`。

```sh
python3 - <<'PYTEST_CHECK'
import json
from pathlib import Path

root = Path("tmp/s06-evidence")
def nodes(run, status):
    report = json.loads((root / run / "pytest.json").read_bytes())
    return {case["nodeid"] for case in report["cases"] if case["status"] == status}

missing = nodes("s06-a8469e2f89b6", "NOT RUN")
restored = nodes("s06-cee355acf83c", "PASS")
assert missing == restored and len(restored) == 33
PYTEST_CHECK
```

## 如何逐项复核原缺口

运行收据的 `pytest.json` 按完整 `nodeid` 记录结果。下表给出可直接定位的行为或用例名前缀，对应的业务验收条件仍在唯一总表内。

| 原编号 | 检查位置与实际观察量 |
|---|---|
| BG-001～004 | `test_s04_national.py`、`test_s08_national_home.py` 对同刻全体和分页获权子集分别核等级、并列、标准、目录、独立 E。`national-{home,hours,http}.json` 给出 51 城 F 现场值。正式点位、分时发布权和真实样本见 08。 |
| BG-005～011 | `test_s07_catalog.py::test_city_station_discovery_uses_catalog_rights_without_observations` 验无近时观测的目录。`test_s04_station.py` 验站址变更、目录续页与每指标时效。`test_s04_selection.py` 与 `test_s07_exact.py` 对实际读取核游标与 Session、投影修订、失权、非法选择和报告地方日。 |
| BG-012～018、022、043 | `test_s05_statistics.py` 对应有效配对、月权重、热图、无方差和未知日历。`test_s05_private.py`、`test_s05_cost.py` 与 `test_s07_contract_user_http.py` 检查父组、方案复访、附件两域及两形态、签票/下载权限、旧票失效和空结果。正式 D 附件依 PD-06 单验。 |
| BG-019～021、023～026 | `test_s04_favorites.py` 验本人分页、冲突、裁剪与删除。`test_s04_accounts.py`、`test_s06_accounts.py` 和 `test_s08_capabilities.py` 核真实 Cookie、CSRF、具名权、账号停用与 Admin 边界。封版 SPA 的回跳、清屏和托管路径由第 09 阶段按同源页面验收。 |
| BG-027～037 | `test_s06_quality.py` 和 `test_s08_receipts_session.py` 对事件资格、签证范围、锁内版本以及命令重放。`test_s06_history_generation.py` 复查原 stage 的输入代际。`test_s08_schedule.py`、`test_s06_collection.py`、独立调度与投递运行对账原 Run/Window。正式源输入和签发责任由各来源交付。 |
| BG-038～042 | `test_s07_operations.py` 对照独立 SQL 核窗口、覆盖、尝试和源地方日。`test_s08_operations.py` 验首次有效写入、裁剪及结束时核权。`test_s07_contract.py` 核路由、方法和受控 schema。`test_s06_backup.py` 在独立恢复目标及保管人验证恢复、撤权与提交边界。 |
