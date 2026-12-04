# BG-029 内部质量治理验收

2026-12-04 运行 `s06-93892f7a51de` 在隔离 PostgreSQL、真实 HTTP Session 和 CSRF 校验下通过 10 项定向测试，运行保护通过，临时资源已清理。代码快照摘要 `0711562a55c205fd52c8eee823bac9b0f99534a12f675cf6e563f7fdf4ecb79d`。原始测试收据位于本机 `tmp/s06-evidence/s06-93892f7a51de/pytest.json`，隔离和清理收据在同目录的 `V01/result.json`。

测试通过正常导入服务写入自编观测。随后仅在隔离库将测试 Product 切至正式域，以验证正式 HTTP 分支及持久化状态。测试按 F/I 记账。

| 范围 | 结果 | 证据 |
|---|---|---|
| 正式域审阅、隔离、结案 | PASS | 两名具裁决权的非超级管理员及一名仅审阅账号分别登录。认领、重复请求查同一回执、持有隔离及结案分别返回预期状态。其他审阅者或陈旧版本结案返回 `409/precondition_conflict`，仅审阅账号写操作返回 `403/permission_denied`，撤权后读和重放返回 `404/not_found`。 |
| 普通结案与争议数据 | PASS | PostgreSQL 保持当前修订、来源水位、资格版本及待裁候选。HTTP 统计回到原窗口核得 `O=1`、`V=0`。账本只有认领、持有隔离和结案三条内部动作，`QualityDecision`、`CandidateClearance` 均为空。 |
| 正式域更正和站址签发 | PASS，拒绝路径 | 正式事件详情只给内部动作。两个此前可验证的 F 签名用于正式域时均返回 `403/mapping_evidence_mismatch`。正式站址预览及提交有效 F 迁移签名均返回 `403/directory_evidence_unavailable`，站址期和站址治理账本保持原状。 |
| F 域有据更正、版本和导出回归 | PASS | `test_s06_quality.py` 验来源序列、水位、完整争议候选、并发认领、精确读失效和旧下载票 `409/input_changed`。`test_s08_receipts_session.py` 验映射更正和站址动作的双范围权限复核。 |
| 正式来源签发 | NOT RUN | `quality_governance.correction_evidence`、`mapping_candidate` 及 `catalog_governance.registered` 当前仅接纳登记的 F 规则。正式签发还需逐来源确认签发主体、候选、对象、适用范围、源版本及撤销证据规则，取得受准样本后再测授权更正、过期、错对象、精确读和附件失效。 |

复验命令

```sh
.venv/bin/python scripts/verify_s06.py pytest \
  tests/test_r08_quality_governance.py \
  tests/test_s06_quality.py::test_v06_watermark_content_and_precise_ticket \
  tests/test_s06_quality.py::test_v07_complete_evidence_clearance_and_closed_unordered_conflict \
  tests/test_s06_quality.py::test_v08_v09_mapping_scope_and_exact_read_invalidation \
  tests/test_s06_quality.py::test_phase02_two_claimants_get_one_action_and_owned_receipt \
  tests/test_s08_receipts_session.py::test_quality_correction_rechecks_both_scopes_of_signed_original \
  tests/test_s08_receipts_session.py::test_station_change_requires_both_directory_scopes
```
