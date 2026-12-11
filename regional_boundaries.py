"""Georeference manual traces of the four supplied map screenshots."""
import json
from pathlib import Path

import numpy as np
from pyproj import Transformer
from shapely import make_valid
from shapely.geometry import Polygon, mapping
from shapely.ops import transform as transform_geometry

WEB = Transformer.from_crs(4326,3857,always_xy=True)
GRID = Transformer.from_crs(3857,2326,always_xy=True)
# Coordinates below are in the displayed, scaled screenshot frames, not raw image pixels.
# Each control pairs a screenshot landmark with the corresponding OSM position.
CONTROLS = {
    "Central": [
        ("Observation Wheel",563,208,114.1617456,22.2853035,3),
        ("Canossa Hospital",182,626,114.1539757,22.2772425,2),
        ("Tai Kwun",211,407,114.1540707,22.281203,1),
        ("PMQ",60,324,114.1518658,22.2834038,1),
    ],
    "Mong Kok": [
        ("Prince Edward MTR",470,107,114.1683017,22.3244547,4),
        ("Mong Kok MTR",515,391,114.169348,22.3194611,2),
        ("Yau Ma Tei MTR",574,705,114.1706471,22.3128596,2),
        ("Olympic MTR",99,459,114.1602841,22.3176776,4),
        ("Royal Plaza Hotel",703,127,114.1730705,22.3239747,1),
        ("The Cityview",619,643,114.1717217,22.3138474,1),
    ],
    "Kwun Tong": [
        ("Ngau Tau Kok MTR",214,199,114.2189826,22.3154713,5),
        ("Kwun Tong MTR",592,384,114.2265098,22.3121397,5),
        ("Laguna Park",604,666,114.2264507,22.3070878,1),
        ("Nina Hotel Kowloon East",227,255,114.2189915,22.314217,1),
    ],
    "Tin Shui Wai": [
        ("Tsui Sing Lau Pagoda",493,604,114.0061193,22.4488061,4),
        ("Harbour Plaza Resort City",449,400,114.0039473,22.458113,4),
        ("Tin Yan Estate",276,257,113.9961107,22.4634639,.5),
    ],
}

# The vertices follow the red outline, including the harbour piers and the narrow
# western strip in Tin Shui Wai. These are user-defined study areas, not OZPs.
TRACES = {
    "Central": [
        (22,363),(44,334),(68,329),(81,276),(62,271),(92,262),(137,240),(154,252),
        (203,180),(166,158),(173,132),(175,110),(195,120),(276,39),(271,75),
        (296,86),(306,51),(320,54),(313,89),(345,99),(352,60),(367,63),(362,92),
        (361,100),(388,107),(396,75),(409,76),(403,113),(428,121),(438,87),
        (451,91),(445,127),(478,136),(486,102),(501,105),(492,143),(518,153),
        (532,119),(545,123),(532,158),(557,168),(568,139),(584,143),(572,176),
        (591,189),(614,181),(618,188),(596,197),(602,228),(626,217),(630,225),
        (605,238),(608,262),(627,279),(716,318),(767,335),(829,336),(853,353),
        (903,359),(890,401),(886,465),(869,483),(865,510),(858,530),(822,582),
        (825,608),(828,633),(802,672),(730,707),(706,751),(674,738),(641,731),
        (642,715),(622,708),(605,693),(607,670),(590,663),(572,677),(567,703),
        (551,716),(527,723),(506,718),(461,697),(428,693),(392,703),(333,689),
        (354,681),(366,671),(353,626),(324,606),(304,570),(279,550),(244,545),
        (213,559),(200,556),(195,515),(184,496),(154,486),(118,464),(77,428),(55,405),
    ],
    "Mong Kok": [
        (239,47),(405,39),(588,32),(731,24),(755,34),(717,102),(698,134),
        (685,164),(663,239),(661,270),(664,302),(684,384),(736,505),(693,570),
        (645,642),(566,651),(470,671),(414,680),(424,725),(364,732),(294,744),
        (269,750),(242,738),(226,724),(205,696),(169,611),(145,535),(122,475),
        (181,450),(254,427),(279,418),(310,415),(364,416),(356,368),(340,276),
        (328,218),(319,164),(309,95),(288,78),(262,58),
    ],
    "Kwun Tong": [
        (72,338),(119,294),(177,237),(199,215),(269,239),(343,270),(435,302),
        (456,253),(440,143),(480,129),(469,96),(498,84),(531,95),(589,75),
        (600,68),(616,74),(633,41),(657,50),(690,47),(709,56),(725,82),(740,121),
        (750,194),(758,261),(764,321),(768,359),(765,389),(796,398),(837,413),
        (823,467),(801,502),(790,525),(790,531),(801,539),(785,555),(762,569),
        (711,582),(656,597),(622,606),(577,638),(537,674),(493,708),(416,752),
        (440,724),(469,701),(495,682),(541,629),(603,584),(610,592),(557,639),
        (514,683),(445,732),(419,739),(391,730),(356,713),(328,733),(325,727),
        (350,700),(359,681),(332,641),(311,610),(284,631),(231,666),(226,659),
        (272,622),(303,599),(287,575),(266,592),(264,585),(282,570),(262,543),
        (239,554),(212,519),(179,477),(140,432),(111,392),
    ],
    "Tin Shui Wai": [
        (187,310),(209,282),(230,250),(254,203),(279,154),(303,100),(325,64),
        (341,48),(366,36),(403,27),(443,32),(474,40),(507,42),(534,37),(555,26),
        (574,60),(595,92),(612,126),(607,145),(617,150),(623,134),(656,199),
        (604,220),(572,242),(546,257),(552,320),(556,385),(558,453),(560,518),
        (561,560),(524,593),(470,649),(421,693),(376,735),(329,781),(336,736),
        (341,684),(335,651),(326,623),(317,607),(295,570),(273,529),(252,487),
        (229,449),(210,418),(200,389),
    ],
}

IMAGES = dict(Central="image-1796963771478.png", **{"Mong Kok":"image-1796963825772.png",
    "Kwun Tong":"image-1796963798682.png","Tin Shui Wai":"image-1796963850503.png"})


def boundaries():
    features=[]
    for name,outline in TRACES.items():
        controls=CONTROLS[name]
        xy=np.array([[x,y] for _,x,y,*_ in controls],dtype=float)
        e,n=WEB.transform([r[3] for r in controls],[r[4] for r in controls])
        targets=np.column_stack((e,n))
        # North-up Web Mercator uses the same scale in both axes. Fitting one
        # scale avoids distorting the screenshot between imperfect POI markers.
        weights=np.array([r[5] for r in controls])
        screen=np.average(xy,axis=0,weights=weights)
        center=np.average(targets,axis=0,weights=weights)
        xy0=(xy-screen)*[1,-1]
        factor=np.sum(weights[:,None]*xy0*(targets-center))/np.sum(weights[:,None]*xy0**2)
        errors=np.linalg.norm(targets-(center+factor*xy0),axis=1)
        rmse=float(np.sqrt(np.average(errors**2,weights=weights)))
        pixels=np.asarray(outline)
        web=center+factor*(pixels-screen)*[1,-1]
        x,y=GRID.transform(*web.T)
        polygon=make_valid(Polygon(np.column_stack((x,y))))
        if polygon.geom_type not in ("Polygon","MultiPolygon"):
            raise ValueError(f"Nonpolygon outline for {name}")
        features.append(dict(type="Feature",geometry=mapping(polygon),properties=dict(
            name=name,source=IMAGES[name],boundary_type="Approximate trace of supplied screenshot",
            control_count=len(controls),weighted_control_rmse_m=round(rmse,1),
            max_control_residual_m=round(float(errors.max()),1),
            screen_scale_web_m_per_pixel=round(float(factor),3))))
        print(name,round(polygon.area/1e6,3),round(rmse,1),np.round(errors,1),flush=True)
    return dict(type="FeatureCollection",crs={"type":"name","properties":{"name":"EPSG:2326"}},
                features=features)


if __name__=="__main__":
    dest=Path(__file__).resolve().parent/"data/regional/regions-2326.geojson"
    dest.parent.mkdir(parents=True,exist_ok=True)
    dest.write_text(json.dumps(boundaries(),indent=2),encoding="utf-8")

