# BG-002 同源地形底图 HTTP 与镜像收据

2026-12-04 本地隔离验证。底图源文件、裁剪、经纬度转换和许可见 [GEO_NATURAL_EARTH_RELIEF.md](GEO_NATURAL_EARTH_RELIEF.md)。

## HTTP 回归

- **PASS** — `s06-303294d3802f`，冻结源码 SHA-256 `06ec66eb8d9fe7ad71e592f0c465f08ea8745cb4f065bfe80ee167e3ec2ac0e1`。专属 PostgreSQL 16.16、独立网络命名空间、真实 WSGI 回环 HTTP 和数据库会话。使用自编 F 一城一时观测，运行 1 项，清理完成。原始收据位于 `tmp/s06-evidence/s06-303294d3802f/pytest.json` 和 `V01/result.json`。
- 匿名 `GET /api/v1/national/map-assets/ne-relief-2.0.0-v1.webp` 返回 200、`image/webp`、`public, max-age=86400` 和 125,400 字节。RIFF/VP8 头读取为 1,008 × 816，完整响应体摘要与生成清单一致。`HEAD` 返回相同长度且响应体为空。匿名 `POST` 返回 405，`Allow: GET, HEAD`。
- 登录后，`home=1&map_limit=2&map_version=points-v1` 在城市点位响应中返回同源根相对 URL、经纬范围 `[73,3,136,54]`、轴序、`OGC:CRS84`、宽高、制品摘要、来源版本 `2.0.0` 与公有领域署名。含观测的 DTO 保持 `no-store`，匿名读请求返回 403。只请求 `home=1` 时无 `map` 字段，仅添加旧 `map_limit` 时返回原三字段空地图。
- 初次运行 `s06-d4f2ca846a2d` 的 pytest 默认 `localhost` 在无解析器的沙箱产生 `gaierror`。测试改为按现有隔离运行器模式显式绑定 `127.0.0.1`，第一轮修复 `s06-c442c0e869a1` 和最终含 405 的复验均通过。
- **PASS** — `s06-0a557f291947` 在冻结源码 `f02bac5a98efed2f3548f32a6e705ae5b99830c03c96fa734efd8a109c6e5cdf` 上合跑底图 HTTP、全国发布、地图留存及 OpenAPI 契约 16 项，隔离资源已清理。该结果对应运行时快照，期间其他专项继续修改工作区。

```sh
.venv/bin/python scripts/verify_s06.py pytest tests/test_r08_map_asset.py
```

## 镜像与源码交付

- **PASS** — `docker build --pull=false --network=none` 使用仓库 Dockerfile、固定基础镜像和锁定依赖，`collectstatic` 完成。临时镜像摘要 `sha256:8325c07a41f7b4632ddd5440bb4ee0efe42907f9702486880e81bc20256ea2cd`。在 `--network none` 容器内以镜像默认用户读取三项资源，并在回环 WSGI 从实际路由取回 WebP。构建快照覆盖打包和 GET，随后追加的 405 验证见最终 HTTP 回归。专属容器与镜像标签均已清理。
- **PASS** — 镜像内解析 39 个城市点，全部位于栅格边界内。北京和上海均通过代码、名称和 Natural Earth ID 交叉校验。HTTP 响应体与镜像内文件逐字节一致。
- **PASS** — `.dockerignore` 逐项放行三项资源，`scripts/s07_handoff.py::source_files()` 将其纳入源码交付文件与摘要。Ruff lint、format 与 diff 空白检查通过。

| 路径（`backend/observations/data/`） | 字节 | SHA-256 |
|---|---:|---|
| `city_places_ne_5_1_2.csv` | 2,260 | `6ce13faaee530700bdf4db53cc097b14966f69d9e64addb5af2737f512a17540` |
| `national_relief.json` | 1,362 | `cdd567a50d097fc1edfd5786b3f18057c59001aad479151313608fee2d6835a1` |
| `national_relief.webp` | 125,400 | `0298a960695c28771352ba75a7b613e2229162df083f39d9164fe0941ea2af84` |

正式 CNEMC L 样本和前端地图页面验收均为 **NOT RUN**。
