from collections import Counter
from itertools import chain

import networkx as nx
import plotly.graph_objects as go

from swd.data import DEFAULT_WALK_MINUTES, District, Scenario
from swd.model import PlanEvaluation, allowable_distance

COLORS = {
    "Adaptacja": "#0f766e",
    "Budowa dedykowana": "#244a9b",
    "Małe ukrycie": "#a65b05",
}


def isochrone_segments(
    district: District, scenario: Scenario, site_nodes: tuple[int, ...], speed: float,
    minutes: int = DEFAULT_WALK_MINUTES,
):
    if not site_nodes:
        return ()
    limit = allowable_distance(speed, minutes)
    graph = district.walking_network(scenario)
    distances = nx.multi_source_dijkstra_path_length(graph, site_nodes, cutoff=limit, weight="weight")
    segments = []
    for edge in district.edges:
        if scenario == Scenario.DISRUPTION and edge.closed:
            continue
        start = district.nodes[edge.start]
        end = district.nodes[edge.end]
        forward = max(0, limit - distances.get(edge.start, float("inf"))) / edge.metres
        backward = max(0, limit - distances.get(edge.end, float("inf"))) / edge.metres
        if forward + backward >= 1:
            segments.append((start, end))
        else:
            if forward:
                segments.append((start, interpolate(start, end, forward)))
            if backward:
                segments.append((end, interpolate(end, start, backward)))
    return tuple(segments)


def interpolate(start, end, portion):
    return tuple(a + portion * (b - a) for a, b in zip(start, end))


def district_map(district: District, result: PlanEvaluation | None, scenario: Scenario, speed: float) -> go.Figure:
    boundary = tuple(chain.from_iterable(district.boundary))
    min_x = min(x for x, _ in boundary)
    min_y = min(y for _, y in boundary)
    max_x = max(x for x, _ in boundary)
    max_y = max(y for _, y in boundary)

    def coordinates(x, y):
        return (x - min_x) / 1000, (y - min_y) / 1000

    def lines(paths, color, width, name, *, legend=True):
        x_points, y_points = [], []
        for path in paths:
            for x, y in path:
                display_x, display_y = coordinates(x, y)
                x_points.append(display_x)
                y_points.append(display_y)
            x_points.append(None)
            y_points.append(None)
        return go.Scattergl(
            x=x_points, y=y_points, mode="lines", line=dict(color=color, width=width),
            name=name, hoverinfo="skip", showlegend=legend,
        )

    figure = go.Figure()
    figure.add_trace(lines(((district.nodes[edge.start], district.nodes[edge.end]) for edge in district.edges),
                           "#ccd6de", 1, "Sieć piesza OSM"))
    figure.add_trace(lines(district.boundary, "#64748b", 1.8, "Granica dzielnicy"))
    metrics = result.scenarios.get(scenario) if result else None
    if metrics:
        segments = isochrone_segments(district, scenario, tuple(site.node for site in result.plan.sites), speed,
                                      result.walk_minutes)
        figure.add_trace(lines(segments, "#14a58b", 2, f"Dojście w {result.walk_minutes} min"))
        coverage = {item.zone.id: item for item in metrics.zones}
    else:
        coverage = {}

    if scenario == Scenario.DISRUPTION:
        figure.add_trace(lines(((district.nodes[edge.start], district.nodes[edge.end])
                                for edge in district.edges if edge.closed),
                               "#ca3b40", 5, "Odcinek wyłączony w symulacji"))

    zones = [zone for zone in district.zones if zone.population(scenario) > 0]
    x, y = zip(*(coordinates(zone.x, zone.y) for zone in zones))
    markers = dict(
        size=[4 + min(12, (zone.population(scenario) / 7) ** 0.5) for zone in zones],
        color="#64748b", symbol="square", opacity=0.82,
    )
    hover = "%{text} osób w polu"
    counts = None
    if metrics:
        markers.update(
            color=[coverage[zone.id].assigned / zone.population(scenario) for zone in zones],
            cmin=0, cmax=1, colorscale=[[0, "#cc5a45"], [0.5, "#e6b45e"], [1, "#14816c"]],
            showscale=True, colorbar=dict(title="Z miejscem", tickvals=[0, 0.5, 1], tickformat=".0%",
                                         len=0.33, thickness=10, y=0.7),
        )
        counts = [(coverage[zone.id].assigned, coverage[zone.id].without_place, coverage[zone.id].without_route)
                  for zone in zones]
        hover += ("<br>Z miejscem %{customdata[0]}<br>Dojdą, lecz zabrakło miejsc %{customdata[1]}"
                  f"<br>Bez dojścia w {result.walk_minutes} min %{{customdata[2]}}")
    figure.add_trace(go.Scattergl(
        x=x, y=y, mode="markers", name="Pola ludności", marker=markers,
        text=[zone.population(scenario) for zone in zones], customdata=counts,
        hovertemplate=hover + "<extra></extra>",
    ))

    if metrics:
        occupancy = Counter()
        for assignment in metrics.assignments:
            occupancy[assignment.site.id] += assignment.people
        for kind, color in COLORS.items():
            sites = [site for site in result.plan.sites if site.kind == kind]
            if not sites:
                continue
            x, y = zip(*(coordinates(*district.nodes[site.node]) for site in sites))
            figure.add_trace(go.Scattergl(
                x=x, y=y, mode="markers", name=kind,
                marker=dict(size=12, color=color, symbol="diamond", line=dict(color="white", width=1.5)),
                text=[site.id for site in sites],
                customdata=[(occupancy[site.id], site.capacity) for site in sites],
                hovertemplate="%{text}<br>Przydzielono %{customdata[0]} z %{customdata[1]} miejsc"
                              f"<extra>{kind} · obiekt przykładowy</extra>",
            ))

    figure.update_layout(
        height=540, margin=dict(l=12, r=12, t=12, b=28), dragmode="pan",
        paper_bgcolor="#f8fafc", plot_bgcolor="#f8fafc",
        legend=dict(orientation="h", x=0, y=-0.05, font=dict(size=11)),
        xaxis=dict(visible=False, range=[-0.18, (max_x - min_x) / 1000 + 0.18]),
        yaxis=dict(visible=False, range=[-0.18, (max_y - min_y) / 1000 + 0.18],
                   scaleanchor="x", scaleratio=1),
    )
    return figure
