import pandas as pd
import streamlit as st

from swd.charts import scenario_chart, variant_chart
from swd.data import DEFAULT_SPEED, DEFAULT_WALK_MINUTES, Scenario, Site, SiteType, load_district
from swd.map_view import district_map
from swd.model import generate_plans, rank_plans, scenario_scores
from swd.preferences import (
    CRITERIA,
    PAIRS,
    PROFILE_COMPARISONS,
    PROFILE_COST,
    PROFILE_COVERAGE,
    SAATY_SCALE,
    ahp_preferences,
)

DEFAULT_BUDGET = 150.0
CUSTOM_PREFERENCES = "Własne porównania (AHP)"
AUTOMATIC_PLAN = "Automatyczny wybór"
SCENARIO_LABELS = {
    Scenario.DAY: "Dzień",
    Scenario.NIGHT: "Noc",
    Scenario.DISRUPTION: "Dzień z utrudnieniem",
}
SCENARIO_CONTEXT = {
    Scenario.DAY: "Rozmieszczenie ludzi w dzień jest symulowane.",
    Scenario.NIGHT: "Rozmieszczenie ludzi w nocy przybliżamy danymi ze spisu.",
    Scenario.DISRUPTION: "Symulujemy dzień z wyłączonym jednym przejściem pieszym.",
}
COMPARISON_STRENGTH = {
    2: "niewielka przewaga",
    3: "umiarkowana przewaga",
    4: "między umiarkowaną a silną",
    5: "silna przewaga",
    6: "między silną a bardzo silną",
    7: "bardzo silna przewaga",
    8: "między bardzo silną a skrajną",
    9: "skrajna przewaga",
}
PLAN_STATUS = {
    "Optimum CBC": "Wyznaczono optimum",
    "Rozwiązanie dopuszczalne CBC": "Wykonalny · w limicie czasu",
    "Najtańszy wykonalny zestaw · CBC bez rozwiązania": "Najtańszy wykonalny zestaw",
}
def coverage_help(minutes):
    return f"Odsetek osób, którym plan zapewnia miejsce w zasięgu {minutes} minut pieszo."


@st.cache_resource(max_entries=1)
def cached_district(module_version):
    return load_district()


def district_data():
    # Po zmianie kodu Streamlit przeładowuje moduły swd. Obiekty starych klas
    # nie dają się wtedy zapisać do cache, więc dane wczytujemy ponownie.
    return cached_district(id(Site))


@st.cache_data(show_spinner="Dobieranie obiektów i przydzielanie miejsc…", max_entries=16)
def computed_plans(budget, design, speed, custom_ids, minutes):
    return generate_plans(district_data(), budget, design, speed, custom_ids, minutes)


def percent(value):
    return f"{100 * value:.1f}".replace(".", ",") + "%"


def money(value):
    return f"{value / 1000:.2f}".replace(".", ",") + " mln zł"


def people_count(value):
    return f"{value:,}".replace(",", " ")


def scenario_inputs(district):
    st.sidebar.header("Ustaw plan")
    sites = {site.id: site for site in district.sites}
    with st.sidebar.form("scenario"):
        budget = st.number_input(
            "Budżet inwestycyjny [mln zł]", min_value=0.0, max_value=None, value=DEFAULT_BUDGET, step=1.0, format="%.2f",
            help="Limit wydatków na adaptację i budowę.",
        )
        minutes = st.slider(
            "Limit dojścia pieszo [min]", 5, 60, DEFAULT_WALK_MINUTES, 1, key="walk-minutes",
            help="Maksymalny czas dojścia do miejsca ochrony. Dłuższy limit udostępnia dalsze obiekty "
                 "z wolnymi miejscami i podnosi możliwe pokrycie.",
        )
        with st.expander("Zaawansowane ustawienia planu"):
            design = st.selectbox(
                "Dla jakich warunków dobrać lokalizacje?", list(Scenario), index=1,
                format_func=SCENARIO_LABELS.__getitem__,
                help="Po przeliczeniu system może wybrać inne obiekty. Przełącznik nad mapą ocenia już wybrany zestaw.",
            )
            speed = st.slider(
                "Prędkość marszu [km/h]", 2.5, 6.0, DEFAULT_SPEED, 0.25,
                help="Służy do przeliczenia tras na minuty. Niższa wartość skraca obszar dostępny w limicie dojścia.",
            )
            custom_ids = st.multiselect(
                "Obiekty własnego planu",
                tuple(sites), format_func=lambda key: f"{key} · {sites[key].kind} · {sites[key].capacity} miejsc",
                help="Dodaj opcje do porównania z planami systemu. Wybierz najwyżej jedną opcję na lokalizację.",
            )
        st.form_submit_button(
            "Przelicz plany", type="primary", width="stretch",
            help="System dobierze miejsca ochrony według zatwierdzonego limitu i ustawień.",
        )

    if len({sites[key].slot for key in custom_ids}) != len(custom_ids):
        st.sidebar.error("Wybierz po jednej opcji na lokalizację i przelicz. Wyniki pokazują teraz plany systemu.")
        custom_ids = []
    return round(budget * 1000), design, speed, tuple(custom_ids), minutes


def comparison_label(value, first, second):
    if value == 1:
        return "Oba kryteria równie ważne"
    priority = first if value > 0 else second
    return f"{priority} · {COMPARISON_STRENGTH[abs(value)]} ({abs(value)})"


def preferences_input():
    profile = st.sidebar.selectbox(
        "Priorytet rankingu", (PROFILE_COVERAGE, PROFILE_COST, CUSTOM_PREFERENCES),
        key="ranking-priority",
        help="Pokrycie to odsetek osób z miejscem w zasięgu limitu dojścia pieszo. Zmiana priorytetu zmienia ocenę tych samych planów.",
    )
    if profile in PROFILE_COMPARISONS:
        return ahp_preferences(PROFILE_COMPARISONS[profile])

    with st.expander("Ustaw własne preferencje", expanded=True):
        st.write("W każdej parze wskaż ważniejsze kryterium oraz siłę przewagi. "
                 "System wyliczy z tych odpowiedzi wagi do rankingu.")
        st.caption("Początkowe odpowiedzi pochodzą z profilu „Pokrycie przede wszystkim”. "
                   "Liczby przy opisach oznaczają siłę przewagi w skali AHP.")
        defaults = PROFILE_COMPARISONS[PROFILE_COVERAGE]
        with st.form("custom-preferences"):
            columns = st.columns(2)
            values = tuple(
                columns[index % 2].selectbox(
                    f"{CRITERIA[first]} i {CRITERIA[second]}",
                    SAATY_SCALE, index=SAATY_SCALE.index(default),
                    key=f"comparison-{first}-{second}",
                    format_func=lambda value, a=first, b=second: comparison_label(value, CRITERIA[a], CRITERIA[b]),
                    help=f"Porównaj znaczenie kryteriów „{CRITERIA[first]}” i „{CRITERIA[second]}” "
                         "przy wyborze planu.",
                )
                for index, ((first, second), default) in enumerate(zip(PAIRS, defaults))
            )
            st.form_submit_button(
                "Zastosuj preferencje", type="primary",
                help="Zaktualizuje wagi i kolejność planów w rankingu.",
            )
    return ahp_preferences(values)


def show_recommendation(ranked, budget, scenario, preferences, minutes):
    if not ranked:
        st.warning(f"W tym scenariuszu żaden plan w budżecie nie zapewnia miejsca w {minutes} minut pieszo. "
                   "Minimalne nakłady dla każdej strategii znajdziesz w zakładce „Porównanie”.")
        return
    if not preferences.consistent:
        st.warning("Porównania kryteriów są niespójne. Sprawdź, czy podobnie oceniasz zależności między nimi. "
                   "Po korekcie i ponownym zastosowaniu preferencji pojawi się rekomendacja.")
        return

    best = ranked[0]
    result = best.evaluation
    metrics = result.scenarios[scenario]
    highest_coverage = max(ranked, key=lambda item: item.evaluation.scenarios[scenario].covered).evaluation
    with st.container(border=True):
        st.subheader(f"Rekomendacja AHP · {result.plan.name}")
        st.write(f"**{people_count(metrics.covered)} z {people_count(metrics.population)} osób** otrzymuje miejsce "
                 f"w zasięgu {minutes} minut pieszo ({percent(metrics.coverage)}). "
                 f"Inwestycja kosztuje **{money(result.capex)}** z **{money(budget)}** dostępnych.")
        if len(ranked) > 1:
            second = ranked[1]
            differences = (left - right for left, right in zip(best.contributions, second.contributions))
            difference, criterion = max(zip(differences, CRITERIA))
            if difference > 0:
                st.caption(f"Największą przewagę nad planem „{second.evaluation.plan.name}” daje kryterium „{criterion}”.")
        if highest_coverage != result:
            coverage = highest_coverage.scenarios[scenario].coverage
            st.caption(f"Najwięcej osób z miejscem zapewnia plan „{highest_coverage.plan.name}” ({percent(coverage)}). "
                       "Ranking uwzględnia też czas dojścia, koszt, pojemność i ochronę.")


def choose_plan(evaluations, ranked, scenario, budget, preferences):
    options = {item.plan.name: item for item in evaluations if item.scenarios}
    if not options:
        return None

    if ranked and preferences.consistent:
        default = ranked[0].evaluation
    else:
        affordable = (item for item in options.values() if item.capex <= budget)
        default = max(affordable, key=lambda item: item.scenarios[scenario].covered, default=None)

    # Streamlit pamięta wybór po etykiecie. Etykiety muszą być stałe, a plan,
    # który zniknął z listy, wraca do wyboru automatycznego.
    if st.session_state.get("selected-plan") not in (AUTOMATIC_PLAN, *options):
        st.session_state["selected-plan"] = AUTOMATIC_PLAN
    selection = st.selectbox(
        "Plan na mapie i wykresie", (AUTOMATIC_PLAN, *options), key="selected-plan",
        help="Wybierz nazwę, żeby oglądać ten sam plan przy zmianie warunków. Wybór automatyczny śledzi ranking.",
    )
    if selection != AUTOMATIC_PLAN:
        return options[selection]
    st.caption(f"Wybrano automatycznie: **{default.plan.name}**" if default else "Brak planu w budżecie.")
    return default


def show_map(district, result, scenario, speed, budget, minutes):
    if result and result.capex > budget:
        st.warning(f"Wybrany plan przekracza budżet o {money(result.capex - budget)}.")

    if result:
        metrics = result.scenarios[scenario]
        without_place = sum(zone.without_place for zone in metrics.zones)
        without_route = sum(zone.without_route for zone in metrics.zones)
        covered, capacity, distance = st.columns(3)
        covered.metric("Osoby z miejscem", people_count(metrics.covered), border=True, help=coverage_help(minutes))
        capacity.metric(
            "Dojdą, lecz zabrakło miejsc", people_count(without_place), border=True,
            help=f"Osoby mogą dojść w {minutes} minut, ale wszystkie miejsca w zasięgu przydzielono już innym.",
        )
        distance.metric(
            "Obiekty za daleko", people_count(without_route), border=True,
            help=f"Osoby bez dojścia w {minutes} minut do któregokolwiek obiektu w tym planie.",
        )
    else:
        st.info("Mapa pokazuje rozmieszczenie ludności. Po wybraniu planu pokaże też zasięg i przydziały.")

    st.plotly_chart(
        district_map(district, result, scenario, speed),
        config={"scrollZoom": True, "displaylogo": False,
                "modeBarButtonsToRemove": ["select2d", "lasso2d", "autoScale2d", "toImage"]},
    )
    map_help = f"Zielone odcinki pokazują zasięg dojścia w {minutes} minut. " if result else ""
    st.caption(f"Najedź na znacznik, aby zobaczyć szczegóły. {map_help}Podkład © OpenStreetMap contributors (ODbL).")
    if result:
        occupied = dict.fromkeys((site.id for site in result.plan.sites), 0)
        for assignment in metrics.assignments:
            occupied[assignment.site.id] += assignment.people
        with st.expander("Obiekty wybranego planu"):
            st.dataframe([{
                "Obiekt": site.id, "Typ": str(site.kind), "Miejsca": site.capacity,
                "Przydzielone": occupied[site.id], "Kategoria ochrony": site.protection,
                "Nakłady [mln zł]": site.capex / 1000,
            } for site in result.plan.sites], hide_index=True, column_config={
                "Kategoria ochrony": st.column_config.NumberColumn(help="Im wyższa kategoria w skali 1–4, tym wyższa zakładana ochrona."),
                "Nakłady [mln zł]": st.column_config.NumberColumn(format="%.2f"),
            })


def show_comparison(evaluations, ranked, scenario, preferences, budget, minutes):
    scores = {item.evaluation.plan.name: item for item in ranked}
    order = [item.evaluation for item in ranked] + [item for item in evaluations if item.plan.name not in scores]
    rows = []
    criteria = []
    for result in order:
        plan = result.plan
        metrics = result.scenarios.get(scenario)
        status = PLAN_STATUS.get(plan.status, plan.status)
        if not metrics:
            status = f"Potrzeba min. {money(plan.minimum_budget)}"
        rows.append({
            "Wariant": plan.name,
            "Z miejscem": metrics.coverage if metrics else None,
            "Nakłady [mln zł]": result.capex / 1000 if metrics else None,
            "Miejsca": result.capacity if metrics else None,
            "Status": status,
        })
        if metrics:
            criteria.append({
                "Wariant": plan.name,
                "Punkty AHP": scores[plan.name].score if plan.name in scores else None,
                "Dojście [min]": metrics.average_minutes,
                "Koszt 10-letni [mln zł]": result.total_cost / 1000,
                "Miejsca / ludność": result.capacity / metrics.population,
                "Ochrona": metrics.average_protection,
            })

    st.dataframe(rows, hide_index=True, column_config={
        "Wariant": st.column_config.TextColumn(help="Strategia rozmieszczenia lub plan dodany ręcznie."),
        "Z miejscem": st.column_config.NumberColumn(format="percent", help=coverage_help(minutes)),
        "Nakłady [mln zł]": st.column_config.NumberColumn(format="%.2f", help="Wydatki objęte limitem budżetu inwestycyjnego."),
        "Miejsca": st.column_config.NumberColumn(help="Pojemność wszystkich obiektów w planie."),
        "Status": st.column_config.TextColumn(help="Czy solver znalazł optimum, rozwiązanie wykonalne lub czy limit jest zbyt niski."),
    })
    if any(item.scenarios for item in evaluations):
        st.plotly_chart(variant_chart(evaluations, scenario, budget), config={"displaylogo": False})
        st.caption("Linia przerywana oznacza limit nakładów. Najedź na punkt, aby odczytać wynik planu.")

    with st.expander("Jak działa ranking AHP?"):
        if preferences.consistent:
            st.caption("AHP wyznacza wagi z porównań kryteriów. Każdy plan dostaje punkty za pięć kryteriów. "
                       "Wyższa suma oznacza wyższą pozycję.")
        st.write(f"**Spójność porównań (CR)** · {preferences.consistency_ratio:.3f}. "
                 "Rekomendacja wymaga wartości do 0,10.")
        st.dataframe(pd.DataFrame({"Waga": preferences.weights}, index=CRITERIA), column_config={
            "Waga": st.column_config.NumberColumn(format="percent", help="Znaczenie kryterium w końcowej punktacji."),
        })
        if criteria:
            st.dataframe(criteria, hide_index=True, column_config={
                "Punkty AHP": st.column_config.NumberColumn(format="%.3f"),
                "Dojście [min]": st.column_config.NumberColumn(format="%.1f", help="Średnia dla osób z przydzielonym miejscem."),
                "Koszt 10-letni [mln zł]": st.column_config.NumberColumn(
                    format="%.2f", help="Nakłady inwestycyjne i dziesięć lat utrzymania.",
                ),
                "Miejsca / ludność": st.column_config.NumberColumn(
                    format="percent", help="Stosunek pojemności do liczby mieszkańców, przed uwzględnieniem dojścia.",
                ),
                "Ochrona": st.column_config.NumberColumn(format="%.2f", help="Średnia kategoria ochrony osób z przydziałem."),
            })
        st.dataframe(pd.DataFrame(preferences.matrix, index=CRITERIA, columns=CRITERIA).round(3))
        st.caption("Macierz porównań. Wartość powyżej 1 oznacza przewagę kryterium z wiersza nad kryterium z kolumny.")
        if ranked:
            st.dataframe(pd.DataFrame(
                [item.contributions for item in ranked],
                index=[item.evaluation.plan.name for item in ranked], columns=CRITERIA,
            ).round(3))
            st.caption("Wkłady poszczególnych kryteriów do punktacji planu.")


def show_scenarios(evaluations, result, budget):
    if result:
        st.caption(f"Porównujemy ten sam zestaw obiektów z planu „{result.plan.name}” w trzech warunkach.")
        st.plotly_chart(scenario_chart(result, SCENARIO_LABELS), config={"displaylogo": False})
    else:
        st.info("Wybierz plan, aby zobaczyć, jak jego pokrycie zmienia się w dzień i w nocy.")

    if not any(item.scenarios and item.capex <= budget for item in evaluations):
        return
    with st.expander("Odporność planów na zmiany warunków"):
        st.caption("Porównujemy pokrycie planów mieszczących się w budżecie. Każdy plan zachowuje te same lokalizacje "
                   "w dzień, w nocy i po zamknięciu przejścia.")
        optimism = st.slider(
            "Znaczenie najlepszego wyniku w metodzie Hurwicza", 0, 100, 50, 5, format="%d%%",
            help="Przy 0% liczy się najgorszy wynik planu. Przy 100% najlepszy. "
                 "Przy 50% oba mają ten sam wpływ.",
        )
        scores = scenario_scores(evaluations, budget, optimism / 100)
        if not scores:
            st.info("Żaden z planów w budżecie nie przydziela miejsc w analizowanych warunkach.")
            return
        maximin = max(row[-2] for row in scores)
        hurwicz = max(row[-1] for row in scores)
        left, right = st.columns(2)
        left.metric("Najlepszy wynik w najgorszych warunkach", percent(maximin), help="Maximin porównuje najgorsze wyniki wszystkich planów.")
        left.caption(", ".join(row[0] for row in scores if abs(row[-2] - maximin) < 1e-10))
        right.metric("Najlepszy kompromis według Hurwicza", percent(hurwicz), help="Łączy najgorsze i najlepsze pokrycie z wybraną wagą.")
        right.caption(", ".join(row[0] for row in scores if abs(row[-1] - hurwicz) < 1e-10))
        st.dataframe([{
            "Wariant": name, "Dzień": percent(day), "Noc": percent(night),
            "Dzień z utrudnieniem": percent(disruption),
            "Maximin": percent(worst), "Hurwicz": percent(compromise),
        } for name, day, night, disruption, worst, compromise in scores], hide_index=True)


def show_data(district):
    candidates = len({site.slot for site in district.sites})
    larger_sites = len({site.slot for site in district.sites if site.kind != SiteType.DISTRIBUTED})
    st.markdown(
        f"**Mapa i ludność.** Analiza obejmuje Pragę-Północ. Korzysta z {len(district.zones)} zamieszkanych pól GUS "
        f"o boku 125 m oraz z sieci pieszej OpenStreetMap z {district.metadata['osm_snapshot'][:10]}.\n\n"
        "**Dzień i noc.** Dla nocy używamy rozmieszczenia ze spisu NSP 2021. W przykładzie dziennym "
        "20% osób zmienia położenie, a łączna liczba ludności pozostaje taka sama.\n\n"
        f"**Przykładowe inwestycje.** Katalog obejmuje {len(district.sites)} opcji w {candidates} lokalizacjach. "
        f"W {larger_sites} punktach model rozważa adaptację i nową budowę w dwóch rozmiarach. "
        "Pozostałe punkty służą do rozważenia małych ukryć. Punkty wyznaczono z siatki ludności, "
        "a koszty, pojemności i kategorie ochrony przyjęto do ćwiczenia. Wybór rzeczywistych obiektów "
        "wymagałby inwentaryzacji budynków, terenów i ograniczeń technicznych.\n\n"
        "[GUS · metadane ludności](https://portal.geo.stat.gov.pl/aktualnosci/dane-tabelaryczne-o-ludnosci-krajowej-z-nsp-2021-w-siatce-kwadratow-125m-x-125m-udostepnione-do-pobrania/) · "
        "[OpenStreetMap · licencja](https://www.openstreetmap.org/copyright)"
    )


def main():
    st.set_page_config(page_title="SafeCity 15 · Praga-Północ", page_icon="📍", layout="wide")
    st.title("SafeCity 15")
    st.write("**Warszawa · Praga-Północ** · Gdzie zaadaptować lub zbudować miejsca ochrony?")
    st.caption("Przelicz plany dla wybranego budżetu. Zmień priorytet rankingu lub porę i zobacz, "
               "kto otrzyma miejsce w zasięgu pieszym.")
    st.caption("Sieć piesza i ludność pochodzą z OSM i GUS. Obiekty, koszty i scenariusz dzienny są przykładowe.")

    district = district_data()
    budget, design, speed, custom_ids, minutes = scenario_inputs(district)
    preferences = preferences_input()
    evaluations = computed_plans(budget, design, speed, custom_ids, minutes)

    conditions, plan_picker = st.columns([1.2, 1])
    with conditions:
        scenario = st.segmented_control(
            "Warunki do porównania", list(Scenario), default=Scenario.NIGHT, required=True,
            key="scenario-view", format_func=SCENARIO_LABELS.__getitem__,
            help="Porównaj dzień, noc albo symulowane zamknięcie przejścia. Każdy plan zachowuje swój zestaw obiektów.",
        )
    ranked = rank_plans(evaluations, budget, scenario, preferences)
    with plan_picker:
        selected = choose_plan(evaluations, ranked, scenario, budget, preferences)
    st.caption(f"Obiekty dobrano dla scenariusza „{SCENARIO_LABELS[design]}”. {SCENARIO_CONTEXT[scenario]}")
    show_recommendation(ranked, budget, scenario, preferences, minutes)

    map_tab, variants_tab, scenarios_tab, data_tab = st.tabs(
        ("Mapa", "Porównanie", "Dzień i noc", "Założenia i dane")
    )
    with map_tab:
        show_map(district, selected, scenario, speed, budget, minutes)
    with variants_tab:
        show_comparison(evaluations, ranked, scenario, preferences, budget, minutes)
    with scenarios_tab:
        show_scenarios(evaluations, selected, budget)
    with data_tab:
        show_data(district)


if __name__ == "__main__":
    main()
