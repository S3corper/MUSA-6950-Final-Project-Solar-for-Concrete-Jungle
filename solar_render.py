"""Geometry and terrain for the notebook's solar visualizations."""

import math
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import numpy as np
import rasterio
import requests
from rasterio.features import geometry_mask
from rasterio.transform import array_bounds
from rasterio.warp import Resampling, reproject, transform_bounds
from rasterio.windows import Window, from_bounds
from shapely import constrained_delaunay_triangles, get_coordinates
from shapely.errors import GEOSException


DTM_URL = "https://www.landsd.gov.hk/landsd_psi_data/SMO/data/Whole_HK_DTM_5m.zip"
DTM_MEMBER = "Whole_HK_DTM_5m.asc"
GRID = "EPSG:2326"


def strip_triangles(polygon):
    """Triangulate a valid polygon in strips, retaining any interior rings."""
    offset = np.asarray(polygon.bounds[:2])
    rings = [np.asarray(ring.coords)[:, :2] - offset
             for ring in (polygon.exterior, *polygon.interiors)]
    left = np.concatenate([ring[:-1] for ring in rings])
    right = np.concatenate([ring[1:] for ring in rings])
    swap = left[:, 0] > right[:, 0]
    left[swap], right[swap] = right[swap], left[swap]
    vertical = left[:, 0] == right[:, 0]
    left, right = left[~vertical], right[~vertical]
    cuts = np.unique(np.r_[left[:, 0], right[:, 0]])
    gradients = (right[:, 1] - left[:, 1]) / (right[:, 0] - left[:, 0])
    triangles = []
    for lo, hi in zip(cuts[:-1], cuts[1:]):
        cross = (left[:, 0] <= lo) & (right[:, 0] >= hi)
        edges = left[cross]
        slope = gradients[cross]
        ylo = edges[:, 1] + slope * (lo - edges[:, 0])
        yhi = edges[:, 1] + slope * (hi - edges[:, 0])
        order = np.argsort(ylo + yhi, kind="stable")
        if len(order) % 2:
            raise ValueError("Wall polygon crosses a strip an odd number of times.")
        for low, high in order.reshape(-1, 2):
            a, b = (lo, ylo[low]), (hi, yhi[low])
            c, d = (hi, yhi[high]), (lo, ylo[high])
            if yhi[high] > yhi[low]:
                triangles.append((a, b, c))
            if ylo[high] > ylo[low]:
                triangles.append((a, c, d))
    local = np.asarray(triangles, dtype=float).reshape(-1, 3, 2)
    u, v = (local[:, i] - local[:, 0] for i in (1, 2))
    area = np.abs(u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]).sum() / 2
    if not math.isclose(area, polygon.area, rel_tol=1e-8, abs_tol=1e-7):
        raise ValueError("Wall fallback triangulation failed its area check.")
    return local + offset


def wall_triangles(polygon):
    """Use GEOS where possible and a strip decomposition for problematic walls."""
    try:
        triangles = get_coordinates(constrained_delaunay_triangles(polygon))
    except GEOSException:
        return strip_triangles(polygon)
    if not len(triangles):
        return strip_triangles(polygon)
    return triangles.reshape(-1, 4, 2)[:, :3]


def terrain_archive(raw, offline):
    """Reuse or cache the official 5 m ground elevation archive."""
    archive = raw / "Whole_HK_DTM_5m.zip"
    if archive.is_file():
        return archive
    if offline:
        raise FileNotFoundError(f"Offline terrain archive missing: {archive}")
    with TemporaryDirectory(dir=raw) as scratch:
        partial = Path(scratch) / archive.name
        with requests.get(DTM_URL, stream=True, timeout=(15, 60)) as reply, partial.open("wb") as file:
            reply.raise_for_status()
            shutil.copyfileobj(reply.raw, file, length=1024 * 1024)
        with ZipFile(partial) as package:
            package.getinfo(DTM_MEMBER)
        partial.replace(archive)
    return archive


def terrain_on_surface_grid(archive, transform, size):
    """Read the regional terrain window and align elevations with the shadow DSM."""
    bounds = array_bounds(*size, transform)
    with rasterio.open(f"zip://{archive.resolve().as_posix()}!{DTM_MEMBER}") as terrain:
        crs = terrain.crs or GRID
        terrain_bounds = transform_bounds(GRID, crs, *bounds)
        window = from_bounds(*terrain_bounds, transform=terrain.transform)
        # Include one native-cell collar for bilinear interpolation on the edges.
        left, top = math.floor(window.col_off) - 1, math.floor(window.row_off) - 1
        right = math.ceil(window.col_off + window.width) + 1
        bottom = math.ceil(window.row_off + window.height) + 1
        window = Window(left, top, right - left, bottom - top).intersection(
            Window(0, 0, terrain.width, terrain.height)
        )
        values = terrain.read(1, window=window, masked=True).astype(np.float32).filled(np.nan)
        surface = np.full(size, np.nan, dtype=np.float32)
        reproject(values, surface, src_crs=crs, src_transform=terrain.window_transform(window),
                  src_nodata=np.nan, dst_crs=GRID, dst_transform=transform, dst_nodata=np.nan,
                  resampling=Resampling.bilinear)
    return surface


def open_land_mask(archive, size, transform, boundary, owners, non_land_classes):
    """Select mapped land within the study boundary and outside 3D footprints."""
    with ZipFile(archive) as package:
        member = next(name for name in package.namelist() if name.lower().endswith("/blu.tif"))
    with rasterio.open(f"zip://{archive.resolve().as_posix()}!{member}") as land_use:
        classes = np.zeros(size, dtype=np.uint8)
        reproject(rasterio.band(land_use, 1), classes, dst_crs=GRID, dst_transform=transform,
                  dst_nodata=0, resampling=Resampling.nearest)
    within = ~geometry_mask([boundary], size, transform)
    return within & (owners == 0) & ~np.isin(classes, non_land_classes)


def ground_horizons(grid, scope, terrain, sectors, az_step, distance, horizon_angles):
    """Trace requested bearings from 5 m ground samples through the buffered model."""
    core = grid["window"]
    pulse = 5
    ground = scope & np.isfinite(terrain[core])
    row_samples = np.minimum(np.arange(2, ground.shape[0] + 2, pulse), ground.shape[0] - 1)
    col_samples = np.minimum(np.arange(2, ground.shape[1] + 2, pulse), ground.shape[1] - 1)
    sampled = ground[np.ix_(row_samples, col_samples)]
    r, c = np.nonzero(sampled)
    rr = row_samples[r] + core[0].start
    cc = col_samples[c] + core[1].start
    elevation = terrain[rr, cc]
    surface = np.fmax(grid["dsm"], terrain)
    pixel = grid["transform"].a
    steps = np.arange(1, int(distance / pixel) + 1)
    horizons = {}
    for sector in sorted(set(sectors)):
        angle = np.deg2rad(sector * az_step)
        dy = np.rint(-np.cos(angle) * steps).astype(np.intp)
        dx = np.rint(np.sin(angle) * steps).astype(np.intp)
        run = np.hypot(dx, dy) * pixel
        keep = (run > 0) & (run <= distance)
        dy, dx, run = dy[keep], dx[keep], run[keep]
        skyline = np.zeros(len(r), dtype=np.float32)
        for first in range(0, len(r), 2048):
            batch = slice(first, first + 2048)
            skyline[batch] = horizon_angles(surface, elevation[batch], rr[batch, None] + dy,
                                            cc[batch, None] + dx, run)
        horizons[sector] = skyline
    return horizons, sampled.shape, (r, c), ground, pulse
