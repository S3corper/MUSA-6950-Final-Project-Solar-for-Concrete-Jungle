"""Build the hourly solar atlas from the main notebook's cached GIS and weather exports."""
import argparse
import base64
import gzip
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pvlib
import rasterio
from pyproj import Geod, Transformer
from rasterio.features import rasterize
from shapely.geometry import Polygon, box, shape
from shapely.ops import transform as transform_shape, triangulate

DATES = ("2024-03-20", "2024-06-21", "2024-12-21")
FIELDS = {"ALLSKY_SFC_SW_DWN": "ghi", "ALLSKY_SFC_SW_DNI": "dni", "ALLSKY_SFC_SW_DIFF": "dhi"}
HK = "Asia/Hong_Kong"
TO_GRID = Transformer.from_crs(4326, 2326, always_xy=True)
TO_WGS = Transformer.from_crs(2326, 4326, always_xy=True)
DISTANCES = np.arange(1.0, 175.0)
# The modeled incidence and the interactive display use hourly energy in Wh/m².
BATCH = 2048


def weather(raw, slug, days):
    source = json.loads((raw / f"{slug}-power-2024-local-year.json").read_bytes())
    assert source["header"]["time_standard"] == "UTC"
    assert all(source["parameters"][key]["units"] == "Wh/m^2" for key in FIELDS)
    hourly = pd.DataFrame(source["properties"]["parameter"]).rename(columns=FIELDS).sort_index()
    starts = pd.to_datetime(hourly.index, format="%Y%m%d%H", utc=True).tz_convert(HK)
    hourly.index = starts
    station = pd.read_csv(raw / "hko-kings-park-solar-2024.csv", skiprows=3, header=None,
                          names=["year", "month", "day", "global_mj", "status"])
    date = pd.to_datetime(station[["year", "month", "day"]].apply(pd.to_numeric, errors="coerce"),
                          errors="coerce")
    observed = pd.to_numeric(station.global_mj, errors="coerce") * 1000 / 3.6
    station = pd.Series(observed[station.status == "C"].to_numpy(), index=date[station.status == "C"])
    result = []
    for day in days:
        start = pd.Timestamp(day, tz=HK)
        times = pd.date_range(start, periods=24, freq="h")
        frame = hourly.reindex(times).copy()
        if frame.isna().any().any() or (frame < 0).any().any():
            raise ValueError(f"Incomplete or invalid weather for {slug} on {day}")
        target = station.get(start.tz_localize(None))
        if target is not None and np.isfinite(target) and target > 0 and frame.ghi.sum() > 0:
            frame *= target / frame.ghi.sum()
        frame.index += pd.Timedelta(minutes=30)
        result.append(frame)
    return pd.concat(result)


def obstruction(dsm, transform, xyz, grid_azimuth, elevation, tolerance):
    """Check whether each solar ray encounters a higher DSM cell within 174 m."""
    angle = np.deg2rad(grid_azimuth)
    east = np.sin(angle) * DISTANCES
    north = np.cos(angle) * DISTANCES
    height = np.tan(np.deg2rad(elevation)) * (DISTANCES + tolerance)
    result = np.zeros(len(xyz), dtype=bool)
    for first in range(0, len(xyz), BATCH):
        points = xyz[first:first + BATCH]
        col = np.floor((points[:, :1] + east - transform.c) / transform.a).astype(np.int32)
        row = np.floor((points[:, 1:2] + north - transform.f) / transform.e).astype(np.int32)
        inside = (row >= 0) & (row < dsm.shape[0]) & (col >= 0) & (col < dsm.shape[1])
        surface = dsm[np.clip(row, 0, dsm.shape[0]-1), np.clip(col, 0, dsm.shape[1]-1)]
        result[first:first + len(points)] = np.any(inside & (surface > points[:, 2:] + height + .10), axis=1)
    return result


def roof_surfaces(out, slug, dsm, transform):
    with rasterio.open(out / f"{slug}-irradiation.tif") as raster:
        rows, cols = np.where(np.isfinite(raster.read(1)))
        x, y = raster.transform * (cols + .5, rows + .5)
        r, c = rasterio.transform.rowcol(transform, x, y)
        z = dsm[r, c]
        xyz = np.column_stack((x, y, z))
        corners = [raster.transform * p for p in [(0, 0), (raster.width, 0), (0, raster.height)]]
        lon, lat = TO_WGS.transform(*np.asarray(corners).T)
        geometry = dict(corners=np.column_stack((lon, lat)).tolist(),
                        width=raster.width, height=raster.height,
                        cells=encoded(np.column_stack((cols, rows, np.rint(z*10))), "<i2"))
        area = abs(raster.transform.a * raster.transform.e)
    if not len(xyz) or not np.isfinite(xyz).all():
        raise ValueError(f"No valid roof geometry for {slug}")
    return geometry, xyz, area


def wall_surfaces(features, dsm, transform):
    walls, points, weights, face_indexes = [], [], [], []
    for feature in features:
        props = feature["properties"]
        rings_xyz = [np.asarray(ring) for ring in feature["geometry"]["coordinates"]]
        bearing = np.deg2rad(props["bearing_grid_deg"])
        normal = np.array([np.sin(bearing), np.cos(bearing)])
        tangent = np.array([normal[1], -normal[0]])
        rings = []
        for ring in rings_xyz:
            east, north = TO_GRID.transform(ring[:, 0], ring[:, 1])
            rings.append(np.column_stack((np.column_stack((east, north)) @ tangent, ring[:, 2])))
        east, north = TO_GRID.transform(rings_xyz[0][:, 0], rings_xyz[0][:, 1])
        plane = np.median(np.column_stack((east, north)) @ normal)
        polygon = Polygon(rings[0], rings[1:])
        if not polygon.is_valid:
            polygon = polygon.buffer(0)
        parts = [polygon] if polygon.geom_type == "Polygon" else list(polygon.geoms)
        tri_xyz = []
        face_index = len(walls)
        for part in parts:
            if part.geom_type != "Polygon" or part.is_empty:
                continue
            for tri in triangulate(part):
                if not part.covers(tri):
                    continue
                coords = np.asarray(tri.exterior.coords)[:3]
                xy = coords[:, :1] * tangent + plane * normal
                lon, lat = TO_WGS.transform(*xy.T)
                tri_xyz.extend(np.round(np.column_stack((lon, lat, coords[:, 1])), 7).ravel().tolist())
        if not tri_xyz:
            continue
        walls.append([props["building_id"], props["orientation"], props["azimuth_deg"],
                      props["bearing_grid_deg"], props["gross_area_m2"], tri_xyz])
        # Sample the full modeled face before any PV exclusions, then normalize to its area.
        area_start = len(weights)
        lo, bottom, hi, top = polygon.bounds
        for u in np.arange(lo, hi, 5):
            for z in np.arange(bottom, top, 5):
                patch = polygon.intersection(box(u, z, u+5, z+5))
                if patch.area <= 0:
                    continue
                pos = patch.representative_point()
                xy = tangent * pos.x + normal * (plane + 1.1)
                points.append((xy[0], xy[1], pos.y))
                weights.append(patch.area)
                face_indexes.append(face_index)
        sampled_area = sum(weights[area_start:])
        if sampled_area <= 0:
            raise ValueError("Wall face with no gross-area samples")
        for i in range(area_start, len(weights)):
            weights[i] *= props["gross_area_m2"] / sampled_area
    xyz = np.asarray(points)
    row, col = rasterio.transform.rowcol(transform, *xyz[:, :2].T)
    row, col = np.asarray(row), np.asarray(col)
    inside = (row >= 0) & (row < dsm.shape[0]) & (col >= 0) & (col < dsm.shape[1])
    exposed = np.zeros(len(xyz), dtype=bool)
    exposed[inside] = ~(dsm[row[inside], col[inside]] > xyz[inside, 2] + .50)
    return walls, xyz, np.asarray(weights), np.asarray(face_indexes), exposed


def encoded(values, dtype):
    return base64.b64encode(np.asarray(values, dtype=dtype).tobytes()).decode("ascii")


def encode_hourly(values):
    # Compress repeated overnight values and similar adjacent surface samples.
    return base64.b64encode(gzip.compress(np.rint(values).astype("<u2").tobytes(), compresslevel=4)).decode("ascii")


def building_series(out, slug, roof_xyz, roof_hour, wall_hour, walls, wall_areas, pixel_area):
    document = json.loads((out / f"{slug}-footprints.geojson").read_bytes())
    features = document["features"]
    ids = [feature["properties"]["building_id"] for feature in features]
    by_id = {identifier: index+1 for index, identifier in enumerate(ids)}
    with rasterio.open(out / f"{slug}-irradiation.tif") as source:
        owners = rasterize(
            [(transform_shape(TO_GRID.transform, shape(feature["geometry"])), index+1)
             for index, feature in enumerate(features)],
            out_shape=source.shape, transform=source.transform, dtype="int32")
        r, c = rasterio.transform.rowcol(source.transform, *roof_xyz[:, :2].T)
    buckets = owners[r, c]
    wall_buckets = np.array([by_id.get(wall[0], 0) for wall in walls])
    count = len(ids)+1
    roof = np.array([np.bincount(buckets, weights=frame*pixel_area/1000, minlength=count)
                     for frame in roof_hour]).T
    wall = np.array([np.bincount(wall_buckets, weights=frame*wall_areas/1000, minlength=count)
                     for frame in wall_hour]).T
    return {identifier: {"roof":roof[index].round(4).tolist(), "wall":wall[index].round(4).tolist()}
            for identifier, index in by_id.items()}


def calculate(out, raw, name, center, features):
    slug = name.lower().replace(" ", "-")
    with rasterio.open(out / f"{slug}-dsm-1m.tif") as source:
        dsm, transform = source.read(1), source.transform
    roof, roof_xyz, pixel_area = roof_surfaces(out, slug, dsm, transform)
    walls, wall_xyz, weights, face_indexes, exposed = wall_surfaces(features, dsm, transform)
    wall_bearings = np.array([w[2] for w in walls])
    wall_areas = np.array([w[4] for w in walls])
    hours = weather(raw, slug, DATES)
    sun = pvlib.solarposition.get_solarposition(hours.index, center[1], center[0])
    north_lon, north_lat, _ = Geod(ellps="WGS84").fwd(*center, 0, 150)
    e0, n0 = TO_GRID.transform(*center)
    e1, n1 = TO_GRID.transform(north_lon, north_lat)
    rotation = np.rad2deg(np.arctan2(e1-e0,n1-n0))
    roof_hour = np.zeros((len(hours), len(roof_xyz)), dtype=np.float32)
    wall_hour = np.zeros((len(hours), len(walls)), dtype=np.float32)
    for i,(ghi,dni,dhi) in enumerate(hours[["ghi","dni","dhi"]].to_numpy()):
        az, alt = sun.azimuth.iloc[i], sun.apparent_elevation.iloc[i]
        grid_az = (az+rotation)%360
        if ghi <= 0 and dhi <= 0 and dni <= 0:
            continue
        diffuse = min(dhi,ghi)
        roof_hour[i] = ghi if alt <= 0 else diffuse + (ghi-diffuse)*~obstruction(
            dsm, transform, roof_xyz, grid_az, alt, 0)
        poa = pvlib.irradiance.get_total_irradiance(90,wall_bearings,90-alt,az,dni,ghi,dhi,albedo=.20)
        direct = np.nan_to_num(poa["poa_direct"])
        wall_diffuse = np.broadcast_to(np.nan_to_num(poa["poa_diffuse"]), wall_areas.shape)[face_indexes]
        candidates = exposed & (direct[face_indexes] > 0) & (alt > 0)
        visible = np.zeros(len(wall_xyz),dtype=bool)
        if candidates.any():
            visible[candidates] = ~obstruction(dsm,transform,wall_xyz[candidates],grid_az,alt,1.1)
        sample = weights * exposed * (wall_diffuse+direct[face_indexes]*visible)
        wall_hour[i] = np.bincount(face_indexes,weights=sample,minlength=len(walls))/wall_areas
    assert (roof_hour >= 0).all() and (wall_hour >= 0).all()
    assert np.all(roof_hour <= hours.ghi.to_numpy()[:, None]+.001)
    roof_energy = roof_hour.sum(axis=1,dtype=np.float64)*pixel_area/1000
    wall_energy = (wall_hour @ wall_areas)/1000
    day_totals = [{"roof":float(r.sum()),"wall":float(w.sum())}
                  for r,w in zip(roof_energy.reshape(-1,24),wall_energy.reshape(-1,24))]
    print(name, len(roof_xyz), "roof cells,", len(walls), "gross wall faces;", day_totals, flush=True)
    building_hours = building_series(out,slug,roof_xyz,roof_hour,wall_hour,walls,wall_areas,pixel_area)
    return dict(center=center,roof=roof,walls=walls,
                roofWh=encode_hourly(roof_hour),wallWh=encode_hourly(wall_hour),
                buildings=building_hours,
                hours={"roof":roof_energy.tolist(),"wall":wall_energy.tolist()},daily=day_totals)


def build(root):
    out, raw = root / "outputs", root / "data/raw"
    centers = {"Central":[114.15680777,22.28184956],"Mong Kok":[114.170159,22.319462],
               "Kwun Tong":[114.223944,22.309029],"Tin Shui Wai":[114.00300119,22.46056178]}
    features = json.loads((out / "wall_faces_3d.geojson").read_bytes())["features"]
    sites = {name:calculate(out,raw,name,center,
                            [f for f in features if f["properties"]["neighborhood"] == name])
             for name,center in centers.items()}
    payload = json.dumps(dict(dates=DATES,sites=sites),separators=(",",":"),allow_nan=False)
    template = (root / "hourly_solar_template.html").read_text(encoding="utf-8")
    destination = out / "hk_solar_hourly.html"
    destination.write_text(template.replace("__HOURLY_DATA__",payload),encoding="utf-8")
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=Path(__file__).resolve().parent)
    print(build(parser.parse_args().root))

