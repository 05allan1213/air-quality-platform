"""Reproduce the local Natural Earth relief and its geographic metadata from SR_50M.zip."""

import argparse
import hashlib
import io
import json
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile

from PIL import Image, features

ASSET = "national_relief.webp"
METADATA = "national_relief.json"
SOURCE = "Natural Earth 1:50m Shaded Relief Basic"
VERSION = "2.0.0"
ARCHIVE_URL = "https://naturalearth.s3.amazonaws.com/50m_raster/SR_50M.zip"
LICENSE_URL = "https://www.naturalearthdata.com/about/terms-of-use/"
ARCHIVE_SHA256 = "ff810f5f2747463fd8ffa612b23e5f5e5d593a345218976872b6749610976ab7"
BOUNDS = (73, 3, 136, 54)
PIXELS_PER_DEGREE = 16
WGS84 = (
    'GEOGCS["GCS_WGS_1984",DATUM["D_WGS_1984",SPHEROID["WGS_1984",6378137.0,'
    '298.257223563]],PRIMEM["Greenwich",0.0],UNIT["Degree",0.017453292519943295]]'
)


def crop_box(world_file: str) -> tuple[int, int, int, int]:
    x_scale, y_skew, x_skew, y_scale, center_x, center_y = map(Decimal, world_file.split())
    if x_skew or y_skew or x_scale <= 0 or y_scale >= 0:
        raise ValueError("unexpected world file orientation")
    west, south, east, north = BOUNDS
    left_edge, top_edge = center_x - x_scale / 2, center_y - y_scale / 2
    raw_box = (
        (west - left_edge) / x_scale,
        (north - top_edge) / y_scale,
        (east - left_edge) / x_scale,
        (south - top_edge) / y_scale,
    )
    left, top, right, bottom = map(round, raw_box)
    if max(abs(raw - round(raw)) for raw in raw_box) > Decimal("0.000001"):
        raise ValueError("crop boundaries must coincide with whole-pixel edges")
    return left, top, right, bottom


def map_pixels() -> list[dict]:
    west, _, _, north = BOUNDS
    checks = (
        ("北京市", "1159151595", "116.394201", "39.901720", "694.307216", "225.572480"),
        ("上海市", "1159151605", "121.434559", "31.218398", "774.952944", "364.505632"),
    )
    points = []
    for name, point_id, longitude, latitude, x, y in checks:
        if (Decimal(longitude) - west) * PIXELS_PER_DEGREE != Decimal(x) or (
            north - Decimal(latitude)
        ) * PIXELS_PER_DEGREE != Decimal(y):
            raise ValueError(f"projection did not match landmark {name}")
        points.append(
            {
                "name": name,
                "natural_earth_id": point_id,
                "coordinates": [longitude, latitude],
                "pixel": [x, y],
            }
        )
    return points


def build(archive_path: Path) -> tuple[bytes, bytes]:
    archive_bytes = archive_path.read_bytes()
    digest = hashlib.sha256(archive_bytes).hexdigest()
    if digest != ARCHIVE_SHA256:
        raise ValueError(f"unexpected upstream archive SHA-256 {digest}")
    west, south, east, north = BOUNDS
    width, height = (east - west) * PIXELS_PER_DEGREE, (north - south) * PIXELS_PER_DEGREE
    with ZipFile(io.BytesIO(archive_bytes)) as archive:
        if archive.read("SR_50M.VERSION.txt").decode().strip() != VERSION:
            raise ValueError("unexpected upstream raster version")
        if archive.read("SR_50M.prj").decode().strip() != WGS84:
            raise ValueError("unexpected upstream geographic reference system")
        box = crop_box(archive.read("SR_50M.tfw").decode())
        with Image.open(io.BytesIO(archive.read("SR_50M.tif"))) as original:
            if original.size != (10800, 5400) or not (
                0 <= box[0] < box[2] <= original.width and 0 <= box[1] < box[3] <= original.height
            ):
                raise ValueError("unexpected source raster dimensions")
            relief = (
                original.crop(box).convert("L").resize((width, height), Image.Resampling.LANCZOS)
            )
    output = io.BytesIO()
    relief.save(output, "WEBP", quality=82, method=6)
    raster = output.getvalue()
    if len(raster) > 300_000:
        raise ValueError("relief exceeds 300 kB")
    metadata = {
        "asset": ASSET,
        "sha256": hashlib.sha256(raster).hexdigest(),
        "media_type": "image/webp",
        "crs": "OGC:CRS84",
        "bounds": [west, south, east, north],
        "bounds_order": ["west", "south", "east", "north"],
        "width": width,
        "height": height,
        "pixel_origin": "upper-left outer edge",
        "pixels_per_degree": PIXELS_PER_DEGREE,
        "source": SOURCE,
        "source_version": VERSION,
        "source_archive": ARCHIVE_URL,
        "source_archive_sha256": digest,
        "source_crop_pixels": list(box),
        "license": "public domain",
        "license_url": LICENSE_URL,
        "attribution": "Natural Earth",
        "encoder_libwebp": features.version("webp"),
        "landmarks": map_pixels(),
    }
    return raster, (json.dumps(metadata, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="pinned original SR_50M.zip")
    parser.add_argument("output", type=Path, help="asset directory")
    parser.add_argument(
        "--check", action="store_true", help="compare output bytes, without writing"
    )
    args = parser.parse_args()
    raster, metadata = build(args.archive)
    for name, data in ((ASSET, raster), (METADATA, metadata)):
        path = args.output / name
        if args.check:
            if path.read_bytes() != data:
                parser.exit(1, f"derived output differs: {path}\n")
        else:
            path.write_bytes(data)
        print(f"{name} {len(data)} bytes sha256={hashlib.sha256(data).hexdigest()}")


if __name__ == "__main__":
    main()
