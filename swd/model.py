from collections import Counter
from dataclasses import dataclass
from math import ceil

import networkx as nx

from swd.data import DEFAULT_WALK_MINUTES, MAINTENANCE_YEARS, District, Scenario, Site, Zone
from swd.optimization import STRATEGIES, Plan, optimize_plan
from swd.preferences import Preferences

CUSTOM_PLAN = "Własny plan"
COST_REFERENCE = 50_000


@dataclass(frozen=True)
class Assignment:
    zone: Zone
    site: Site
    people: int
    seconds: int


@dataclass(frozen=True)
class ZoneCoverage:
    zone: Zone
    assigned: int
    without_place: int
    without_route: int

    @property
    def population(self) -> int:
        return self.assigned + self.without_route + self.without_place


@dataclass(frozen=True)
class Metrics:
    assignments: tuple[Assignment, ...]
    zones: tuple[ZoneCoverage, ...]
    population: int
    covered: int
    average_minutes: float | None
    average_protection: float | None

    @property
    def coverage(self) -> float:
        return self.covered / self.population if self.population else 0.0


@dataclass(frozen=True)
class PlanEvaluation:
    plan: Plan
    scenarios: dict[Scenario, Metrics]
    capex: int
    total_cost: int
    capacity: int
    walk_minutes: int = DEFAULT_WALK_MINUTES


@dataclass(frozen=True)
class Assessment:
    evaluation: PlanEvaluation
    contributions: tuple[float, ...]

    @property
    def score(self) -> float:
        return sum(self.contributions)


def allowable_distance(speed: float, minutes: int = DEFAULT_WALK_MINUTES) -> float:
    return minutes * 60 * speed / 3.6


def travel_times(
    district: District, scenario: Scenario, speed: float, minutes: int = DEFAULT_WALK_MINUTES,
) -> dict[str, dict[str, int]]:
    graph = district.walking_network(scenario)
    max_metres = allowable_distance(speed, minutes)
    by_node = {
        node: nx.single_source_dijkstra_path_length(graph, node, cutoff=max_metres, weight="weight")
        for node in sorted({site.node for site in district.sites})
    }
    times = {zone.id: {} for zone in district.zones}
    for zone in district.zones:
        for site in district.sites:
            distance = by_node[site.node].get(zone.node)
            if distance is not None and distance + zone.access_m <= max_metres:
                times[zone.id][site.id] = ceil((distance + zone.access_m) * 3.6 / speed)
    return times


def assign_people(
    zones: tuple[Zone, ...], sites: tuple[Site, ...], scenario: Scenario,
    times: dict[str, dict[str, int]],
) -> tuple[Assignment, ...]:
    flow_network = nx.DiGraph()
    source, sink = "source", "sink"
    flow_network.add_nodes_from((source, sink))
    time_weight = 3 * sum(zone.population(scenario) for zone in zones) + 1
    reachable = []
    sites_by_id = {site.id: site for site in sites}
    for zone in zones:
        residents = zone.population(scenario)
        if residents == 0:
            continue
        flow_network.add_edge(source, zone.id, capacity=residents, weight=0)
        for site_id, seconds in times[zone.id].items():
            if site_id not in sites_by_id:
                continue
            site = sites_by_id[site_id]
            cost = time_weight * seconds + (4 - site.protection)
            flow_network.add_edge(zone.id, site_id, capacity=residents, weight=cost)
            reachable.append((zone, site, seconds))
    if not reachable:
        return ()

    for site in sites:
        flow_network.add_edge(site.id, sink, capacity=site.capacity, weight=0)

    flow = nx.max_flow_min_cost(flow_network, source, sink)
    return tuple(
        Assignment(zone, site, flow[zone.id][site.id], seconds)
        for zone, site, seconds in reachable if flow[zone.id][site.id] > 0
    )


def measure(district: District, plan: Plan, scenario: Scenario, times: dict[str, dict[str, int]]) -> Metrics:
    assignments = assign_people(district.zones, plan.sites, scenario, times)
    assigned_by_zone = Counter()
    for assignment in assignments:
        assigned_by_zone[assignment.zone.id] += assignment.people

    selected = {site.id for site in plan.sites}
    coverage = []
    for zone in district.zones:
        assigned = assigned_by_zone[zone.id]
        remaining = zone.population(scenario) - assigned
        has_route = not selected.isdisjoint(times[zone.id])
        coverage.append(ZoneCoverage(zone, assigned, remaining if has_route else 0, 0 if has_route else remaining))

    covered = sum(assigned_by_zone.values())
    return Metrics(
        assignments=assignments,
        zones=tuple(coverage),
        population=sum(zone.population(scenario) for zone in district.zones),
        covered=covered,
        average_minutes=sum(a.people * a.seconds for a in assignments) / (60 * covered) if covered else None,
        average_protection=sum(a.people * a.site.protection for a in assignments) / covered if covered else None,
    )


def generate_plans(
    district: District, budget: int, design: Scenario, speed: float, custom_ids: tuple[str, ...] = (),
    minutes: int = DEFAULT_WALK_MINUTES,
) -> tuple[PlanEvaluation, ...]:
    normal = travel_times(district, Scenario.DAY, speed, minutes)
    disrupted = travel_times(district, Scenario.DISRUPTION, speed, minutes)
    all_times = {scenario: disrupted if scenario == Scenario.DISRUPTION else normal for scenario in Scenario}
    plans = [optimize_plan(name, district, design, budget, all_times[design]) for name in STRATEGIES]
    if custom_ids:
        sites = tuple(site for site in district.sites if site.id in custom_ids)
        if len(sites) != len(set(custom_ids)):
            raise ValueError("Własny plan zawiera nieznaną opcję.")
        if len({site.slot for site in sites}) != len(sites):
            raise ValueError("Wybierz najwyżej jedną opcję na lokalizację.")
        cost = sum(site.capex for site in sites)
        status = "Wybór użytkownika" if cost <= budget else "Powyżej limitu budżetowego"
        plans.append(Plan(CUSTOM_PLAN, sites, status, cost))

    return tuple(evaluate_plan(district, plan, all_times, minutes) for plan in plans)


def evaluate_plan(district: District, plan: Plan, times, minutes: int = DEFAULT_WALK_MINUTES) -> PlanEvaluation:
    capex = sum(site.capex for site in plan.sites)
    return PlanEvaluation(
        plan=plan,
        scenarios={scenario: measure(district, plan, scenario, times[scenario]) for scenario in Scenario}
        if plan.sites else {},
        capex=capex,
        total_cost=capex + MAINTENANCE_YEARS * sum(site.annual_cost for site in plan.sites),
        capacity=sum(site.capacity for site in plan.sites),
        walk_minutes=minutes,
    )


def normalized_metrics(result: PlanEvaluation, scenario: Scenario) -> tuple[float, ...]:
    metrics = result.scenarios[scenario]
    return (
        metrics.coverage,
        1 - metrics.average_minutes / result.walk_minutes if metrics.average_minutes is not None else 0,
        1 / (1 + result.total_cost / COST_REFERENCE),
        min(result.capacity / metrics.population, 1) if metrics.population else 0,
        (metrics.average_protection - 1) / 3 if metrics.average_protection is not None else 0,
    )


def rank_plans(
    evaluations: tuple[PlanEvaluation, ...], budget: int, scenario: Scenario, preferences: Preferences,
) -> tuple[Assessment, ...]:
    assessments = [
        Assessment(result, tuple(weight * value for weight, value in zip(
            preferences.weights, normalized_metrics(result, scenario)
        )))
        for result in evaluations
        if result.scenarios and result.capex <= budget and result.scenarios[scenario].covered
    ]
    return tuple(sorted(assessments, key=lambda item: (
        -round(item.score, 12), -item.evaluation.scenarios[scenario].coverage,
        item.evaluation.total_cost, item.evaluation.plan.name,
    )))


def scenario_scores(evaluations: tuple[PlanEvaluation, ...], budget: int, optimism: float):
    rows = []
    for result in evaluations:
        if not result.scenarios or result.capex > budget:
            continue
        coverage = tuple(result.scenarios[scenario].coverage for scenario in Scenario)
        minimum, maximum = min(coverage), max(coverage)
        if maximum > 0:
            rows.append((result.plan.name, *coverage, minimum, (1 - optimism) * minimum + optimism * maximum))
    return tuple(sorted(rows, key=lambda row: (-row[-2], -row[-1], row[0])))
