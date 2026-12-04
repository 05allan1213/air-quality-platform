# BG-002 本地地形底图复算收据

## 上游资料

采用 **Natural Earth 1:50m Shaded Relief Basic 2.0.0**。发布方说明这是基于 SRTM Plus 的灰度地形阴影，水面使用平底色。上游 TIFF 的 10,800 × 5,400 像素配有 WGS 84 经纬度 `.prj` 和 `.tfw`。归档中的 `.VERSION.txt` 标明 `2.0.0`。[产品说明](https://www.naturalearthdata.com/downloads/50m-raster-data/50m-shaded-relief/) · [上游归档](https://naturalearth.s3.amazonaws.com/50m_raster/SR_50M.zip)

发布者将 Natural Earth 的栅格和矢量均列为公有领域。本地裁剪结果在响应及元数据中保留 `Natural Earth` 署名。制品用于本地研究和答辩的地形参照，图中无行政边界、标签或空气质量数据。该矩形的覆盖范围只定义坐标换算，地图公开发布仍按项目正式范围单独验收。[Natural Earth 使用条款](https://www.naturalearthdata.com/about/terms-of-use/)

## 裁剪与坐标

`.tfw` 在两个方向均为每像素 `1/30°`，第一个像素中心为 `(-179.98333333333333, 89.98333333333333)`，行号向南增加。按 **`OGC:CRS84`** 的经度、纬度轴序，计算 `[73,3,136,54]` 外边界对应的源像素裁剪框 `(7590,1080,9480,2610)`。右、底像素边界不包含于裁剪数组。将裁剪结果从 1,890 × 1,530 灰度像素用 Lanczos 重采样至 1,008 × 816，水平和垂直均为每度 16 像素，WebP 质量参数为 82。

在 SVG 或画布中令 `(0,0)` 为左上外边缘，映射为 `x=(longitude-73)×16`，`y=(54-latitude)×16`。整数 `(i,j)` 代表数组索引时，其像素中心在 `(i+0.5,j+0.5)`。归一化布局用 `(longitude-73)/63` 与 `(54-latitude)/51`，按实际渲染图像内容框定位。使用 `contain` 留白时需把图像偏移计入像素转换。

| 城市 | 点位库 ID | 经度 | 纬度 | 输出 x | 输出 y |
|---|---|---:|---:|---:|---:|
| 北京市 | `1159151595` | 116.394201 | 39.901720 | 694.307216 | 225.572480 |
| 上海市 | `1159151605` | 121.434559 | 31.218398 | 774.952944 | 364.505632 |

两个点取自同一 `OGC:CRS84` 的 Natural Earth v5.1.2 `geometry.coordinates`。点位用于坐标验算，正式空气质量图上的观测 `city` ID 由后端单独核对。[点位上游](https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson/ne_10m_populated_places.geojson)

## 离线复算

首次可在临时环境准备 `Pillow==13.0.0`。随后把上游原始 ZIP 保存在仓库之外或忽略的临时路径，在仓库根执行以下命令。`--check` 对两个生成文件作逐字节比对，可省略以在指定目录生成。脚本同时校验源 ZIP 摘要、栅格版本、CRS、源图像尺寸、像素落位和 300,000 字节上限。

```sh
uv run --offline --no-project --with 'Pillow==13.0.0' python \
  docs/backend-remediation/evidence/GEO_generate_relief.py \
  /path/to/SR_50M.zip backend/observations/data --check
```

## 验证结果

| 检查 | 结果与证据 |
|---|---|
| 上游归档 | PASS。首次 HTTP 200 读取到 1,357,363 字节后超时。标准范围续传返回 HTTP 206，收齐 11,380,369 字节。ZIP 中 5 项均通过 CRC 检验。SHA-256 为 `ff810f5f2747463fd8ffa612b23e5f5e5d593a345218976872b6749610976ab7`。 |
| 离线复算 | PASS。Pillow 13.0.0、libwebp 1.6.0 生成的两个文件均通过 `--check`。`national_relief.webp` 为 125,400 字节，SHA-256 为 `0298a960695c28771352ba75a7b613e2229162df083f39d9164fe0941ea2af84`。`national_relief.json` 为 1,362 字节，SHA-256 为 `cdd567a50d097fc1edfd5786b3f18057c59001aad479151313608fee2d6835a1`。 |
| 坐标与画面 | PASS。解码后为 1,008 × 816。另用点位原始 GeoJSON 及解码尺寸独立复算表中北京、上海坐标，误差低于 `10⁻¹⁰` 像素。将点叠加于临时图后目视定位于华北平原北缘和长江口沿海区域。 |
| 生成脚本 | PASS。Ruff lint 和 format 检查通过。 |
| 同源 HTTP 和页面 | 由主任务核对观测标识和权限，由联调阶段验证正式客户端的图像与点位呈现。 |
