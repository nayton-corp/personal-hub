"""Refonte du budget, lot A : plan du mois (revenus attendus, épargne visée, non attribué, reste
et par jour), remboursements nettés, provisions annuelles au rythme, courbe jour par jour."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient

from hub.core.context import HubContext
from hub.domains.finance.classement.app import plan
from hub.domains.finance.classement.app.totals import Line, Totals, netted
from hub.domains.finance.classement.model import pace
from hub.domains.finance.domain import FinanceDomain
from tests.finance.test_app_reads import (  # noqa: F401  (fixtures)
    client,
    ctx,
    fin,
    minor,
    set_budget,
    year,
)
from tests.finance.test_double_sas import accept, create
from tests.finance.test_finance_api import token

SALARY = 500_000
SPENT_OCT = 150_000 + 30_000 + 8_000 + 5_000  # loyer, épicerie, bistrot, kiosque (au 27)


def budget(c: TestClient, hub: HubContext, month: str = "2026-10") -> dict[str, object]:
    r = c.get(f"/api/finance/budget?month={month}", headers=token(hub, "brain=finance"))
    assert r.status_code == 200
    return r.json()


def test_unassigned_and_the_real_rest_to_spend() -> None:
    from hub.domains.finance.classement.app import spendable

    # non attribué : revenus 5 000, épargne 600, cibles 1 750 ; rien sans revenus attendus
    assert plan.unassigned(500_000, 60_000, 175_000) == 265_000
    assert plan.unassigned(None, 60_000, 175_000) is None
    # l'épargne visée pas encore versée, par catégorie, sans négatif
    assert spendable.savings_left({"3a": 60_000, "poche": 20_000}, {"3a": 50_000}) == 30_000
    assert spendable.savings_left({"3a": 60_000}, {"3a": 90_000}) == 0
    # reste réel : solde − charges encore dues − épargne à verser
    assert spendable.rest(240_000, 150_000, 30_000) == 60_000
    assert spendable.per_day(60_000, 4) == 12_000  # 5 jours, aujourd'hui compris
    assert spendable.per_day(-1, 4) is None


def test_a_refund_lowers_its_category_but_never_below_zero() -> None:
    lines = [
        Line("alimentation", "variable", -30_000, 3),
        Line("sante", "variable", 12_000, 1),  # remboursé au-delà de son coût sur la période
        Line("salaire", "income", 500_000, 1),
    ]
    t = Totals.of(lines)
    assert (t.variable, t.income) == (30_000, 512_000)
    assert t.savings == 500_000 - 30_000 + 12_000  # revenus − dépenses ne change pas
    assert [x.group for x in netted(lines)] == ["variable", "income", "income"]


def test_yearly_provision_pace_set_aside_and_likely_over() -> None:
    now = pace.clock(date(2026, 10, 1), date(2026, 11, 1), date(2026, 10, 16))
    elapsed = pace.year_elapsed(10, now)
    assert elapsed == (9 * 31 + 16, 12 * 31)
    assert pace.set_aside(150_000, 300_000, 10) == 50_000  # 1 500 sur octobre, nov., déc.
    assert pace.set_aside(350_000, 300_000, 10) == 0
    assert pace.yearly_state(310_000, 300_000, elapsed, 10) == "over"
    assert pace.yearly_state(290_000, 300_000, elapsed, 10) == "likely_over"
    assert pace.yearly_state(200_000, 300_000, elapsed, 10) == "ok"
    # en février, trop tôt pour projeter
    feb = pace.year_elapsed(2, pace.clock(date(2026, 2, 1), date(2026, 3, 1), date(2026, 2, 27)))
    assert pace.yearly_state(100_000, 300_000, feb, 2) == "ok"
    assert pace.yearly_state(1, None, feb, 2) == "untracked"


def test_the_plan_of_the_month_from_the_average_income(
    client: TestClient,  # noqa: F811
    ctx: HubContext,  # noqa: F811
    year: FinanceDomain,  # noqa: F811
) -> None:
    b = budget(client, ctx)
    p = b["plan"]
    assert (minor(p["income"]), p["income_source"]) == (SALARY, "average")
    assert minor(p["savings"]) == 0
    assert minor(p["targets"]) == 175_000
    assert minor(p["unassigned"]) == SALARY - 175_000
    assert minor(b["budgeted_expenses"]) == SPENT_OCT
    # le reste à dépenser est réel : le solde des comptes de dépense, moins ce qui doit sortir
    r = b["spendable"]
    assert r["accounts"] >= 1
    rest = minor(r["balance"]) - minor(r["pending"]) - minor(r["savings_left"])
    assert minor(r["rest"]) == rest
    assert minor(r["per_day"]) == rest // (b["days_left"] + 1)
    # la courbe : un point par jour jusqu'à aujourd'hui, le dernier vaut le dépensé
    assert len(b["daily"]) == 27
    assert b["daily"][-1] == SPENT_OCT
    assert b["daily"][0] == 150_000  # le loyer du 1er
    assert len(b["prev_daily"]) == 30
    assert b["prev_daily"][-1] == 188_000


def test_expected_income_and_savings_target_set_by_proposals(
    client: TestClient,  # noqa: F811
    ctx: HubContext,  # noqa: F811
    year: FinanceDomain,  # noqa: F811
) -> None:
    accept(ctx, create(ctx, "set_plan_income", {"amount_minor": 480_000}))
    accept(ctx, create(ctx, "set_budget", {"category_id": "epargne-3a", "amount_minor": 60_000}))
    p = budget(client, ctx)["plan"]
    assert (minor(p["income"]), p["income_source"]) == (480_000, "set")
    assert minor(p["savings"]) == 60_000
    assert minor(p["unassigned"]) == 480_000 - 60_000 - 175_000
    assert minor(budget(client, ctx)["spendable"]["savings_left"]) == 0  # déjà versée ce mois
    line = p["savings_lines"][0]
    assert (line["category"], minor(line["target"]), minor(line["done"])) == (
        "epargne-3a",
        60_000,
        60_000,
    )
    # sans montant : retour à la moyenne ; l'épargne ne compte pas dans le budget des dépenses
    accept(ctx, create(ctx, "set_plan_income", {"amount_minor": None}))
    b = budget(client, ctx)
    assert b["plan"]["income_source"] == "average"
    assert minor(b["budget"]) == 175_000


def test_aggregates_scope_has_no_curve_nor_savings_detail(
    client: TestClient,  # noqa: F811
    ctx: HubContext,  # noqa: F811
    year: FinanceDomain,  # noqa: F811
) -> None:
    r = client.get("/api/finance/budget?month=2026-10", headers=token(ctx, "aggregates"))
    b = r.json()
    assert (b["daily"], b["prev_daily"], b["plan"]["savings_lines"]) == ([], [], [])
    assert b["year_spent"] == []
    assert b["spendable"] is not None  # des soldes, pas une transaction


def test_charges_still_expected_are_taken_out_of_the_real_rest(
    year: FinanceDomain,  # noqa: F811
) -> None:
    from hub.domains.finance.classement.app import budget as budget_app
    from hub.domains.finance.classement.app import recurring
    from hub.platform.db import begin_immediate

    today = date(2026, 11, 3)  # rien d'importé en novembre : le loyer du 1er est attendu
    with begin_immediate(year.engine()) as conn:
        recurring.refresh(conn, today)
    with year.engine().connect() as conn:
        b = budget_app.budget(conn, "2026-11", "m", today, aggregates_only=False)
    p = b["plan"]
    pending = minor(p["pending"])
    assert pending >= 150_000  # le loyer au moins
    r = b["spendable"]
    assert minor(r["pending"]) == pending
    assert minor(r["rest"]) == minor(r["balance"]) - pending - minor(r["savings_left"])
    # un mois clos n'attend plus rien, et n'a pas de reste à dépenser
    with year.engine().connect() as conn:
        oct_ = budget_app.budget(conn, "2026-09", "m", date(2026, 10, 27), aggregates_only=False)
    assert minor(oct_["plan"]["pending"]) == 0
    assert oct_["spendable"] is None


def test_twelve_months_of_spending_per_category_for_yearly_targets(
    client: TestClient,  # noqa: F811
    ctx: HubContext,  # noqa: F811
    year: FinanceDomain,  # noqa: F811
) -> None:
    oct_ = {x["category"]: minor(x["spent"]) for x in budget(client, ctx)["year_spent"]}
    sep = {x["category"]: minor(x["spent"]) for x in budget(client, ctx, "2026-09")["year_spent"]}
    assert oct_["logement"] > 150_000  # plus d'un loyer : pas seulement le mois
    assert oct_["logement"] - sep["logement"] == 150_000  # glisse d'un mois : le loyer d'octobre
    assert "salaire" not in oct_  # les dépenses seulement


def test_flows_columns_add_up_when_a_category_is_refunded(monkeypatch: pytest.MonkeyPatch) -> None:
    from hub.domains.finance.classement.app import budget as budget_app

    lines = [
        Line("alimentation", "variable", -30_000, 3),
        Line("sante", "variable", 12_000, 1),  # remboursé au-delà de son coût sur la période
        Line("logement", "fixed", -150_000, 1),
        Line("3a", "savings", -50_000, 1),
        Line("salaire", "income", 500_000, 1),
    ]
    monkeypatch.setattr(budget_app, "lines_for", lambda _c, _m: lines)
    monkeypatch.setattr(budget_app, "category_names", lambda _c: {"sante": "Santé"})
    f = budget_app.flows(None, "2026-10", aggregates_only=False)  # type: ignore[arg-type]

    def total(xs: list[dict[str, Any]]) -> int:
        return sum(int(x["total"]["minor"]) for x in xs)

    groups = {g["group"]: g for g in f["groups"]}
    # la colonne des revenus fait le revenu affiché, le remboursement en est une source nommée
    assert total(f["sources"]) == f["income"]["minor"] == 512_000
    assert {s["name"] for s in f["sources"]} == {"salaire", "Santé (remboursements)"}
    # chaque groupe fait la somme de ses postes, aucun poste négatif
    for g in groups.values():
        assert total(g["items"]) == g["total"]["minor"]
        assert all(i["total"]["minor"] > 0 for i in g["items"])
    assert groups["variable"]["total"]["minor"] == 30_000
    assert f["remainder"]["minor"] == 512_000 - 180_000 - 50_000


def test_refunds_are_taken_off_the_spending_they_pay_back() -> None:
    from hub.domains.finance.classement.app.insights import refunds_moved

    groups = {"sante": "variable", "remboursements": "income"}
    lines = [
        Line("sante", "variable", -26_000, 2),
        Line("remboursements", "income", 21_000, 1),
        Line("salaire", "income", 500_000, 1),
    ]
    moved = refunds_moved(lines, "sante", groups)
    assert {(x.category, x.group, x.minor, x.count) for x in moved} == {
        ("sante", "variable", -5_000, 3),
        ("salaire", "income", 500_000, 1),
    }
    t = Totals.of(moved)
    # le revenu n'est plus gonflé, la dépense baisse d'autant : revenus − dépenses ne change pas
    assert (t.income, t.variable) == (500_000, 5_000)
    assert t.savings == Totals.of(lines).savings
    # remboursé au-delà de la dépense : le surplus redevient un revenu (netted), jamais négatif
    more = refunds_moved([Line("remboursements", "income", 30_000, 1)], "sante", groups)
    assert Totals.of(more).variable == 0
    assert Totals.of(more).income == 30_000
    # sans catégorie cible, rien ne bouge
    assert refunds_moved(lines, None, groups) == lines


def test_only_spending_accounts_make_the_real_rest(
    client: TestClient,  # noqa: F811
    ctx: HubContext,  # noqa: F811
    year: FinanceDomain,  # noqa: F811
) -> None:
    from hub.domains.finance.classement.app import spendable
    from hub.domains.finance.registre.app import catalog, opening
    from hub.platform.db import begin_immediate

    before = budget(client, ctx)["spendable"]
    # une poche d'épargne avec de l'argent dedans, hors comptes de dépense : rien ne change
    with begin_immediate(year.engine()) as conn:
        pocket = catalog.add_account(
            conn, institution="Banque", name="Poche", external_ref="poche:1", liquid=True
        )
        opening.open_account(conn, pocket.id, "2025-11-30", 50_000, "CHF")
    assert budget(client, ctx)["spendable"]["balance"] == before["balance"]
    with year.engine().connect() as conn:
        assert pocket.id not in spendable.spending_accounts(conn)
    # marquée compte de dépense (edit_account, Face ID) : son solde compte
    accept(ctx, create(ctx, "edit_account", {"account_id": pocket.id, "budget_account": True}))
    after = budget(client, ctx)["spendable"]
    assert minor(after["balance"]) == minor(before["balance"]) + 50_000
    assert after["accounts"] == before["accounts"] + 1
