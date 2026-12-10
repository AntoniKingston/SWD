from collections import Counter
from pathlib import Path
import unittest

from streamlit.testing.v1 import AppTest

from swd.data import District, Edge, Scenario, Site, SiteType, Zone, load_district
from swd.map_view import isochrone_segments
from swd.model import assign_people, generate_plans, rank_plans, scenario_scores, travel_times
from swd.optimization import optimize_plan
from swd.preferences import PAIRS, PROFILE_COMPARISONS, PROFILE_COST, PROFILE_COVERAGE, ahp_preferences


class SmallModelTests(unittest.TestCase):
    def setUp(self):
        self.zones = (
            Zone("Z1", 0, 0, 1, 0, 85, 85),
            Zone("Z2", 1125, 0, 2, 0, 30, 30),
            Zone("Z3", 1130, 0, 3, 0, 65, 65),
        )
        self.sites = (
            Site("A1", "L1", 1, SiteType.ADAPTATION, 100, 100, 5, 2),
            Site("A1-L", "L1", 1, SiteType.ADAPTATION, 120, 120, 6, 2),
            Site("A2", "L2", 3, SiteType.ADAPTATION, 50, 90, 4, 2),
        )
        self.district = District(
            nodes={1: (0, 0), 2: (1125, 0), 3: (1130, 0)},
            edges=(Edge(1, 2, 1125, True), Edge(2, 3, 5, False)),
            boundary=(), zones=self.zones, sites=self.sites, metadata={},
        )

    def test_limit_includes_exactly_fifteen_minutes_and_closure_removes_route(self):
        times = travel_times(self.district, Scenario.DAY, 4.5)
        stress = travel_times(self.district, Scenario.DISRUPTION, 4.5)
        self.assertEqual(times["Z2"]["A1"], 900)
        self.assertNotIn("A1", times["Z3"])
        self.assertNotIn("A1", stress["Z2"])
        self.assertEqual(stress["Z2"]["A2"], 4)

    def test_isochrone_contains_reachable_edge_part(self):
        segments = isochrone_segments(self.district, Scenario.DAY, (1,), 4.0)
        self.assertEqual(segments, (((0, 0), (1000.0, 0.0)),))
        self.assertEqual(isochrone_segments(self.district, Scenario.DISRUPTION, (1,), 4.5), ())

    def test_optimizer_picks_sites_and_sizes_with_budget(self):
        times = travel_times(self.district, Scenario.NIGHT, 4.5)
        expected = {89: (), 95: ("A2",), 120: ("A1-L",), 190: ("A1", "A2")}
        for budget, site_ids in expected.items():
            with self.subTest(budget=budget):
                plan = optimize_plan("Adaptacja", self.district, Scenario.NIGHT, budget, times)
                self.assertEqual(tuple(site.id for site in plan.sites), site_ids)
                self.assertLessEqual(sum(site.capex for site in plan.sites), budget)

    def test_assignment_maximizes_people_and_respects_both_limits(self):
        times = travel_times(self.district, Scenario.DAY, 4.5)
        assignments = assign_people(self.zones, (self.sites[0], self.sites[2]), Scenario.DAY, times)
        self.assertEqual(sum(a.people for a in assignments), 150)
        self.assertEqual({a.zone.id for a in assignments}, {"Z1", "Z2", "Z3"})
        self.assertTrue(all(a.seconds <= 900 for a in assignments))

    def test_ahp_reciprocity_and_inconsistent_input(self):
        balanced = ahp_preferences((1,) * len(PAIRS))
        for weight in balanced.weights:
            self.assertAlmostEqual(weight, 0.2)
        self.assertAlmostEqual(balanced.consistency_ratio, 0)
        comparisons = (9, -9, 1, 1, 9, 1, 1, 1, 1, 1)
        inconsistent = ahp_preferences(comparisons)
        self.assertAlmostEqual(inconsistent.matrix[0][1] * inconsistent.matrix[1][0], 1)
        self.assertFalse(inconsistent.consistent)


class PragaDemoTests(unittest.TestCase):
    budget = 150_000

    @classmethod
    def setUpClass(cls):
        cls.district = load_district()
        cls.results = generate_plans(cls.district, cls.budget, Scenario.NIGHT, 4.5)

    def test_local_sources_and_demand_balance(self):
        self.assertEqual(self.district.metadata["grid_m"], 125)
        self.assertEqual(len(self.district.zones), 228)
        self.assertEqual(sum(zone.night for zone in self.district.zones), 61418)
        self.assertEqual(sum(zone.day for zone in self.district.zones), 61418)
        self.assertTrue(any(zone.day != zone.night for zone in self.district.zones))
        self.assertTrue(any(edge.closed for edge in self.district.edges))

    def test_four_strategies_satisfy_hard_limits_and_keep_sites_across_scenarios(self):
        self.assertEqual(len(self.results), 4)
        for result in self.results:
            self.assertLessEqual(result.capex, self.budget)
            self.assertEqual(len({site.slot for site in result.plan.sites}), len(result.plan.sites))
            for scenario, metrics in result.scenarios.items():
                occupancy = Counter()
                for assignment in metrics.assignments:
                    self.assertLessEqual(assignment.seconds, 900)
                    occupancy[assignment.site.id] += assignment.people
                self.assertTrue(all(occupancy[site.id] <= site.capacity for site in result.plan.sites))
                self.assertTrue(all(zone.population == zone.zone.population(scenario) for zone in metrics.zones))
                self.assertEqual(sum(zone.assigned for zone in metrics.zones), metrics.covered)
                self.assertEqual(sum(zone.population for zone in metrics.zones), 61418)

    def test_preferences_and_maximin_hurwicz_change_interpretation(self):
        for profile, expected in ((PROFILE_COVERAGE, "Budowa dedykowana"), (PROFILE_COST, "Sieć rozproszona")):
            preferences = ahp_preferences(PROFILE_COMPARISONS[profile])
            self.assertTrue(preferences.consistent)
            ranked = rank_plans(self.results, self.budget, Scenario.NIGHT, preferences)
            self.assertEqual(ranked[0].evaluation.plan.name, expected)
            if profile == PROFILE_COVERAGE:
                self.assertGreaterEqual(ranked[0].evaluation.scenarios[Scenario.NIGHT].coverage, 0.30)
        scores = scenario_scores(self.results, self.budget, 0)
        self.assertEqual(scores[0][0], "Hybryda")
        self.assertGreaterEqual(scores[0][-2], 0.35)
        for _, day, night, disruption, worst, hurwicz in scores:
            self.assertEqual(worst, min(day, night, disruption))
            self.assertEqual(hurwicz, worst)


class InterfaceTests(unittest.TestCase):
    def test_demo_controls_custom_preferences_and_unavailable_budget(self):
        app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=40).run()
        self.assertFalse(app.exception)
        self.assertEqual(app.number_input[0].value, 150.0)
        self.assertEqual(app.number_input[0].proto.help, "Limit wydatków na adaptację i budowę.")
        self.assertIn("Budowa dedykowana", [header.value.rsplit(" · ", 1)[-1] for header in app.subheader])
        self.assertFalse(any(widget.key == "comparison-0-1" for widget in app.selectbox))

        app.selectbox(key="ranking-priority").select(PROFILE_COST).run()
        self.assertFalse(app.exception)
        self.assertIn("Sieć rozproszona", [header.value.rsplit(" · ", 1)[-1] for header in app.subheader])
        self.assertIn("Wybrano automatycznie: **Sieć rozproszona**", [caption.value for caption in app.caption])

        app.selectbox(key="selected-plan").select("Hybryda").run()
        conditions = next(widget for widget in app.get("button_group") if widget.key == "scenario-view")
        conditions.set_value(Scenario.DAY).run()
        self.assertFalse(app.exception)
        self.assertEqual(app.selectbox(key="selected-plan").value, "Hybryda")
        self.assertTrue(any('planu „Hybryda”' in item.value for item in app.caption))

        app.selectbox(key="ranking-priority").select("Własne porównania (AHP)").run()
        first_pair = app.selectbox(key="comparison-0-1")
        self.assertIn("Oba kryteria równie ważne", first_pair.options)
        self.assertIn("Pokrycie · silna przewaga (5)", first_pair.options)
        first_pair.set_value(-9)
        next(widget for widget in app.button if widget.label == "Zastosuj preferencje").click().run()
        self.assertFalse(app.exception)
        self.assertTrue(any("niespójne" in warning.value for warning in app.warning))

        app.selectbox(key="ranking-priority").select(PROFILE_COVERAGE).run()
        app.number_input[0].set_value(0)
        next(widget for widget in app.button if widget.label == "Przelicz plany").click().run()
        self.assertFalse(app.exception)
        self.assertTrue(any("żaden plan" in warning.value for warning in app.warning))
