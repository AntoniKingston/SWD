import argparse
from collections import Counter
from dataclasses import asdict, replace
from gzip import compress
from hashlib import file_digest
from io import BytesIO
from itertools import chain
import json
from math import hypot
from pathlib import Path
import re
from xml.etree import ElementTree
from zipfile import ZipFile

import geopandas as gpd
import osmnx as ox
from openpyxl import load_workbook
from shapely.geometry import shape

from swd.data import DATA_PATH, Site, SiteType, Zone

GRID_SIZE = 125
GRID_CODE = re.compile(r"PL_CRS3035RES125mN(\d+)E(\d+)")
PROJECTION = "EPSG:3035"
BOUNDARY_BUFFER = 1000
MAX_ACCESS_METRES = 150
CLOSED_WAY = 250517150
ACTIVITY_CENTRES = ((21.0343, 52.2548), (21.0487, 52.2515), (21.0105, 52.2802))
GUS_URL = (
    "https://geo.stat.gov.pl/atom-web/download/?fileId=219f0aa4aad8ef6a3058001b73ddf3ed"
    "&name=Grid_125_XLS.zip"
)
BOUNDARY_URL = "https://nominatim.openstreetmap.org/lookup?osm_ids=R2553341&format=jsonv2&polygon_geojson=1"
OSM_URL = "https://overpass.kumi.systems/api/interpreter"


def read_boundary(path: Path):
    relation, = json.loads(path.read_text(encoding="utf-8"))
    return gpd.GeoSeries([shape(relation["geojson"])], crs=4326).to_crs(PROJECTION).iloc[0]


def census_cells(path: Path, boundary):
    min_x, min_y, max_x, max_y = boundary.bounds
    with ZipFile(path) as archive:
        for name in sorted(archive.namelist()):
            if not name.endswith(".xlsx"):
                continue
            workbook = load_workbook(BytesIO(archive.read(name)), read_only=True, data_only=True)
            try:
                for code, _, residents in workbook.active.iter_rows(min_row=2, values_only=True):
                    match = GRID_CODE.fullmatch(code or "")
                    if not match or not isinstance(residents, int) or residents <= 0:
                        continue
                    north, east = map(int, match.groups())
                    x, y = east + GRID_SIZE / 2, north + GRID_SIZE / 2
                    if min_x <= x <= max_x and min_y <= y <= max_y:
                        yield code, x, y, residents
            finally:
                workbook.close()


def estimate_day(zones: tuple[Zone, ...]) -> tuple[Zone, ...]:
    centres = gpd.points_from_xy(*zip(*ACTIVITY_CENTRES), crs=4326).to_crs(PROJECTION)
    occupancy = [0.0] * len(zones)
    population = sum(zone.night for zone in zones)
    for centre, share in zip(centres, (0.50, 0.30, 0.20)):
        influence = [max(0, 1 - hypot(zone.x - centre.x, zone.y - centre.y) / 650) for zone in zones]
        total = sum(influence)
        for index, value in enumerate(influence):
            occupancy[index] += 0.20 * population * share * value / total

    raw = [0.80 * zone.night + visits for zone, visits in zip(zones, occupancy)]
    counts = [int(value) for value in raw]
    remainders = sorted(range(len(zones)), key=lambda index: raw[index] - counts[index], reverse=True)
    for index in remainders[:population - sum(counts)]:
        counts[index] += 1
    return tuple(replace(zone, day=count) for zone, count in zip(zones, counts))


def prepare_zones(cells, boundary, graph) -> tuple[Zone, ...]:
    rows = sorted(cells)
    points = gpd.GeoDataFrame(
        rows, columns=["id", "x", "y", "night"],
        geometry=gpd.points_from_xy([row[1] for row in rows], [row[2] for row in rows]),
        crs=PROJECTION,
    )
    points = points[points.geometry.intersects(boundary)]
    nodes, distances = ox.distance.nearest_nodes(
        graph, X=points.x.to_numpy(), Y=points.y.to_numpy(), return_dist=True,
    )
    return estimate_day(tuple(
        Zone(row.id, row.x, row.y, int(node) if distance <= MAX_ACCESS_METRES else None,
             round(float(distance), 2), row.night, 0)
        for row, node, distance in zip(points.itertuples(), nodes, distances)
    ))


def spatial_sample(zones: tuple[Zone, ...], step: int) -> list[Zone]:
    tiles = {}
    visited = set()
    for zone in sorted(zones, key=lambda zone: (-zone.night, zone.id)):
        tile = int(zone.x // step), int(zone.y // step)
        if zone.node is not None and zone.node not in visited and tile not in tiles:
            tiles[tile] = zone
            visited.add(zone.node)
    return [tiles[tile] for tile in sorted(tiles)]


def candidate_sites(zones: tuple[Zone, ...]) -> tuple[Site, ...]:
    hubs, small = spatial_sample(zones, 850), spatial_sample(zones, 325)
    sites = []
    for index, zone in enumerate(hubs, start=1):
        for size in (1, 2):
            variation = index % 4
            sites.extend((
                Site(f"A{index:02d}-{size}", zone.id, zone.node, SiteType.ADAPTATION,
                     size * (500 + 50 * variation), size * (2800 + 300 * variation), size * 50, 2),
                Site(f"B{index:02d}-{size}", zone.id, zone.node, SiteType.DEDICATED,
                     size * (1500 + 100 * variation), size * (11500 + 1000 * variation), size * 120, 4),
            ))
    for index, zone in enumerate(small, start=1):
        sites.append(Site(f"R{index:02d}", zone.id, zone.node, SiteType.DISTRIBUTED,
                          50, 260 + 25 * (index % 5), 6, 1))
    return tuple(sites)


def network_rows(osm_path: Path, boundary):
    network = ox.graph_from_xml(osm_path, bidirectional=True, simplify=False, retain_all=True)
    network = ox.projection.project_graph(network, to_crs=PROJECTION)
    geo_nodes = ox.convert.graph_to_gdfs(network, edges=False)
    buffer = boundary.buffer(BOUNDARY_BUFFER)
    network = network.subgraph(geo_nodes.index[geo_nodes.geometry.intersects(buffer)]).copy()
    network = ox.truncate.largest_component(network, strongly=False)

    edges = {}
    for start, end, attributes in network.edges(data=True):
        if start == end or attributes["length"] <= 0:
            continue
        key = tuple(sorted((start, end)))
        edge = round(attributes["length"], 2), attributes["osmid"] == CLOSED_WAY
        previous = edges.get(key)
        if previous is None or edge[1] < previous[1] or (edge[1] == previous[1] and edge[0] < previous[0]):
            edges[key] = edge
    if not any(closed for _, closed in edges.values()):
        raise ValueError(f"W ekstrakcie OSM brakuje odcinka scenariusza {CLOSED_WAY}.")

    return network, [(*pair, *edge) for pair, edge in sorted(edges.items())]


def build(boundary_path: Path, osm_path: Path, census_path: Path, output: Path):
    boundary = read_boundary(boundary_path)
    graph, edges = network_rows(osm_path, boundary)
    zones = prepare_zones(census_cells(census_path, boundary), boundary, graph)
    sites = candidate_sites(zones)
    osm_date = next(element.get("osm_base") for _, element in ElementTree.iterparse(osm_path, events=["start"])
                    if element.tag == "meta")
    polygons = boundary.geoms if boundary.geom_type == "MultiPolygon" else (boundary,)
    data = {
        "metadata": {
            "district": "Warszawa · Praga-Północ",
            "crs": PROJECTION,
            "grid_m": GRID_SIZE,
            "osm_snapshot": osm_date,
            "osm_relation": 2553341,
            "closure_osm_way": CLOSED_WAY,
            "max_access_m": MAX_ACCESS_METRES,
            "buffer_m": BOUNDARY_BUFFER,
            "sources": {"census": GUS_URL, "boundary": BOUNDARY_URL, "network": OSM_URL},
            "sha256": {path.name: sha256(path) for path in (boundary_path, osm_path, census_path)},
        },
        "nodes": [(node, round(attr["x"], 2), round(attr["y"], 2))
                  for node, attr in sorted(graph.nodes(data=True))],
        "edges": edges,
        "boundary": [list(ring.coords) for ring in chain.from_iterable(
            (polygon.exterior, *polygon.interiors) for polygon in polygons
        )],
        "zones": [asdict(zone) for zone in zones],
        "sites": [asdict(site) for site in sites],
    }
    output.write_bytes(compress(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode(), mtime=0))
    print(f"{len(zones)} pól, {sum(zone.night for zone in zones)} osób, "
          f"{len(graph)} węzłów, {len(edges)} odcinków")
    print(Counter(site.kind for site in sites))


def sha256(path: Path) -> str:
    with path.open("rb") as file:
        return file_digest(file, "sha256").hexdigest()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Przygotuj lokalny wyciąg GIS dla Pragi-Północ.")
    parser.add_argument("--boundary", type=Path, required=True)
    parser.add_argument("--osm", type=Path, required=True)
    parser.add_argument("--census", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=DATA_PATH)
    arguments = parser.parse_args()
    build(arguments.boundary, arguments.osm, arguments.census, arguments.output)
