from collections import defaultdict
from dataclasses import dataclass
from itertools import combinations, product

from pulp import (
    LpMaximize,
    LpProblem,
    LpSolutionIntegerFeasible,
    LpSolutionOptimal,
    LpVariable,
    PULP_CBC_CMD,
    lpSum,
)

from swd.data import District, Scenario, Site, SiteType

STRATEGIES = {
    "Adaptacja": (SiteType.ADAPTATION,),
    "Budowa dedykowana": (SiteType.DEDICATED,),
    "Sieć rozproszona": (SiteType.DISTRIBUTED,),
    "Hybryda": (SiteType.ADAPTATION, SiteType.DEDICATED),
}
SOLVER_TIMEOUT_SECONDS = 2


@dataclass(frozen=True)
class Plan:
    name: str
    sites: tuple[Site, ...]
    status: str
    minimum_budget: int


def cheapest_combination(sites: tuple[Site, ...], kinds: tuple[SiteType, ...]) -> tuple[Site, ...]:
    groups = tuple(tuple(site for site in sites if site.kind == kind) for kind in kinds)
    choices = combinations(groups[0], 2) if kinds == (SiteType.DISTRIBUTED,) else product(*groups)
    return min(
        (choice for choice in choices if len({site.slot for site in choice}) == len(choice)),
        key=lambda choice: sum(site.capex for site in choice),
    )


def optimize_plan(
    name: str,
    district: District,
    scenario: Scenario,
    budget: int,
    times: dict[str, dict[str, int]],
) -> Plan:
    kinds = STRATEGIES[name]
    sites = tuple(site for site in district.sites if site.kind in kinds)
    cheapest = cheapest_combination(sites, kinds)
    minimum_budget = sum(site.capex for site in cheapest)
    if budget < minimum_budget:
        return Plan(name, (), "Poniżej minimum budżetowego", minimum_budget)

    problem = LpProblem("lokalizacja_alokacja", LpMaximize)
    selected = {site.id: LpVariable(f"y_{index}", cat="Binary") for index, site in enumerate(sites)}
    demand_flows = defaultdict(list)
    site_flows = defaultdict(list)
    site_ids = selected.keys()
    for zone_index, zone in enumerate(district.zones):
        residents = zone.population(scenario)
        if residents == 0:
            continue
        for site_index, site_id in enumerate(sorted(site_ids & times[zone.id].keys())):
            flow = LpVariable(f"x_{zone_index}_{site_index}", lowBound=0, upBound=residents)
            demand_flows[zone].append(flow)
            site_flows[site_id].append(flow)

    for zone, flows in demand_flows.items():
        problem += lpSum(flows) <= zone.population(scenario)

    by_slot = defaultdict(list)
    for site in sites:
        chosen = selected[site.id]
        problem += lpSum(site_flows[site.id]) <= site.capacity * chosen
        by_slot[site.slot].append(chosen)

    for choices in by_slot.values():
        if len(choices) > 1:
            problem += lpSum(choices) <= 1

    for kind in kinds:
        count = lpSum(selected[site.id] for site in sites if site.kind == kind)
        problem += count >= (2 if kind == SiteType.DISTRIBUTED else 1)

    capex = lpSum(site.capex * selected[site.id] for site in sites)
    covered = lpSum(flow for flows in demand_flows.values() for flow in flows)
    problem += capex <= budget
    # Pokrycie ma pierwszeństwo przed kosztem. Waga nie musi przekraczać łącznych nakładów,
    # co utrzymuje współczynniki w zakresie dokładności solvera przy bardzo dużych limitach.
    spend_cap = min(budget, sum(site.capex for site in sites))
    problem += covered * (spend_cap + 1) - capex

    solver = PULP_CBC_CMD(msg=False, timeLimit=SOLVER_TIMEOUT_SECONDS, threads=1)
    problem.solve(solver)
    if problem.sol_status in (LpSolutionOptimal, LpSolutionIntegerFeasible):
        chosen = tuple(site for site in sites if selected[site.id].varValue > 0.5)
        status = "Optimum CBC" if problem.sol_status == LpSolutionOptimal else "Rozwiązanie dopuszczalne CBC"
        return Plan(name, chosen, status, minimum_budget)
    return Plan(name, cheapest, "Najtańszy wykonalny zestaw · CBC bez rozwiązania", minimum_budget)
