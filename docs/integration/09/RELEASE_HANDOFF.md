# 第 09 阶段版本移交

**交付对象是本机现有 `aq-s09-business`，不是一套待部署的生产系统。** 源码、已运行的镜像、浏览器实际收到的 SPA 和测试报告是四种不同的版本标识。此次没有构建或替换业务产物。

## 最终版本与证据适用性

| 对象 | 最终标识 | 核对结果 |
|---|---|---|
| 后端 Git，`air-quality-platform/main` | 收尾前源码 `c88d337719999eea0cb65c2d39a793a8d3abaf0a`；历史收据提交 `c1160a5adb5f891c9b245cf5502ce51fc244f494`；**最终交付提交为首次加入本文件的提交**（下列命令输出完整 SHA） | 收尾提交只改 `docs/integration/09/`，没有迁移、代码、依赖或运行配置差异。 |
| 常态 Web、Worker | 源码 `9923f4c929c2fc4e38142814aaac7cc41f4b5ba9`；镜像均为 `sha256:43d86a7f1e1f93d1b46eea2449f509f54dd032ad27b9c78d1c35804ee239a757` | 各自核对 `backend/` 及镜像中的入口、依赖清单、OpenAPI 等共 216 文件，0 差异。`9923f4c..c88d337` **不完全是文档**：源码另有可选 `source_witness.py` 及 `services.execute` 的环境变量挂钩。正常镜像没有该增量，Worker 没有见证变量/挂载。不要为了对齐 Git 重建采集服务。 |
| 唯一 Beat | `sha256:e6b8d95e23e6c38f1585b631d9d1b67742ae2565468ad9bd0b36f075c8379d94` | 比常态 Web 早。216 文件中有 8 处读服务/契约差异（[逐路径](evidence/final-signoff.json)）；调度器、双锁、Celery 配置和心跳模块一致，实证有自然入库。**不称整镜像等价**；Beat 不向浏览器提供 API。 |
| 前端 Git，`air-quality-frontend/main` | HEAD `f919d47bf68023b8f7b4a4c4216c31383a6e06dd`；业务树 `e4a7c6e13fe10a8561c8c064b748ab3800637fec` | 后两提交只涉及说明及独立验收脚本。`src/`、`public/`、入口、锁文件、构建配置和业务 E2E 用例无变化，不做空提交。 |
| 正式前端运行产物 | `site-query-products.cdlI6e`，只读挂载；HTTP `/app/login` SHA-256 `bbc62908ff439bec044c6dfbd4c93a63123b0442a11b4f4fee3e5f41882eaae2` | 当前 real 挂载目录与 `e4a7c6e` 冻结构建的 **201/201** 个文件相符，未多出文件；文件清单 SHA-256 `2fd9046654151dcf3a92b18ae789a5a42d6ad0e1c703373b1e96ec551588324b`。不是本地 Vite 默认 F 构建。 |
| API 与数据库 | 双仓 `docs/api/openapi.v1.json` SHA-256 `3e065b0ca3c9c264c2d786e2462b13dd466b26a9677234d0fd15cf349f8b27d9` | 51 路径/68 操作逐字节相同，Web 镜像中的契约同版；`CONTRACT_BASELINE.md`、`PRODUCT_DECISIONS.md` 双仓对应副本也相同。现行 Web 对正式 PG 的迁移计划为空，`migrate --check` 退出 0；含 `collection.0015_rolling_city_reports`、`observations.0029_directory_evidence`。**未运行写入型 migrate**。 |

本机从后端仓库运行以下只读命令，既可取得签收版 SHA，也可区分日后用户的提交与本次交付：

```sh
release=$(git log -1 --diff-filter=A --format=%H -- docs/integration/09/RELEASE_HANDOFF.md)
git show -s --format='%H %s' "$release"
git diff --name-only c88d337 "$release"       # 仅 docs/integration/09/
git -C ../air-quality-frontend show -s --format='%H %s' f919d47
git status --short --branch; git -C ../air-quality-frontend status --short --branch
```

## 复用哪些回归，不复用哪些结论

- **后端**：常态产品树 `9923f4c` 的隔离 PG 全仓 `s06-cee0a04268e9` 为 **849 PASS**（原控制台摘要；不补造逐例 JSON）。含可选见证的 `e3df1fe3c7b5d7d8c64cf0c246aa828f2be5308b` 为 **892 PASS**（`s06-f530c63641f2`）；其到 `c88d337` 只新增独立页面核验器及测试，该工具提交另有 **21 PASS**。这不是在当前业务卷或交付文档提交重新运行了全仓测试。
- **前端**：`e4a7c6e` 的类型、lint、F/real 构建退出均为 0；**99 项单测、382 项 Chromium 通过**，Firefox/WebKit 对选定范围各 22 项通过。全量浏览器含 F 和 real 协议注入，不冒充 382 次实库测试。正式前端实库证据另见[流程 A/B/C](06_E2E_WORKFLOWS.md)及本轮两城定向收据。
- **性能和恢复**：已有隔离百万行 R1–R4（`s07-b-c54045da4df4`）及真实热查询；不是本次的全栈性能保证。原 F 首页警戒、研究单块增幅、部分响应/渲染时序波动和短程内存样本均保留在[原记录](08_VISUAL_PERFORMANCE.md)。本次重复全量、百万行专项、长时稳定性/内存、原 L3 **NOT RUN**。
- **证据位置**：本仓[本轮只读收据](evidence/final-signoff.json)记录时间、版本、校验和与异常。用户审核包的解包目录为工作区 `09_INTEGRATION_REVIEW_PACKAGE/`；`10_TEST_AND_REGRESSION.md` 与 `evidence/regression/` 提供原运行编号，`11_FAILURES_AND_UNFINISHED.md` 保留 U01–U31。解包 `MANIFEST.sha256` 已逐文件校验，其自身 SHA-256 为 `77c200ae582ca939278b2d836b30e7626495ba0329bbe2ffd2f84c0553b45812`。不要求取得原始响应、私有账户或整库副本才能阅读报告。

## 工作区与归档

收尾开始时两仓均无暂存：后端 7 个已跟踪修改、50 个未跟踪文件；前端 1 个已跟踪修改、12 个未跟踪文件。按审核包指纹逐件区分，没有顺手合入业务代码：

- 53 个后端历史文档/收据按审核包已交付字节单独本地提交。其中 9 份已有审核过的脱敏版本；脱敏前原件留在本机，历史失败没有删除。停点版总表和进度可从 `c1160a5` 查看。
- 17 份停用工具、夹具或其在途修订（后端 4、前端 13）均逐件留存在 **`~/.local/state/air-quality-s09/evidence/stage09-stop-originals-20261205/`**，以 `.txt` 保存原字节，不是运行入口；同目录保存上述 9 份原件。`MANIFEST.json` 记录原路径、SHA-256、模式和现行文件摘要（清单 SHA-256 `76f84e733d1b0ed5e1387112707d1a3ae26f758d92649d7bf4c6fda276b13cfb`）。三个原已跟踪的工具/测试路径保留提交版本；14 个临时文件退出活动目录。**不要把归档接入实库或恢复旧见证 Worker**。这个私有目录不是数据库备份，也不对外分发。
- 正式代码、配置和测试均无待提交修改；两个 `main` 保持本地提交，不推送。已提交的旧测量脚本也不属于日常启动步骤。四份交付文档和本轮脱敏收据为正式交付物；历史目录首页和停点进度只加现行入口，不恢复旧 Goal。

## 交给用户与第 10 阶段的边界

用户从[本地指南](LOCAL_RUN_GUIDE.md)进入项目、维持正常采集、查看积累并决定是否低频增加关注城市。用户自行负责长期运行、真机实际使用及后续是否进行答辩展示。若日后发现具体故障，记录发生时间、产品/城站、页面路径及非私密 Run/Window/Batch 编号，再定向修复；不提交口令、Session 或原始数据。**这里只移交版本、操作方式与已知限制；不启动第 10 阶段、不安排定时验收。**
