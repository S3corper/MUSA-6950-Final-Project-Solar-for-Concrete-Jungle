"""Regional solar screening for the four screenshot-traced study boundaries."""
import argparse
import base64
import gzip
import json
from concurrent.futures import ThreadPoolExecutor
from itertools import chain
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pandas as pd
import pvlib
import rasterio
import requests
from pyproj import Geod, Transformer
from rasterio.features import geometry_window, rasterize, shapes
from rasterio.transform import from_origin
from shapely import orient_polygons, transform
from shapely.geometry import box, mapping, shape

from hourly_solar import DATES, HK, weather

CRS = 2326
GRID = 4.0
BUFFER = 174
AZ_STEP = 10
ALT_STEP = 1
BEARINGS = 360 // AZ_STEP
WGS = Transformer.from_crs(CRS, 4326, always_xy=True)
TO_GRID = Transformer.from_crs(4326, CRS, always_xy=True)
API = ("https://portal.csdi.gov.hk/server/rest/services/common/"
       "landsd_rcd_1637211194312_35158/MapServer/0/query")
PAGE = 1000
NON_LAND_CLASSES = (0, 91, 92)


def mapped_land_area(archive, boundary):
    """Clip the classified 10 m land mask to the supplied boundary and sum its area."""
    with ZipFile(archive) as package:
        member = next(name for name in package.namelist() if name.lower().endswith("/blu.tif"))
    with rasterio.open(f"zip://{archive.resolve().as_posix()}!{member}") as source:
        # The official GeoTIFF encodes Hong Kong Grid as WKT, which some GDAL
        # versions do not identify by EPSG number. Use its actual CRS instead.
        to_raster = Transformer.from_crs(CRS, source.crs, always_xy=True).transform
        to_grid = Transformer.from_crs(source.crs, CRS, always_xy=True).transform
        raster_boundary = transform(boundary, to_raster, interleaved=False)
        window = geometry_window(source, [mapping(raster_boundary)])
        classes = source.read(1, window=window, masked=True)
        # Code 0 is background; 91 and 92 are mapped water bodies.
        land = ~np.ma.getmaskarray(classes) & ~np.isin(classes.data, NON_LAND_CLASSES)
        polygons = shapes(land.astype("uint8"), mask=land, transform=source.window_transform(window))
        # Intersect polygons rather than counting pixels by their centers at the shoreline.
        area_m2 = 0.
        for geometry, _ in polygons:
            land_polygon = shape(geometry)
            if not land_polygon.is_valid:
                land_polygon = land_polygon.buffer(0)
            clipped = land_polygon.intersection(raster_boundary)
            area_m2 += transform(clipped, to_grid, interleaved=False).area
    if not 0 < area_m2 <= boundary.area + .001:
        raise ValueError("Computed land area must be positive and within the study boundary.")
    return area_m2 / 1e6


def retrieve(path, polygon):
    if path.exists():
        return json.loads(path.read_bytes())["features"]
    params = dict(where="1=1", geometry=",".join(map(str,polygon.bounds)),
                  geometryType="esriGeometryEnvelope", inSR=CRS, outSR=CRS,
                  spatialRel="esriSpatialRelIntersects")
    with requests.Session() as session:
        def query(**options):
            response = session.get(API,params=params|options,timeout=50)
            response.raise_for_status()
            data = response.json()
            if "error" in data:
                raise RuntimeError(str(data["error"]))
            return data
        identifiers = sorted(query(f="json",returnIdsOnly="true")["objectIds"])
        features = []
        for i in range(0,len(identifiers),PAGE):
            chunk = identifiers[i:i+PAGE]
            page = query(f="geojson",resultOffset=i,resultRecordCount=PAGE,orderByFields="OBJECTID",
                         outFields="OBJECTID,BuildingCSUID,BuildingNameEN,BaseHeight,TopHeight")
            if [f["properties"]["OBJECTID"] for f in page["features"]] != chunk:
                raise ValueError(f"Source footprint count mismatch at offset {i}")
            features.extend(page["features"])
    if len({f["properties"]["OBJECTID"] for f in features}) != len(identifiers):
        raise ValueError("Duplicate or missing building blocks in download")
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(dict(type="FeatureCollection",features=features),separators=(",",":")),
                    encoding="utf-8")
    return features


def parts(geometry):
    if geometry.geom_type=="Polygon" and not geometry.is_empty:
        yield geometry
    elif hasattr(geometry,"geoms"):
        for part in geometry.geoms:
            yield from parts(part)


def geometry_xyz(xy, z):
    lon,lat=WGS.transform(*np.asarray(xy).T)
    return np.round(np.column_stack((lon,lat,np.broadcast_to(z,np.size(lon)))),7).ravel().tolist()


def setup(features, boundary):
    blocks=[]
    reporting=0
    unknown=[]
    obstacle_zone=boundary.buffer(BUFFER+10)
    for feature in features:
        if not feature["geometry"]:continue
        polygon=shape(feature["geometry"])
        if not polygon.is_valid:polygon=polygon.buffer(0)
        if polygon.is_empty or not obstacle_zone.intersects(polygon):continue
        prop=feature["properties"]
        inside=boundary.covers(polygon.representative_point())
        reporting+=int(inside)
        base,top=prop["BaseHeight"],prop["TopHeight"]
        if base is None or top is None or not np.isfinite([base,top]).all() or top<=base:
            if inside:
                unknown.extend(geometry_xyz(np.asarray(part.exterior.coords)[:,:2],1.0)
                               for part in parts(polygon))
            continue
        blocks.append(dict(shape=orient_polygons(polygon), inside=inside, base=float(base), top=float(top),
                           id=f'{prop["BuildingCSUID"] or "block"}-{prop["OBJECTID"]}',
                           name=prop["BuildingNameEN"] or ""))
    blocks.sort(key=lambda item:item["top"])
    left,bottom,right,top=obstacle_zone.bounds
    left,bottom=np.floor(np.array([left,bottom])/GRID)*GRID
    width,height=np.ceil((np.array([right,top])-np.array([left,bottom]))/GRID).astype(int)
    shape_size=(height,width)
    affine=from_origin(left,bottom+height*GRID,GRID,GRID)
    owners=rasterize(((b["shape"],i+1) for i,b in enumerate(blocks)),
                     out_shape=shape_size,transform=affine,dtype="int32")
    # Zero means no mapped obstruction, not a measured terrain elevation.
    tops=np.array([-np.inf]+[b["top"] for b in blocks])
    return blocks,owners,tops[owners],affine,reporting,unknown


def roof_rectangles(owners, report_ids):
    """Merge equal-owner raster runs into rectangles without polygon triangulation."""
    rectangles={}
    active={}
    # An empty final row closes any runs that reach the bottom of the raster.
    empty=np.zeros(owners.shape[1],dtype=owners.dtype)
    for row, owner_row in enumerate(chain(owners,(empty,))):
        edges=np.r_[0,np.flatnonzero(owner_row[1:]!=owner_row[:-1])+1,len(owner_row)]
        next_active={}
        for left,right in zip(edges[:-1],edges[1:]):
            owner=int(owner_row[left])
            if report_ids[owner]:
                key=(owner-1,int(left),int(right))
                next_active[key]=active.pop(key,row)
        for (block,left,right),top in active.items():
            rectangles.setdefault(block,[]).append((left,top,right,row))
        active=next_active
    return rectangles


def modeled_surfaces(blocks,owners,dsm,affine):
    report_ids=np.array([False]+[b["inside"] for b in blocks])
    rr,cc=np.where(report_ids[owners])
    ids=owners[rr,cc]-1
    rx,ry=affine*(cc+.5,rr+.5)
    roof=np.column_stack((rx,ry,dsm[rr,cc]))
    # Emit two triangles per merged rectangle. The geometry covers exactly the
    # original 4 m cells, including holes and diagonal contacts between roof parts.
    roof_area=np.bincount(ids,minlength=len(blocks))*GRID**2
    roofs=[]
    for b,rectangles in sorted(roof_rectangles(owners,report_ids).items()):
        left,top,right,bottom=np.asarray(rectangles).T
        x,y=affine*(np.stack((left,left,right,left,right,right),axis=1).ravel(),
                    np.stack((top,bottom,bottom,top,bottom,top),axis=1).ravel())
        roofs.append([b,float(roof_area[b]),geometry_xyz(np.column_stack((x,y)),blocks[b]["top"]+.35)])

    walls,points,weights,wall_indexes,sample_bearings=[],[],[],[],[]
    for idx,b in enumerate(blocks):
        if not b["inside"]:continue
        bottom,top=b["base"],b["top"]
        z_count=max(1,int(np.ceil((top-bottom)/9)))
        elevations=np.linspace(bottom,top,z_count,endpoint=False)+(top-bottom)/z_count/2
        for part in parts(b["shape"]):
            # Both exterior and courtyard rings are oriented so their right side faces air.
            for ring in (part.exterior,*part.interiors):
                coords=np.asarray(ring.coords)[:,:2]
                for p,q in zip(coords[:-1],coords[1:]):
                    dx,dy=q-p
                    length=np.hypot(dx,dy)
                    if length<.18:continue
                    normal=np.array([dy,-dx])/length
                    bearing=int(np.rint(np.degrees(np.arctan2(*normal))/AZ_STEP))%BEARINGS
                    wall_index=len(walls)
                    walls.append([idx,bearing,length*(top-bottom),
                                  geometry_xyz([p,q,q,p,q,p],[bottom,bottom,top,bottom,top,top])])
                    n=max(1,int(np.ceil(length/8)))
                    xy=p+(q-p)*((np.arange(n)+.5)/n)[:,None]+normal*(GRID*.85)
                    flat=np.column_stack((np.repeat(xy,z_count,axis=0),np.tile(elevations,n)))
                    points.extend(flat.tolist())
                    weights.extend([length*(top-bottom)/len(flat)]*len(flat))
                    wall_indexes.extend([wall_index]*len(flat))
                    sample_bearings.extend([bearing]*len(flat))
    return roof,ids,roofs,np.asarray(points),np.asarray(weights),np.asarray(wall_indexes),np.asarray(sample_bearings),walls


def horizon(points,dsm,affine,azimuth):
    distances=np.arange(GRID,BUFFER+1,GRID)
    angle=np.deg2rad(azimuth)
    offsets=np.column_stack((np.sin(angle)*distances,np.cos(angle)*distances))
    result=np.zeros(len(points),dtype=np.int16)
    for first in range(0,len(points),2048):
        batch=points[first:first+2048]
        xy=batch[:,None,:2]+offsets
        cols=np.floor((xy[:,:,0]-affine.c)/GRID).astype(np.int32)
        rows=np.floor((affine.f-xy[:,:,1])/GRID).astype(np.int32)
        valid=(rows>=0)&(rows<dsm.shape[0])&(cols>=0)&(cols<dsm.shape[1])
        elev=dsm[np.clip(rows,0,dsm.shape[0]-1),np.clip(cols,0,dsm.shape[1]-1)]
        rise=np.where(valid,elev-batch[:,2,None]-.10,-np.inf)
        angle_needed=np.rad2deg(np.arctan(np.maximum(0,(rise/distances).max(axis=1))))
        result[first:first+len(batch)]=np.ceil(angle_needed/ALT_STEP).astype(np.int16)
    return result


def diffuse_and_beam(raw,name,center):
    slug=name.lower().replace(" ","-")
    days=tuple(pd.date_range("2024-01-01","2024-12-31").strftime("%Y-%m-%d"))
    hours=weather(raw,slug,days)
    sun=pvlib.solarposition.get_solarposition(hours.index,center[1],center[0])
    lon,lat,_=Geod(ellps="WGS84").fwd(*center,0,150)
    a=np.array(TO_GRID.transform(*center))
    b=np.array(TO_GRID.transform(lon,lat))
    rotation=np.rad2deg(np.arctan2(*(b-a)))
    az=np.rint((sun.azimuth.to_numpy()+rotation)/AZ_STEP).astype(int)%BEARINGS
    alt=np.maximum(sun.apparent_elevation.to_numpy(),0)
    upper=np.clip(np.floor(alt/ALT_STEP).astype(int),0,89)
    ghi,dni,dhi=hours[["ghi","dni","dhi"]].to_numpy().T
    horizontal_diffuse=np.where(alt>0,np.minimum(ghi,dhi),ghi)
    horizontal_beam=ghi-horizontal_diffuse
    vertical_diffuse=.5*dhi+.10*ghi
    true_bearings=np.arange(BEARINGS)*AZ_STEP-rotation
    cos_incidence=np.cos(np.deg2rad(sun.azimuth.to_numpy()[:,None]-true_bearings))*np.cos(np.deg2rad(alt[:,None]))
    wall_beam=dni[:,None]*np.maximum(cos_incidence,0)*(alt[:,None]>0)
    selected=np.concatenate([np.flatnonzero(hours.index.strftime("%Y-%m-%d")==day) for day in DATES])
    assert len(hours)==8784 and len(selected)==24*len(DATES)
    return az,upper,horizontal_diffuse,horizontal_beam,vertical_diffuse,wall_beam,selected


def solar(dsm,affine,roof,wall,sample_bearing,meteo):
    az,alt,rd,rb,wd,wb,selected=meteo
    roof_annual=np.full(len(roof),rd.sum(),dtype=np.float64)
    wall_annual=np.full(len(wall),wd.sum(),dtype=np.float64)
    roof_hour=np.repeat(rd[selected,None],len(roof),axis=1).astype(np.float32)
    wall_hour=np.repeat(wd[selected,None],len(wall),axis=1).astype(np.float32)
    col=np.floor((wall[:,0]-affine.c)/GRID).astype(int)
    row=np.floor((affine.f-wall[:,1])/GRID).astype(int)
    inside=(row>=0)&(row<dsm.shape[0])&(col>=0)&(col<dsm.shape[1])
    active=np.zeros(len(wall),dtype=bool)
    active[inside]=dsm[row[inside],col[inside]]<=wall[inside,2]+.5
    wall_hour[:,~active]=0
    wall_annual[~active]=0
    for sector in range(BEARINGS):
        tt=np.flatnonzero(az==sector)
        if not len(tt):continue
        out_hours=np.flatnonzero(az[selected]==sector)
        if np.any(rb[tt]>0):
            cut=horizon(roof,dsm,affine,sector*AZ_STEP)
            lookup=np.bincount(alt[tt],weights=rb[tt],minlength=91)[::-1].cumsum()[::-1]
            roof_annual+=lookup[cut]
            for i in out_hours:
                hour=selected[i]
                roof_hour[i]+=rb[hour]*(alt[hour]>=cut)
        front=np.cos(np.deg2rad((sample_bearing-sector)*AZ_STEP))>-.08
        at=np.flatnonzero(active&front)
        if len(at) and np.any(wb[tt]>0):
            cut=horizon(wall[at],dsm,affine,sector*AZ_STEP)
            table=np.zeros((BEARINGS,91))
            for bearing in np.unique(sample_bearing[at]):
                table[bearing]=np.bincount(alt[tt],weights=wb[tt,bearing],minlength=91)[::-1].cumsum()[::-1]
            facing=sample_bearing[at]
            wall_annual[at]+=table[facing,cut]
            for i in out_hours:
                hour=selected[i]
                wall_hour[i,at]+=wb[hour,facing]*(alt[hour]>=cut)
    assert np.isfinite(roof_annual).all() and np.isfinite(wall_annual).all()
    return roof_annual,wall_annual,roof_hour,wall_hour


def encoded(x):
    return base64.b64encode(gzip.compress(np.rint(x).astype("<u2").tobytes(),compresslevel=4)).decode("ascii")


def region(root,name,boundary):
    slug=name.lower().replace(" ","-")
    features=retrieve(root/"data/regional"/f"{slug}-buildings.geojson",boundary.buffer(BUFFER+10))
    blocks,owners,dsm,affine,count,unknown=setup(features,boundary)
    roof,ids,roofs,wall,weights,face_ids,bearings,walls=modeled_surfaces(blocks,owners,dsm,affine)
    center=list(WGS.transform(*boundary.centroid.coords[0]))
    rr,ww,rh,wh=solar(dsm,affine,roof,wall,bearings,diffuse_and_beam(root/"data/raw",name,center))
    assert (rr>=0).all() and (ww>=0).all() and (rh>=0).all() and (wh>=0).all()
    roof_area=np.bincount(ids,minlength=len(blocks))*GRID**2
    wall_area=np.bincount(face_ids,weights,minlength=len(walls))
    roof_ind=np.array([r[0] for r in roofs])
    wall_ind=np.array([wall[0] for wall in walls])
    def roof_reduce(values):
        return np.bincount(ids,values*GRID**2,minlength=len(blocks))[roof_ind]
    def wall_reduce(values):
        return np.bincount(face_ids,values*weights,minlength=len(walls))
    annual_roof=roof_reduce(rr)/1000
    annual_wall=wall_reduce(ww)/1000
    hourly_roof=np.stack([roof_reduce(x)/1000 for x in rh])
    hourly_wall=np.stack([wall_reduce(x)/1000 for x in wh])
    area_roofs=roof_area[roof_ind]
    # Store one mean color per roof block and exterior wall segment; statistics use area weights.
    for i,item in enumerate(roofs):
        item.insert(2,round(float(annual_roof[i]/area_roofs[i]),2))
    for i,item in enumerate(walls):
        item.insert(3,round(float(annual_wall[i]/wall_area[i]),2))
    scope={}
    for i,var in enumerate(blocks):
        if not var["inside"]:continue
        r=roof_ind==i;w=wall_ind==i
        scope[i]=dict(id=var["id"],name=var["name"],roof=float(annual_roof[r].sum()),
                      wall=float(annual_wall[w].sum()),hourRoof=hourly_roof[:,r].sum(axis=1).round(5).tolist(),
                      hourWall=hourly_wall[:,w].sum(axis=1).round(5).tolist())
    total_roof,total_wall=float(annual_roof.sum()),float(annual_wall.sum())
    assert abs(sum(v["roof"] for v in scope.values())-total_roof)<.001
    assert abs(sum(v["wall"] for v in scope.values())-total_wall)<.001
    floor_area=float(area_roofs.sum())
    land_km2=mapped_land_area(root/"data/raw/pland-2025-land-use.zip",boundary)
    stats=dict(region=name,area_km2=round(boundary.area/1e6,4),land_km2=land_km2,catalog_blocks=count,
               modeled_blocks=len(scope),excluded_height_blocks=count-len(scope),roof_m2=floor_area,
               wall_m2=float(wall_area.sum()),annual_roof_kwh=total_roof,annual_wall_kwh=total_wall,
               annual_roof_mwh_per_land_km2=total_roof/1000/land_km2,
               annual_wall_mwh_per_land_km2=total_wall/1000/land_km2,
               annual_total_mwh_per_land_km2=(total_roof+total_wall)/1000/land_km2)
    print(stats,flush=True)
    rings=[geometry_xyz(np.asarray(part.exterior.coords)[:,:2],0) for part in parts(boundary)]
    return dict(center=center,extent=list(WGS.transform_bounds(*boundary.bounds)),rings=rings,
                roofs=roofs,walls=walls,blocks=scope,stats=stats,missingRings=unknown,
                roofWh=encoded(hourly_roof*1000/area_roofs),wallWh=encoded(hourly_wall*1000/wall_area),
                hours=dict(roof=hourly_roof.sum(axis=1).tolist(),wall=hourly_wall.sum(axis=1).tolist()))


def build(root):
    doc=json.loads((root/"data/regional/regions-2326.geojson").read_bytes())
    args=[(root,f["properties"]["name"],shape(f["geometry"])) for f in doc["features"]]
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(lambda arg:region(*arg),args))
    out=root/"outputs"
    pd.DataFrame([r["stats"] for r in results]).to_csv(out/"regional_solar_summary.csv",index=False)
    rows=[]
    for result in results:
        stats=result["stats"]
        land=stats["land_km2"]
        for day_index,day in enumerate(DATES):
            for hour in range(24):
                idx=day_index*24+hour
                roof=result["hours"]["roof"][idx]
                wall=result["hours"]["wall"][idx]
                rows.append(dict(region=stats["region"],date_hkt=day,hour_hkt=hour,land_km2=land,
                                 roof_kwh=roof,wall_kwh=wall,roof_kwh_per_land_km2=roof/land,
                                 wall_kwh_per_land_km2=wall/land,total_kwh_per_land_km2=(roof+wall)/land))
    hourly=pd.DataFrame(rows)
    hourly.to_csv(out/"regional_hourly_energy.csv",index=False)
    # Daily comparisons are the sum of the hourly rows, including overnight bins.
    hourly.groupby(["region","date_hkt","land_km2"],sort=False,as_index=False).sum(
        numeric_only=True).drop(columns="hour_hkt").to_csv(out/"regional_daily_energy.csv",index=False)
    template=(root/"regional_solar_template.html").read_text(encoding="utf-8")
    payload=json.dumps(dict(dates=DATES,sites={r["stats"]["region"]:r for r in results}),
                       separators=(",",":"),allow_nan=False)
    (out/"regional_solar_data.json").write_text(payload,encoding="utf-8")
    write_viewers(root,payload,template)
    return pd.DataFrame([r["stats"] for r in results])


def write_viewers(root,payload=None,template=None):
    out=root/"outputs"
    payload=payload if payload is not None else (out/"regional_solar_data.json").read_text(encoding="utf-8")
    template=template if template is not None else (root/"regional_solar_template.html").read_text(encoding="utf-8")
    packed=base64.b64encode(gzip.compress(payload.encode("utf-8"),compresslevel=5)).decode("ascii")
    for mode in ("annual","hourly"):
        (out/f"hk_solar_regional_{mode}.html").write_text(
            template.replace("__REGIONAL_DATA__",packed).replace("__MODE__",mode),encoding="utf-8")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--viewer-only",action="store_true")
    args=parser.parse_args()
    root=Path(__file__).resolve().parent
    if args.viewer_only:
        write_viewers(root)
    else:
        build(root)

