"""L'argent reçu en avance (`set_early_days`, migration 0036) : un salaire, ou une rentrée classée
dans une charge fixe (la part de loyer d'une colocataire), reçus peu avant le début d'un mois
budgétaire comptent pour ce mois-là. Les dépenses restent au mois de leur date."""

from __future__ import annotations

import importlib
import sqlite3
from datetime import date

from fastapi.testclient import TestClient
from sqlalchemy import text

from hub.core.context import HubContext
from hub.domains.finance.classement.app import plan, totals
from hub.domains.finance.domain import FinanceDomain
from hub.domains.finance.registre.app import ledger
from hub.domains.finance.registre.model import period
from hub.platform.db import begin_immediate
from tests.finance.test_app_reads import (  # noqa: F401  (fixtures)
    client,
    ctx,
    fin,
    minor,
    year,
)
from tests.finance.test_finance_api import app_session

migration = importlib.import_module("hub.domains.finance.migrations.versions.0036_early_income")


def test_budget_month_moves_only_early_money() -> None:
    period.set_rules([("1900-01", 25)])
    try:
        period.set_early_days(10)
        # « 2027-01 » va du 25 décembre au 24 janvier
        assert period.budget_month(date(2026, 12, 20), early=True) == "2027-01"
        assert period.budget_month(date(2026, 12, 15), early=True) == "2027-01"
        assert period.budget_month(date(2026, 12, 14), early=True) == "2026-12"
        # une dépense, ou une rentrée qui n'est ni un salaire ni une charge fixe, ne bouge pas
        assert period.budget_month(date(2026, 12, 20), early=False) == "2026-12"
        # dans le mois, rien ne bouge
        assert period.budget_month(date(2026, 12, 26), early=True) == "2027-01"
        period.set_early_days(0)
        assert period.budget_month(date(2026, 12, 20), early=True) == "2026-12"
        period.set_early_days(16)  # hors bornes : coupé
        assert period.early_days() == 0
    finally:
        period.set_early_days(0)
        period.set_rules([])


def _categorize(domain: FinanceDomain, counterparty: str, category: str) -> None:
    with begin_immediate(domain.engine()) as conn:
        (seq,) = conn.execute(
            text("SELECT seq FROM entries WHERE counterparty = :c"), {"c": counterparty}
        ).one()
        ledger.append(
            conn,
            "categorizations",
            {
                "entry_seq": seq,
                "category_id": category,
                "source": "user",
                "rule_id": None,
                "proposal_id": None,
                "created_at": "y",
            },
        )


def test_early_salary_and_rent_share_count_in_the_next_month(
    client: TestClient,  # noqa: F811
    ctx: HubContext,  # noqa: F811
    year: FinanceDomain,  # noqa: F811
) -> None:
    from hub.core import proposals
    from tests.finance.test_double_sas import APP, accept, create

    app_session(ctx, client)
    # une instance neuve, aux mois civils : rien ne bouge
    assert client.get("/api/finance/settings").json()["early_days"] == 0
    # le mois commence le 26 : le salaire du 25 arrive un jour avant ; le 23 octobre, une
    # colocataire rembourse sa part du loyer (classée dans Logement, une charge fixe)
    assert accept(ctx, create(ctx, "set_month_start", {"start_day": 26})).status == "applied"
    _categorize(year, "Remboursement Inconnu", "logement")

    def income(month: str) -> int:
        return minor(client.get(f"/api/finance/summary?month={month}").json()["income"])

    def rent(month: str) -> int:
        b = client.get(f"/api/finance/budget?month={month}").json()
        return minor({x["category"]: x for x in b["lines"]}["logement"]["spent"])

    # sans avance : le salaire du 25 octobre et la part de loyer comptent en octobre
    assert (income("2026-10"), income("2026-11")) == (500_000, 0)
    assert rent("2026-10") == 148_000
    p = create(ctx, "set_early_days", {"days": 3})
    assert p.preview["summary"] == (
        "Salaire reçu en avance, compté au mois suivant : jusqu'à 3 jours avant (avant : jamais)"
    )
    assert accept(ctx, p).status == "applied"
    assert client.get("/api/finance/settings").json()["early_days"] == 3
    # octobre garde le salaire du 25 septembre (en avance pour lui) ; celui du 25 octobre et la
    # part de loyer du 23 passent en novembre, qui n'a pas encore de loyer payé : elle y reste
    # une rentrée
    assert (income("2026-10"), income("2026-11")) == (500_000, 502_000)
    assert rent("2026-10") == 150_000
    # les dépenses ne bougent pas : le kiosque du 22 octobre reste en octobre
    with year.engine().connect() as conn:
        report = totals.period_report(conn, "2026-09-26", "2026-10-26")
        cats = {x.category for x in report.lines}
        assert "a-categoriser" in cats
        # la courbe du mois : la part de loyer n'y descend plus le dépensé d'octobre
        assert plan.daily(conn, "2026-10", frozenset(), None)[-1] >= 150_000
    # la tendance range chaque jour dans le mois où il compte
    trend = client.get("/api/finance/trend?category=logement&months=2&month=2026-11").json()
    assert [(x["month"], minor(x["total"])) for x in trend["series"]] == [
        ("2026-10", -150_000),
        ("2026-11", 2_000),
    ]
    # l'inverse repose le réglage d'avant
    with ctx.core.engine.connect() as conn:
        fresh = proposals.get(conn, p.id)
    assert proposals.revert(ctx, APP, fresh, None).status == "applied"
    assert client.get("/api/finance/settings").json()["early_days"] == 0
    assert (income("2026-10"), income("2026-11")) == (500_000, 0)


def test_the_migration_starts_at_ten_days_when_the_month_follows_the_payday() -> None:
    for rules, expected in (([], 0), ([("1900-01", 1)], 0), ([("2026-10", 25)], 10)):
        db = sqlite3.connect(":memory:")
        db.execute("CREATE TABLE budget_period_rules (valid_from TEXT, start_day INTEGER)")
        db.executemany("INSERT INTO budget_period_rules VALUES (?, ?)", rules)
        for statement in migration.STATEMENTS:
            db.execute(statement)
        assert db.execute("SELECT days FROM budget_early_rules").fetchall() == [(expected,)]
