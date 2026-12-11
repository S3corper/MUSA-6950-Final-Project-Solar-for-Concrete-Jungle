"""Source-sheet discovery and alignment for the boundary-wide solar workflow."""

import json
import math
import os
import re
import shutil
import subprocess
import tempfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from copy import copy
from email import policy
from email.parser import BytesParser
from hashlib import blake2b
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np
import rasterio
import requests
from rasterio.windows import from_bounds
from requests.adapters import HTTPAdapter
from shapely import make_valid
from shapely.geometry import LineString, box, shape
from shapely.ops import unary_union
from urllib3.exceptions import HTTPError as Urllib3Error
from urllib3.util.retry import Retry

MESH_HEADERS = {"User-Agent": "Mozilla/5.0", "Referer": "https://3d.map.gov.hk/",
                "Accept-Encoding": "identity"}
MESH_GROUP_LIMIT = 8 * 1024 * 1024
MESH_GROUP_GAP = 128 * 1024
MESH_BATCH_COUNT = 12


def indexed_sheets(endpoint, catalog, extent, get, offline):
    """Cache a validated spatial query and select the sheets that cover the extent."""
    envelope = list(extent.bounds)
    if catalog.exists():
        document = json.loads(catalog.read_bytes())
    else:
        document = {}
    current = document.get("query_envelope") == envelope
    if not current and offline:
        raise FileNotFoundError(f"Offline catalog missing: {catalog}")
    if not current:
        params = dict(f="geojson", where="1=1", outFields="*", inSR=2326, outSR=2326,
                      spatialRel="esriSpatialRelIntersects", geometryType="esriGeometryEnvelope",
                      geometry=",".join(map(str, envelope)))
        document = json.loads(get(endpoint, params))
    if document.get("type") != "FeatureCollection" or document.get("exceededTransferLimit"):
        raise ValueError(f"Incomplete source sheet catalog: {catalog.name}")

    selected = {}
    for feature in document["features"]:
        footprint = make_valid(shape(feature["geometry"]))
        if footprint.intersection(extent).area > .01:
            props = feature["properties"]
            key = props["SHEETNO"]
            if key in selected:
                raise ValueError(f"Duplicate sheet {key} in {catalog.name}")
            selected[key] = (props, footprint)
    coverage = unary_union([footprint for _, footprint in selected.values()])
    # Catalogs can differ by submillimeter rounding at otherwise coincident edges.
    gap = extent.difference(coverage.buffer(.002)).area
    if gap > .05:
        raise ValueError(f"{catalog.name} leaves {gap:,.1f} m² without indexed coverage.")
    if not current:
        catalog.parent.mkdir(parents=True, exist_ok=True)
        partial = catalog.with_suffix(".part")
        document["query_envelope"] = envelope
        partial.write_text(json.dumps(document), encoding="utf-8")
        partial.replace(catalog)
    return selected


class MeshRangeError(RuntimeError):
    """A sheet server failed to return the requested archive bytes."""


def mesh_response(session, url, spec, limit):
    """Read a bounded HTTP 206 response and check size before accepting its payload."""
    headers = MESH_HEADERS | {"Range": f"bytes={spec}"}
    try:
        with session.get(url, headers=headers, timeout=(12, 35), stream=True) as response:
            if response.status_code != 206:
                raise MeshRangeError(f"HTTP {response.status_code} for byte range {spec}")
            data = response.raw.read(limit + 1)
            reply_headers = response.headers
    except requests.exceptions.SSLError:
        # curl.exe uses the Windows certificate store if the notebook CA bundle differs.
        with tempfile.TemporaryDirectory() as tmp:
            header_path = Path(tmp) / "headers"
            result = subprocess.run([
                "curl.exe" if os.name == "nt" else "curl", "--location", "--silent", "--show-error",
                "--connect-timeout", "12", "--max-time", "75", "--max-filesize", str(limit),
                "--user-agent", MESH_HEADERS["User-Agent"], "--referer", MESH_HEADERS["Referer"],
                "--range", spec, "--dump-header", str(header_path), "--write-out", "\n%{http_code}", url,
            ], capture_output=True)
            data, _, status = result.stdout.rpartition(b"\n")
            if result.returncode or status != b"206":
                raise MeshRangeError(f"curl exit {result.returncode}, HTTP {status.decode(errors='replace')} for {spec}") from None
            last_headers = header_path.read_bytes().strip().split(b"\r\n\r\n")[-1]
            reply_headers = BytesParser(policy=policy.default).parsebytes(last_headers.split(b"\r\n", 1)[1])
    except (requests.RequestException, Urllib3Error, OSError) as exc:
        raise MeshRangeError(f"{type(exc).__name__} while reading byte range {spec}") from None
    if len(data) > limit:
        raise MeshRangeError(f"Response exceeded the byte limit for {spec}")
    return reply_headers, data


def parse_mesh_part(headers, data):
    value = headers.get("Content-Range", "")
    match = re.fullmatch(r"bytes (\d+)-(\d+)/(?:\d+|\*)", value)
    if not match:
        raise MeshRangeError("Response lacks a valid Content-Range")
    start, end = map(int, match.groups())
    if len(data) != end - start + 1:
        raise MeshRangeError(f"Incomplete ZIP range {start}-{end}")
    return (start, end), data


def mesh_ranges(session, url, spans):
    """Fetch several separated ZIP spans in one bounded HTTP request."""
    spec = ",".join(f"{start}-{end}" for start, end in spans)
    limit = sum(end - start + 1 for start, end in spans) + 1024 * len(spans)
    headers, data = mesh_response(session, url, spec, limit)
    content_type = headers.get("Content-Type", "")
    if content_type.lower().startswith("multipart/byteranges"):
        message = BytesParser(policy=policy.default).parsebytes(
            f"Content-Type: {content_type}\r\n\r\n".encode("ascii") + data
        )
        parts = dict(parse_mesh_part(part, part.get_payload(decode=True)) for part in message.iter_parts())
    else:
        parts = dict([parse_mesh_part(headers, data)])
    if parts.keys() != set(spans):
        raise MeshRangeError("ZIP server returned different ranges than requested")
    return parts


def mesh_groups(entries, origin):
    """Group adjacent mesh members while skipping large gaps containing other data."""
    group = []
    for entry in entries:
        if group and (entry.header_offset - group[-1]._end_offset > MESH_GROUP_GAP
                      or entry._end_offset - group[0].header_offset > MESH_GROUP_LIMIT):
            yield (group[0].header_offset - origin, group[-1]._end_offset - origin - 1), group
            group = []
        group.append(entry)
    if group:
        yield (group[0].header_offset - origin, group[-1]._end_offset - origin - 1), group


def mesh_batches(groups):
    batch, total = [], 0
    for span, entries in groups:
        size = span[1] - span[0] + 1
        if batch and (len(batch) >= MESH_BATCH_COUNT or total + size > MESH_GROUP_LIMIT):
            yield batch
            batch, total = [], 0
        batch.append((span, entries))
        total += size
    if batch:
        yield batch


def mesh_subset(url, target):
    """Cache only building and infrastructure files from the official glTF ZIP."""
    with requests.Session() as session, tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        session.mount("https://", HTTPAdapter(max_retries=Retry(
            total=2, backoff_factor=.6, status_forcelist=[429, 500, 502, 503, 504],
        )))
        headers, tail = mesh_response(session, url, "-2000000", 2_000_000)
        tail_span, tail = parse_mesh_part(headers, tail)
        partial = Path(tmp) / target.name
        with ZipFile(BytesIO(tail)) as archive, ZipFile(partial, "w", ZIP_DEFLATED) as subset:
            entries = sorted(archive.infolist(), key=lambda row: row.header_offset)
            wanted = [row for row in entries if row.filename.startswith(("BUILDING/", "INFRASTRUCTURE/"))
                      and row.filename.endswith((".gltf", ".bin"))]
            if wanted:
                # ZipFile offsets are relative to the tail slice. Restore source offsets
                # and then make each member relative to its fetched group.
                origin = -tail_span[0]
                for batch in mesh_batches(mesh_groups(wanted, origin)):
                    spans = [span for span, _ in batch]
                    try:
                        parts = mesh_ranges(session, url, spans)
                    except MeshRangeError:
                        # Some gateways support a single span but reject multipart ranges.
                        parts = {}
                        for span in spans:
                            parts.update(mesh_ranges(session, url, [span]))
                    for span, members in batch:
                        data = parts[span]
                        archive.fp = BytesIO(data)
                        archive.start_dir = len(data)
                        for original in members:
                            entry = copy(original)
                            offset = origin + span[0]
                            entry.header_offset -= offset
                            entry._end_offset -= offset
                            with archive.open(entry) as source, subset.open(entry.filename, "w") as destination:
                                shutil.copyfileobj(source, destination)
        partial.replace(target)


def cache_sources(areas, raw, offline):
    """Download each shared sheet once, reusing matching legacy cache entries."""
    cache = raw / "region_sheets"
    cache.mkdir(parents=True, exist_ok=True)
    existing_meshes = {}
    for catalog in raw.glob("*-3d-sheet.geojson"):
        zip_path = raw / f"{catalog.name.removesuffix('-3d-sheet.geojson')}-mesh.zip"
        if zip_path.exists():
            doc = json.loads(catalog.read_bytes())
            for feature in doc["features"]:
                existing_meshes[feature["properties"]["SHEETNO"]] = zip_path
    meshes = {key: props for area in areas.values() for key, (props, _) in area["mesh_index"].items()}
    photos = {key: props for area in areas.values() for key, (props, _) in area["photo_index"].items()}
    mesh_paths = {key: existing_meshes.get(key, cache / f"mesh-{key}.zip") for key in meshes}
    photo_paths = {key: cache / f"tdop-{key}.tif" for key in photos}

    def get_mesh(key):
        target = mesh_paths[key]
        if not target.exists():
            if offline:
                raise FileNotFoundError(f"Offline 3D sheet missing: {key}")
            mesh_subset(meshes[key]["Format_glTF"], target)

    def get_photo(key):
        target = photo_paths[key]
        if target.exists():
            return
        archive_path = raw / f"tdop-{key}.zip"
        if not archive_path.exists():
            if offline:
                raise FileNotFoundError(f"Offline orthophoto sheet missing: {key}")
            partial = archive_path.with_suffix(".download")
            subprocess.run([
                "curl.exe" if os.name == "nt" else "curl", "--fail", "--location", "--silent",
                "--show-error", "--retry", "2", "--max-time", "900", "--output", str(partial),
                photos[key]["DOWNLOAD_LINK"],
            ], check=True, capture_output=True)
            with ZipFile(partial):
                pass
            partial.replace(archive_path)
        with ZipFile(archive_path) as archive:
            member = next(name for name in archive.namelist() if name.lower().endswith((".tif", ".tiff")))
            partial = target.with_suffix(".part")
            with archive.open(member) as source, partial.open("wb") as destination:
                shutil.copyfileobj(source, destination, length=1024 * 1024)
            partial.replace(target)

    missing_meshes = [key for key, path in mesh_paths.items() if not path.exists()]
    missing_photos = [key for key, path in photo_paths.items() if not path.exists()]
    print(f"Source cache: {len(missing_meshes)} 3D sheets and {len(missing_photos)} orthophotos to prepare "
          f"({sum(not (raw / f'tdop-{key}.zip').exists() for key in missing_photos)} photo downloads).", flush=True)
    failures = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = {pool.submit(get_mesh, key): f"3D {key}" for key in sorted(missing_meshes)}
        jobs.update({pool.submit(get_photo, key): f"orthophoto {key}" for key in sorted(missing_photos)})
        for job in as_completed(jobs):
            label = jobs[job]
            try:
                job.result()
            except Exception as exc:
                message = str(exc) if isinstance(exc, (MeshRangeError, FileNotFoundError)) else type(exc).__name__
                failures.append(f"{label}: {message}")
                print(f"Source failed: {failures[-1]}", flush=True)
            else:
                print(f"Source ready: {label}", flush=True)
    if failures:
        raise RuntimeError("Could not cache the following source sheets:\n" + "\n".join(failures))
    for area in areas.values():
        area["models"] = [mesh_paths[key] for key in sorted(area["mesh_index"])]
        area["photos"] = [photo_paths[key] for key in sorted(area["photo_index"])]


def aligned_extent(geometry, cell):
    left, bottom, right, top = geometry.bounds
    return (math.floor(left / cell) * cell, math.floor(bottom / cell) * cell,
            math.ceil(right / cell) * cell, math.ceil(top / cell) * cell)


def native_mosaic(paths, transform, size, required):
    """Read aligned 25 cm windows from the original sheets and preserve RGB values."""
    height, width = size
    rgb = np.zeros((3, height, width), dtype=np.uint8)
    covered = np.zeros(size, dtype=bool)
    left, top = transform * (0, 0)
    right, bottom = transform * (width, height)
    requested = box(left, bottom, right, top)
    crs = rasterio.crs.CRS.from_epsg(2326)
    for path in paths:
        with rasterio.open(path) as source:
            if source.crs and source.crs.to_epsg() != 2326 and source.crs != crs:
                raise ValueError(f"{path} is outside the Hong Kong 1980 Grid.")
            intersection = requested.intersection(box(*source.bounds))
            if intersection.area == 0:
                continue
            window = from_bounds(*intersection.bounds, transform=source.transform).round_offsets().round_lengths()
            target_window = from_bounds(*intersection.bounds, transform=transform).round_offsets().round_lengths()
            if not source.window_transform(window).almost_equals(
                rasterio.windows.transform(target_window, transform), precision=.0001
            ):
                raise ValueError(f"{path} is misaligned with the 25 cm study grid.")
            rows, cols = target_window.toslices()
            rgb[:, rows, cols] = source.read([1, 2, 3], window=window)
            covered[rows, cols] = True
    if np.any(required & ~covered):
        raise ValueError("The orthophoto mosaic has missing pixels inside the study polygon.")
    # The index can omit offshore sheets beyond the study area.
    return rgb


def assemble_meshes(archives, extent, read_triangles):
    """Read unique mesh parts and group building pieces by their source identifier."""
    buildings = defaultdict(list)
    infrastructure = []
    seen_parts = set()
    left, bottom, right, top = extent
    for path in archives:
        with ZipFile(path) as archive:
            for entry in sorted(archive.namelist()):
                if not entry.endswith(".gltf"):
                    continue
                triangles = read_triangles(archive, entry)
                if not len(triangles):
                    continue
                lower, upper = triangles.min(axis=(0, 1)), triangles.max(axis=(0, 1))
                if upper[0] < left or upper[1] < bottom or lower[0] > right or lower[1] > top:
                    continue
                signature = blake2b(np.ascontiguousarray(triangles).view(np.uint8), digest_size=16).digest()
                key = (entry, signature)
                if key in seen_parts:
                    continue
                seen_parts.add(key)
                if entry.startswith("BUILDING/"):
                    buildings[Path(entry).stem].append(triangles)
                else:
                    infrastructure.append(triangles)
    return {key: np.concatenate(parts) for key, parts in buildings.items()}, infrastructure


def clipped_wall_parts(wall, normal, tangent, offset, boundary):
    """Clip in along-wall/height coordinates using the horizontal study outline."""
    start, low, stop, high = wall.bounds
    ends = offset * normal + np.array([start, stop])[:, None] * tangent
    sections = LineString(ends).intersection(boundary)
    for line in getattr(sections, "geoms", (sections,)):
        if line.geom_type != "LineString" or line.is_empty or line.length < .001:
            continue
        distances = np.asarray(line.coords) @ tangent
        yield wall.intersection(box(distances.min() - 1e-7, low, distances.max() + 1e-7, high))
