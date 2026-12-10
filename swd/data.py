from dataclasses import dataclass
from enum import StrEnum
from gzip import open as gzip_open
import json
from pathlib import Path

import networkx as nx

DEFAULT_WALK_MINUTES = 15
WALK_LIMIT_SECONDS = DEFAULT_WALK_MINUTES * 60
DEFAULT_SPEED = 4.5
MAINTENANCE_YEARS = 10
DATA_PATH = Path(__file__).resolve().parents[1] / "data" / "praga_polnoc.json.gz"


class Scenario(StrEnum):
    DAY = "Dzień"
    NIGHT = "Noc"
    DISRUPTION = "Dzień · zamknięte przejście"


class SiteType(StrEnum):
    ADAPTATION = "Adaptacja"
    DEDICATED = "Budowa dedykowana"
    DISTRIBUTED = "Małe ukrycie"


@dataclass(frozen=True)
class Zone:
    id: str
    x: float
    y: float
    node: int | None
    access_m: float
    night: int
    day: int

    def population(self, scenario: Scenario) -> int:
        return self.night if scenario == Scenario.NIGHT else self.day


@dataclass(frozen=True)
class Site:
    id: str
    slot: str
    node: int
    kind: SiteType
    capacity: int
    capex: int
    annual_cost: int
    protection: int


@dataclass(frozen=True)
class Edge:
    start: int
    end: int
    metres: float
    closed: bool


@dataclass(frozen=True)
class District:
    nodes: dict[int, tuple[float, float]]
    edges: tuple[Edge, ...]
    boundary: tuple[tuple[tuple[float, float], ...], ...]
    zones: tuple[Zone, ...]
    sites: tuple[Site, ...]
    metadata: dict

    def walking_network(self, scenario: Scenario) -> nx.Graph:
        graph = nx.Graph()
        graph.add_nodes_from(self.nodes)
        graph.add_weighted_edges_from(
            (edge.start, edge.end, edge.metres) for edge in self.edges
            if scenario != Scenario.DISRUPTION or not edge.closed
        )
        return graph


def load_district(path: Path = DATA_PATH) -> District:
    with gzip_open(path, "rt", encoding="utf-8") as file:
        data = json.load(file)

    return District(
        nodes={node: (x, y) for node, x, y in data["nodes"]},
        edges=tuple(Edge(*edge) for edge in data["edges"]),
        boundary=tuple(tuple(map(tuple, ring)) for ring in data["boundary"]),
        zones=tuple(Zone(**zone) for zone in data["zones"]),
        sites=tuple(Site(**(site | {"kind": SiteType(site["kind"])})) for site in data["sites"]),
        metadata=data["metadata"],
    )
