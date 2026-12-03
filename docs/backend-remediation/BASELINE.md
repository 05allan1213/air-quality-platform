# 整改前基线

| 仓库 | main / tree | 初始工作区 |
|---|---|---|
| air-quality-platform | `ddf2ff3436119eb865bc864a76ddc5bb0908c1df` / `c08d4a328d4225f460f161493b276d3703abf19b` | index、跟踪与未跟踪文件均干净 |
| air-quality-frontend | `93b41162858c09fa73ffa1c31a4b0747ca416d6b` / `bb0853835946b4627d42064af1be132c2287326d` | 同上 |

这两棵树与 `../audit/07_FRONTEND_FREEZE.md` 最终封版表相符。正式路由、页面与数据消费在独立前端仓库。整改前的后端 `README.md` 仍指向已移出的 `frontend/`。当前入口改为相邻前端仓库和本次联调移交。

| 输入 | SHA-256 |
|---|---|
| `../audit/06_COMPLETENESS_AUDIT.md` | `5239a34521da9c3dc8aa34001594b6bdbe9eadfc8a03b11e2a813aa960a48900` |
| `../audit/BACKEND_GAPS.md` | `a0f7bc5f86d3bc46770797800d44e423c2ca17463999cae723c2a689cd4ac8a1` |
| `../audit/07_FRONTEND_FREEZE.md` | `252bddbe18b7c13d6083fb35c1210e2be56bbb4fbdde3b728e917d4a464fef46` |
| 双仓 `api/openapi.v1.json` | `920e8ec4bbebb9ea10d9f22a021a21a823f6929a5c73507b9e581a291ffa4257` |
| 双仓 `CONTRACT_BASELINE.md` | `1cc32219d74b6e4984ee2fc8097dc2e8d9cc2308b1c5f5a8e4971d35ede1892a` |

主要依据为两份 `docs/design/` 总体方案、`docs/frontend/PRODUCT_DECISIONS.md`、上述移交表和冻结前端的 `docs/{PAGE_REQUIREMENTS,BUSINESS_RULES,API_CONTRACT,PAGE_API_MAPPING}.md`、`DESIGN.md`、实际路由和请求。当前协议为 `v1-phase07-contract`。旧报告中的 BG-009 同账号新会话、RS-07 汇总读权、两端机器规格差异在阶段 07 已有后续决定和代码，按当前版本复验。

## 运行基线

`ddf2ff3` 的全套隔离 pytest（`s06-9db3d546c1f9`）697 PASS、0 FAIL、33 项因缺独立恢复目标/保管人未跑；专用 `s06-95965814e7bf` 对应 33 项全部 PASS。两轮临时资源已释放。历史的 244 项封版定向回归与 690 项独立交付结果分别属于各自原始运行。
