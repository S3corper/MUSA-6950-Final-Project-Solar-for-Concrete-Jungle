# MUSA 6950 Final Project: Solar for Concrete Jungle

Leo Leung’s MUSA 6950 AI final project models sunlight and photovoltaic (PV) generation on rooftops and façades in Central, Mong Kok, Kwun Tong, and Tin Shui Wai.

**[Explore the interactive atlas](https://s3corper.github.io/MUSA-6950-Final-Project-Solar-for-Concrete-Jungle/)** · **[Read the notebook](hkfp.ipynb)** · **[Download research data](https://github.com/S3corper/MUSA-6950-Final-Project-Solar-for-Concrete-Jungle/releases/tag/v1.0.0)**

The notebook estimates **223.57 GWh/year** across four traced study areas in the screened 2024 scenario. Rooftops contribute about **98%**. Tin Shui Wai leads in total electricity, while Kwun Tong leads per square kilometer of mapped land. The annual and hourly companion atlases show sunlight incident on gross building surfaces. The notebook estimates electricity after applying usable-area, exposure, and PV assumptions.

## Files

| Location | Contents |
| --- | --- |
| [`hkfp.ipynb`](hkfp.ipynb) | Complete workflow with selected saved outputs. The release also contains a copy with all saved notebook outputs, including the Central slider. |
| [`data/regional/`](data/regional/) | The four traced study polygons and regional building inputs. |
| [`data/raw/`](data/raw/) | Cached 2024 weather and study-area catalog responses, terrain, land use, and coastline inputs. |
| [`outputs/full_region/`](outputs/full_region/) | Building-level estimates, scenario and validation tables, and rooftop GeoTIFFs from the saved run. |
| [`docs/`](docs/) | GitHub Pages source, including annual and hourly 3D maps, an interactive seasonal shadow comparison, and data downloads. |

## Run the notebook

Clone the repository or download the repository ZIP. From its root, run:

```sh
conda env create -f env.yml
conda activate solar-hk
jupyter lab hkfp.ipynb
```

Run cells from the top. The first modeling run needs several gigabytes of working space, and training and simulation may take substantial time. The notebook can fetch Lands Department mesh and imagery sheets when the files are missing. To recreate the source inputs used by the saved run, extract `notebook-inputs.zip` and `notebook-orthophotos.zip` from the [release](https://github.com/S3corper/MUSA-6950-Final-Project-Solar-for-Concrete-Jungle/releases/tag/v1.0.0) into the repository root. The release imagery preserves the original 25 cm pixels across the notebook’s extraction windows.

For an offline rerun, also download the [upstream torchvision ResNet-34 weights](https://download.pytorch.org/models/resnet34-b627a593.pth) to `data/raw/resnet34-imagenet.pth`, install the environment before going offline, and set `CACHE_ONLY = True` in the setup cell. The hosted atlas uses public basemap services and the Cesium CDN. The notebook's separately generated PV map offers optional external building context if a valid Lands Department tileset URL is configured through `HK_LANDSD_3D_TILESET_URL`.

The release also contains the [full modeling outputs](https://github.com/S3corper/MUSA-6950-Final-Project-Solar-for-Concrete-Jungle/releases/download/v1.0.0/full-region-outputs.zip), the [PV atlas export](https://github.com/S3corper/MUSA-6950-Final-Project-Solar-for-Concrete-Jungle/releases/download/v1.0.0/pv-atlas.zip), and the [notebook with saved outputs](https://github.com/S3corper/MUSA-6950-Final-Project-Solar-for-Concrete-Jungle/releases/download/v1.0.0/notebook-saved-run.zip). The PV atlas export includes the standalone HTML, which uses the Cesium CDN.

## Data attribution

See [dataset provenance and attribution](data/README.md) and the [site methodology](https://s3corper.github.io/MUSA-6950-Final-Project-Solar-for-Concrete-Jungle/methodology.html). The source agencies retain rights to their data. Project estimates are preliminary screening results. Independent checks of roof obstacles, façade conditions, installation feasibility, and actual generation are still needed.

## Run the website locally

```sh
python -m http.server 8000 --directory docs
```

Open [localhost:8000](http://localhost:8000/). GitHub Pages publishes the same folder from `main`.
