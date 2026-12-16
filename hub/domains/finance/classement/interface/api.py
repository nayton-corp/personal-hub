"""Routes du classement et du budget : résumé et tendance par catégorie, budget du mois, flux,
écritures à revoir, alertes, packs de règles, abonnements."""

from __future__ import annotations

from typing import Annotated, Any, Protocol

from fastapi import APIRouter, BackgroundTasks, Query

from hub.core import profile
from hub.core.auth import AppSession
from hub.domains.finance.classement.app import budget as budget_app
from hub.domains.finance.classement.app import (
    insights,
    packs,
    recurring,
    rules,
    totals,
    upcoming,
)
from hub.domains.finance.classement.app import review as reviewing
from hub.domains.finance.classement.interface.schemas import (
    BudgetMonthsOut,
    BudgetOut,
    BudgetTotalsOut,
    FlowsOut,
    RecurringOut,
    ReviewOut,
    RulePacksOut,
    SummaryOut,
    TodoOut,
    TrendOut,
    UpcomingOut,
    WidgetBudgetOut,
)
from hub.domains.finance.registre.interface import http
from hub.domains.finance.registre.interface.http import (
    MONTH,
    PERIOD,
    AnyReader,
    Reader,
    WidgetReader,
    aggregates_only,
    checked_month,
    this_month,
)


class Host(http.Host, Protocol):
    def refresh_snapshots(self) -> object: ...

    def refresh_derived(self) -> dict[str, int]: ...


def build_router(host: Host) -> APIRouter:
    r = APIRouter()
    engine = host.engine()

    @r.get("/summary", response_model=SummaryOut)
    def summary(
        p: AnyReader, month: Annotated[str | None, Query(pattern=MONTH)] = None
    ) -> dict[str, Any]:
        with engine.connect() as conn:
            return totals.summary(
                conn, checked_month(host, month), aggregates_only=aggregates_only(p)
            )

    @r.get("/budget", response_model=BudgetOut)
    def budget(
        p: AnyReader,
        month: Annotated[str | None, Query(pattern=MONTH)] = None,
        period: Annotated[str, Query(pattern=PERIOD)] = "m",
    ) -> dict[str, Any]:
        """Réel et cible par catégorie de dépense, dépassements, écart au budget, reste à
        dépenser réel du mois en cours, jours restants. `period=q` : les trois mois complets
        avant `month`."""
        m = checked_month(host, month)
        with engine.connect() as conn:
            return budget_app.budget(
                conn, m, period, host.today(), aggregates_only=aggregates_only(p)
            )

    @r.get("/widget/budget", response_model=WidgetBudgetOut)
    def widget_budget(p: WidgetReader) -> dict[str, object]:
        """Le budget du mois en cours pour un widget d'écran d'accueil, tel que l'écran Budget
        le montre : les catégories une à une, les charges fixes (payée ou pas, et quand), leurs
        icônes et le flux du mois. Jamais une écriture. Sans jeton pour un appareil du tailnet
        dont le login est dans `auth.widget_logins` ; un jeton d'agrégats n'a que les totaux."""
        m, today = this_month(host), host.today()
        whole = p.is_app or p.allows("finance:widget")
        with engine.connect() as conn:
            out: dict[str, object] = budget_app.budget(
                conn, m, "m", today, aggregates_only=not whole
            )
            out["flows"] = budget_app.flows(conn, m, aggregates_only=not whole)
            out["fixed"] = upcoming.widget_dues(conn, m, today) if whole else []
            out["icons"] = insights.category_icons(conn) if whole else {}
        return out

    @r.get("/budget/totals", response_model=BudgetTotalsOut)
    def budget_totals(
        _p: AnyReader,
        month: Annotated[str | None, Query(pattern=MONTH)] = None,
        period: Annotated[str, Query(pattern=PERIOD)] = "m",
    ) -> dict[str, Any]:
        """Revenus, dépenses (fixes, variables), épargne, placements et taux d'épargne."""
        m = checked_month(host, month)
        with engine.connect() as conn:
            return budget_app.budget_totals(conn, m, period)

    @r.get("/budget/months", response_model=BudgetMonthsOut)
    def budget_months(
        _p: AnyReader,
        month: Annotated[str | None, Query(pattern=MONTH)] = None,
        months: Annotated[int, Query(ge=1, le=36)] = 6,
    ) -> dict[str, Any]:
        """Les totaux du budget mois par mois, jusqu'à `month` compris."""
        m = checked_month(host, month)
        with engine.connect() as conn:
            return budget_app.budget_months(conn, m, months)

    @r.get("/budget/upcoming", response_model=UpcomingOut)
    def budget_upcoming(
        p: AnyReader, month: Annotated[str | None, Query(pattern=MONTH)] = None
    ) -> dict[str, object]:
        """« À venir » du mois : charges fixes (une par catégorie), payées ou attendues (lot C)."""
        m = checked_month(host, month)
        with engine.connect() as conn:
            return upcoming.upcoming(conn, m, host.today(), aggregates_only=aggregates_only(p))

    @r.get("/flows", response_model=FlowsOut)
    def flows(
        p: AnyReader,
        month: Annotated[str | None, Query(pattern=MONTH)] = None,
        period: Annotated[str, Query(pattern=PERIOD)] = "m",
    ) -> dict[str, Any]:
        """Revenus → groupes (fixe, variable, épargne) → catégories, et le reste sur compte.
        `period=q` : les trois mois complets avant `month`, comme le budget."""
        m = checked_month(host, month)
        with engine.connect() as conn:
            return budget_app.flows(conn, m, aggregates_only=aggregates_only(p), period=period)

    @r.get("/trend", response_model=TrendOut)
    def trend(
        _p: AnyReader,
        category: str | None = None,
        months: Annotated[int, Query(ge=1, le=36)] = 12,
        month: Annotated[str | None, Query(pattern=MONTH)] = None,
    ) -> dict[str, Any]:
        with engine.connect() as conn:
            series = totals.trend(conn, category, months, month or this_month(host))
        return {"category": category, "series": series}

    @r.get("/todo", response_model=TodoOut)
    def todo(_p: AnyReader) -> dict[str, Any]:
        """Le nombre d'écritures à classer, seul : la pastille du Journal ne recalcule pas les
        chiffres clés (audit du 10/11, P1)."""
        with engine.connect() as conn:
            return {
                "to_categorize": insights.to_categorize(conn),
                "today": host.today().isoformat(),
            }

    @r.get("/review", response_model=ReviewOut)
    def review(_p: Reader) -> dict[str, Any]:
        """Écritures sans catégorie, groupées par contrepartie normalisée."""
        with engine.connect() as conn:
            return {"groups": reviewing.review(conn)}

    @r.get("/rules/packs", response_model=RulePacksOut)
    def rule_packs(_p: Reader) -> dict[str, Any]:
        """Packs de règles livrés, version installée, ceux du pays de l'instance, et le nombre
        de règles actives hors système (parcours d'accueil)."""
        country = profile.load(host.settings).country
        with engine.connect() as conn:
            done = packs.installed(conn)
            active = sum(
                1
                for x in rules.list_rules(conn)
                if x.active and not x.id.startswith(rules.SYSTEM_PREFIX)
            )
        return {
            "items": [
                {
                    "name": p.name,
                    "label": p.label,
                    "description": p.description,
                    "country": p.country,
                    "version": p.version,
                    "installed": done.get(p.name),
                    "rules": len(p.specs()),
                }
                for p in packs.available().values()
            ],
            "suggested": [p.name for p in packs.defaults_for(country)],
            "active_rules": active,
        }

    @r.get("/recurring", response_model=RecurringOut, response_model_exclude_unset=True)
    def recurring_route(p: AnyReader, background: BackgroundTasks) -> dict[str, Any]:
        """Abonnements et paiements réguliers, prochaines échéances, total mensuel ; pour la
        portée `aggregates`, les totaux seulement."""
        background.add_task(host.refresh_snapshots)  # après la réponse, jamais dans la lecture
        with engine.connect() as conn:
            return recurring.listing(conn, host.today(), aggregates_only=aggregates_only(p))

    @r.post("/recurring/refresh", response_model=RecurringOut, response_model_exclude_unset=True)
    def recurring_refresh(_session: AppSession) -> object:
        """« Rechercher à nouveau » : recalcule tout de suite les abonnements (et les autres
        données dérivées) ; les corrections faites à la main restent."""
        host.refresh_derived()
        with engine.connect() as conn:
            return recurring.listing(conn, host.today(), aggregates_only=False)

    return r
