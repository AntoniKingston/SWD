import plotly.graph_objects as go

from swd.data import Scenario
from swd.model import PlanEvaluation

PLAN_COLORS = ("#0f766e", "#244a9b", "#a65b05", "#6a4795", "#0f6284")


def variant_chart(results: tuple[PlanEvaluation, ...], scenario: Scenario, budget: int) -> go.Figure:
    figure = go.Figure()
    for result, color in zip(results, PLAN_COLORS):
        if not result.scenarios:
            continue
        coverage = result.scenarios[scenario].coverage
        figure.add_trace(go.Scatter(
            x=[result.capex / 1000], y=[coverage], mode="markers",
            name=result.plan.name, marker=dict(size=12, color=color),
            hovertemplate="Nakłady %{x:.2f} mln zł<br>Osoby z miejscem %{y:.1%}",
        ))
    figure.add_vline(x=budget / 1000, line_dash="dash", line_color="#64748b")
    figure.update_layout(
        xaxis_title="Nakłady inwestycyjne [mln zł]", yaxis_title="Odsetek osób z miejscem",
        yaxis=dict(tickformat=".0%", rangemode="tozero"), height=350,
        margin=dict(l=12, r=12, t=14, b=12), legend=dict(orientation="h", y=-0.24),
    )
    return figure


def scenario_chart(result: PlanEvaluation, labels: dict[Scenario, str]) -> go.Figure:
    figure = go.Figure()
    metrics_by_scenario = tuple(result.scenarios[scenario] for scenario in labels)
    breakdown = tuple(
        (metrics.covered, sum(zone.without_place for zone in metrics.zones),
         sum(zone.without_route for zone in metrics.zones))
        for metrics in metrics_by_scenario
    )
    for values, label, color in zip(zip(*breakdown), ("Z miejscem", "Dojdą, lecz zabrakło miejsc", f"Bez dojścia w {result.walk_minutes} min"),
                                    ("#0f766e", "#e1a541", "#c75e54")):
        figure.add_trace(go.Bar(x=list(labels.values()), y=values, name=label, marker_color=color,
                                hovertemplate="%{x}<br>%{y:,} osób"))
    figure.update_layout(
        barmode="stack", yaxis_title="Liczba osób", height=330,
        margin=dict(l=12, r=12, t=14, b=12), legend=dict(orientation="h", y=-0.20),
    )
    return figure
