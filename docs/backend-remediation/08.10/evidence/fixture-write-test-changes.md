# 08.10 自编 F 写入和治理测试迁移

| 原用例或断言 | 停用原因 | 现行验证 |
| --- | --- | --- |
| `test_observation_revisions::test_revoke_wins_against_a_writer_already_waiting_for_product_lock` | 写入不再查询逐用途许可或许可撤回。 | 保留 PostgreSQL 锁等待和无部分写入断言。等待期间移除写入者实际具名权限，验证后续检查拒绝。 |
| `test_observation_revisions::test_code_scoped_write_cannot_replace_key_established_under_another_code` | 代码级许可条款不再是写入边界。 | 保留跨代码写入、既有逻辑键不变、无额外 Batch/Event 的断言。另验有资料卡的 F 不能接管没有版本来源的旧键。 |
| `test_s06_quality::test_v07_mapping_requires_retained_original_and_review` | 不再通过逐字段 `review` deny 控制同一用途。 | 具名权限缺失时不生成映射建议、不执行旧令牌。重复原始回执即使操作者持有权限也不能成为有效来源。 |
| `test_s06_quality::test_v08_mapping_does_not_restore_an_unretained_original_time` | 逐字段保留 deny 已退出，缺失原始值仍不能由显示值补造。 | 直接构造原始时标缺失的自编输入，检查修订前后均未补造原时标，有显式派生回执。 |
| `test_s06_quality` 的非法请求与证据可见性两例中的逐用途 deny | 产品许可行不参与活动治理。 | 除去事件的批次和回执，验证不可见目标和不存在目标返回相同结果；保留 CSRF、身份、非法 JSON、无治理写入断言。 |
| `test_s06_catalog::test_v08_directory_disclosure_and_independent_disposition` 中两次撤回触发清理的断言 | 不再按逐用途撤回擦除历史目录或审计。 | 保留跨源提案拒绝、限定范围的变更披露及无原始标签泄漏，验证同源和独立源的审计边界、标签固定来源和旧站点标识保留。 |
| `test_observation_access` 的授权条款匹配、有效期及撤回用例 | 逐用途判定已退役。 | 精确读取继续检查自编数据空间、当前账号和研究权限。贡献批次标红后，显示与研究都返回空结果，原修订记录仍在库。 |
| `test_history_policy` 的归档计划和逐用途撤回用例 | 暂存清理由 `expire_stages()` 处理，采集证据按批次来源复查。 | 验证待执行导入被终止、暂存文件被清理、混合批次保留未绑定问题的范围，且来源失效后隐藏问题。独立站点的映射冲突仍保留两个修订。 |
| `test_v4_observation_evidence`、`test_v4_historical_beijing`、`test_v4_quality_lineage` 的零授权断言 | 旧许可保全在 PostgreSQL 归档表。 | 直接从归档表计数。 |

以上只替换退役机制的断言。继续保留源修订水位、隔离候选、局部映射、双事务竞争、提交失败回滚、导出、站址区间和审计。首轮 PostgreSQL 回归 `s06-e6c4d69bf5e2` 发现派生映射、候选证据和目录变更仍需共用查询适配。


## 隔离 PostgreSQL 复验

| 收据 | 结果 | 验证范围 |
| --- | --- | --- |
| `s06-e04c6eec4ff0` → `s06-2b2676425e42` | 反例 `FAIL`，修复后目录 `6 PASS` | 拒绝同来源中绑定不同数据集资料的迁址城市代码或复用站址。预览固定目标资料、时态范围和证据。 |
| `s06-367b2d83e555` → `s06-09ae30a42297` | 反例 `FAIL`，修复后 `2 PASS` | 拒绝以另一小时的同值替换映射回执的原始贡献。重验缺失源时标的映射，保留其缺失状态。 |
| `s06-f333959d453e` | `55 PASS / 11 FAIL` | 运行修订、质量、目录和 S08 审计/回执共七个测试文件。研究统计已计入合法映射结果。常规当前读取与冲突候选证据各有一项失败，S08 另有九项失败。 |
| `s06-d90b6d978108` | `30 PASS / 1 FAIL` | 质量、目录及 V4 来源血缘三文件。更正提交前查验结果修订。仅冲突候选批次的管理证据链接仍返回 `403 use_denied`。 |
| `s06-2961320ab461` | `73 PASS` | 修订、质量、目录、V4 血缘、旧北京、深圳和站点目录。 |
| `s06-5a2acd4c1a79` | `3 PASS` | 最终共用映射查询拒绝跨小时同值、重复原始回执及重复派生回执。 |
| `s06-863eceb5c7b3` | `13 PASS` | 深圳 D 正式治理、S07 证据链接及研究失效、旧北京边界。 |
| `s06-dc39b660a682` | `8 PASS / 116 FAIL` | 快照已冻结归档表，同时仍注册旧 ORM 模型。Django 清理时触发 `55000`，后续用例产生连带的 `23505`。 |
| `s06-000260f730c0` | `1 FAIL` | V17 查询成本的测试主体完成，Django 清理仍触发 `55000`。 |
| [`s06-3fcdc6d97795`](../../../../tmp/s06-evidence/s06-3fcdc6d97795/pytest.json) | `117 PASS` | 移除旧 ORM 模型后的联合回归，包含 F 修订、精确读、质量与目录治理、北京旧批、暂存清理、S07 合同、S08 审计和回执，以及五项 V12/V17 查询与 CSV 成本检查。 |

以上收据均通过隔离守卫和运行资源清理。实源采集 `NOT RUN`。
