# Data sources and coverage

This project covers four traced study areas in Hong Kong. Study outlines are approximate and the PV estimates represent modeled 2024 scenarios.

| Source | Use |
| --- | --- |
| [Hong Kong Lands Department, 3D Visualisation Map (Non-textured models)](https://data.gov.hk/en-data/dataset/hk-landsd-openmap-3d-visualisation-map-non-textured-models) | Building and infrastructure mesh geometry for surface rasterization and façade extraction. |
| [Hong Kong Lands Department, True Digital Orthophoto Series](https://data.gov.hk/en-data/dataset/hk-landsd-openmap-true-digital-orthophoto) | 25 cm aerial imagery for roof segmentation and map context. |
| [Hong Kong Lands Department, 5 m Digital Terrain Model](https://data.gov.hk/en-data/dataset/hk-landsd-openmap-5m-grid-dtm) | Terrain in the Central ground-shadow demonstration and atlas context. |
| [Hong Kong Planning Department, 2025 Land Utilization raster](https://portal.csdi.gov.hk/geoportal/?datasetId=pland_rcd_1754559265139_25057) | Mapped land area and land-use context. |
| [Hong Kong Observatory, King’s Park daily global solar radiation](https://data.gov.hk/en-data/dataset/hk-hko-rss-daily-global-solar-radiation) | Day-by-day calibration for 2024. |
| [Hong Kong Observatory, climate normals](https://www.hko.gov.hk/en/cis/normal/1991_2020/normals.htm#table6) | Historical comparison. |
| [NASA POWER Hourly API](https://power.larc.nasa.gov/docs/services/api/temporal/hourly/) | Hourly radiation profiles and direct/diffuse components. |
| [Hong Kong Civil Engineering and Development Department, Basemap service](https://mapapi.cedd.gov.hk/server/rest/services/Basemap/MapServer) | Coastline and water geometry. |

Hong Kong government datasets are credited to the HKSAR Government and the originating departments through [DATA.GOV.HK](https://data.gov.hk/) and the [Common Spatial Data Infrastructure Portal](https://portal.csdi.gov.hk/). See the [DATA.GOV.HK terms](https://data.gov.hk/en/terms-and-conditions) and the source dataset pages for reuse conditions.

The repository keeps the compact inputs and the main analysis outputs. The [research data release](https://github.com/S3corper/MUSA-6950-Final-Project-Solar-for-Concrete-Jungle/releases/tag/v1.0.0) contains the input sheets used by the notebook and the complete saved tables, rasters, and vector outputs. The orthophoto archive includes only the parts of each native source sheet that intersect the notebook study windows. It omits unrelated imagery and intermediate partial downloads.
