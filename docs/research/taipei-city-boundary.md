# Taipei City boundary for AirBox (#325)

Use the Taipei City feature of [Taiwan government dataset 7442](https://data.gov.tw/dataset/7442), **直轄市、縣市界線(TWD97經緯度)**. The government metadata in `TW-01-301000100G-000017.xml` in the [source archive](https://raw.githubusercontent.com/yochen1325117/Taiwan-Atlas/76dfde5aa1d407143f961b274f09be283a6d087c/data/source/counties-1140318.zip) records the **2025-03-18 revision**. It identifies the Ministry of the Interior's Department of Land Administration (內政部地政司) as custodian and its National Land Surveying and Mapping Center (內政部國土測繪中心) as distributor.

## Verifying the input

The [TGOS archive](https://www.tgos.tw/tgos/VirtualDir/Product/1cd4f4c9-6b01-4cf9-bf6c-23a73aa17d24/%E7%9B%B4%E8%BD%84%E5%B8%82%E3%80%81%E7%B8%A3%28%E5%B8%82%29%E7%95%8C%E7%B7%9A1140318.zip) returned HTTP 403 from this workspace. The [Taiwan Atlas manifest](https://github.com/yochen1325117/Taiwan-Atlas/blob/76dfde5aa1d407143f961b274f09be283a6d087c/data/manifest.json) records that source URL and a SHA-256 digest. The pinned archive above and [a second copy](https://github.com/iche21-png/tw-moi-open-data-mirror/releases/tag/tgos-2025-pin) both produced that digest locally.

```text
9ff4d337e03a711d7e17caaf4d0c46a0fe2c6bd3660b321a2e35123030d8491c
```

In `COUNTY_MOI_1140318.dbf`, select `COUNTYCODE=63000` (臺北市, Taipei City). New Taipei City is a separate record, `65000`. The corresponding record of `COUNTY_MOI_1140318.shp` has one closed polygon ring with 8,618 longitude/latitude pairs, including the closing vertex. The first and last pair is `(121.57098851600006, 25.19716545800003)`. Retain the full ring for the city check. The feature has no internal district boundaries.

The archive's `.prj` specifies geographic degrees in TWD97[2020] on GRS80. Comparing those angles directly to WGS84 readings assumes a zero datum shift. [EPSG operation 3830 in PROJ](https://github.com/OSGeo/PROJ/blob/master/data/sql/helmert_transformation.sql) describes the TWD97 to WGS84 approximation. A point very close to the boundary remains sensitive to coordinate error.

## Data attribution

The [archive depositor's license record](https://github.com/yochen1325117/Taiwan-Atlas/blob/76dfde5aa1d407143f961b274f09be283a6d087c/DATA_LICENSE.md) identifies Taiwan's Open Government Data License 1.0. [Sections 2.1 and 3.2 and the attribution exhibit](https://spdx.org/licenses/OGDL-Taiwan-1.0.html) cover adaptation, redistribution and attribution of derivative data.

> 內政部國土測繪中心 2025 直轄市、縣市界線(TWD97經緯度) COUNTY_MOI_1140318
>
> 此開放資料依政府資料開放授權條款 (Open Government Data License) 進行公眾釋出，使用者於遵守本條款各項規定之前提下，得利用之。
>
> 政府資料開放授權條款：<https://data.gov.tw/license>

## Offline extraction and membership

The [bundled GeoJSON](../../analytics/src/analytics/taipei.geojson) contains only Taipei City. No download or GIS library is needed at runtime. To reproduce the geometry, verify the ZIP digest above, save it as `atlas.zip`, then run GDAL 3.10.3 from its directory.

```sh
ogr2ogr -f GeoJSON -t_srs EPSG:4326 -lco COORDINATE_PRECISION=9 \
  -where "COUNTYCODE='63000'" city.geojson "/vsizip/$PWD/atlas.zip"
```

The bundled file adds the attribution above as a GeoJSON `description`. No edges were simplified. The package checks the SHA-256 of the UTF-8 file with LF line endings before using the ring. When updating the source, refresh the digest in `_taipei.py` and the `AIRBOX_BOUNDARY` revision in `engine.py` together. GDAL reported a valid polygon. The Writer compares positions at the file's precision, rounding to integer billionths of a degree. A point on an edge or vertex counts as inside. For other points an odd number of crossings to the east means inside. Only edges spanning the point's latitude band need to be tested. This index never changes the shape.

## Checks against the source

GDAL's spatial intersection test on the extracted polygon gave the following results. Distances are approximate, computed in EPSG:3826 for context only. The first two positions are the rounded coordinates from [#325](https://github.com/kuangche-james/uncharted-xo/issues/325).

| Sensor | Latitude | Longitude | Taipei City |
| --- | ---: | ---: | --- |
| 08BEAC44E7C2 | 25.0036 | 121.4625 | Outside by 2,931 m |
| 08BEAC0AB0E8 | 25.0558 | 121.4611 | Outside by 3,047 m |
| 74DA38F7C616 (市立信義國小) | 25.031 | 121.563 | Inside |
| 74DA38F6FF28 (fixture) | 24.973 | 121.55 | Outside by 598 m |

The first sensor's full fixture position (25.0036301, 121.4625429) is also outside. At latitude 25.029 the western edge crosses near longitude 121.48626. The tests use 121.48624 just outside and 121.48628 just inside.

Of the 45 fixture records, 40 lie inside the map bounds, 26 also carry the Taipei label and 24 intersect Taipei City. Their PM2.5 readings sum to 47 and their temperatures to 656.04 °C. 萬華區 loses its only reading and shows no value or trend. 南港區 still reports a measured zero. These are city membership checks. District assignment within Taipei still uses nearest centroids.
