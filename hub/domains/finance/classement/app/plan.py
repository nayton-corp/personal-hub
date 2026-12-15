"""Plan du mois (refonte du budget, lot A) : revenus attendus, épargne visée, non attribué, et les
dépenses cumulées jour par jour pour la courbe de l'écran.

- Revenus attendus : le montant saisi en vigueur au début du mois (`plan_income`), sinon la
  moyenne des revenus des trois mois complets d'avant (les mois sans revenu n'y entrent pas).
- Épargne visée : la somme des cibles posées sur les catégories d'épargne.
- Non attribué : revenus attendus − épargne visée − cibles des dépenses (une cible annuelle
  pour son douzième). Négatif : le plan dépasse les revenus.
- Le reste à dépenser n'est plus ici : il est réel (spendable.py), d'après les soldes des comptes
  de dépense. Le plan sert à régler (non attribué) et à suivre l'épargne visée.
Montants en centimes de la devise de base ; le front affiche, il ne calcule pas.
"""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import Connection, text

from hub.domains.finance.classement.app import spendable, upcoming
from hub.domains.finance.classement.app.insights import (
    REFUNDS,
    Target,
    category_groups,
    category_names,
    lines_for,
    off_budget,
    refund_target,
    targets,
    yearly,
)
from hub.domains.finance.classement.app.totals import EXPENSE_GROUPS, Line, Totals, scope_clause
from hub.domains.finance.registre.app.fx import FxTable
from hub.domains.finance.registre.model import period as period_rules
from hub.domains.finance.registre.model.amounts import (
    UNCATEGORIZED,
    in_base,
    previous_months,
    shift_month,
)
from hub.kernel.money import base_currency

AVERAGE_MONTHS = 3  # mois complets pris pour la moyenne des revenus


def entered_income(conn: Connection, month: str) -> tuple[int, int | None] | None:
    """(seq, montant) de la dernière saisie en vigueur au début du mois ; None sans saisie. Un
    montant None revient à la moyenne."""
    row = conn.execute(
        text(
            "SELECT seq, amount_minor FROM plan_income WHERE currency = :ccy "
            "AND valid_from <= :m ORDER BY seq DESC LIMIT 1"
        ),
        {"ccy": base_currency(), "m": f"{month}-01"},
    ).first()
    return None if row is None else (int(row[0]), None if row[1] is None else int(row[1]))


def average_income(conn: Connection, month: str) -> int | None:
    found = [
        income
        for m in previous_months(month, AVERAGE_MONTHS)
        if (income := Totals.of(lines_for(conn, [m])).income) > 0
    ]
    return (sum(found) + len(found) // 2) // len(found) if found else None


def expected_income(conn: Connection, month: str) -> tuple[int | None, str | None]:
    """(montant, origine) : `set` saisi, `average` moyenne des mois d'avant, (None, None) sans
    rien pour en juger."""
    entered = entered_income(conn, month)
    if entered is not None and entered[1] is not None:
        return entered[1], "set"
    average = average_income(conn, month)
    return (average, "average") if average is not None else (None, None)


def savings_targets(conn: Connection, month: str, groups: dict[str, str]) -> dict[str, Target]:
    return {c: t for c, t in targets(conn, month).items() if groups.get(c) == "savings"}


def unassigned(income: int | None, savings: int, targeted: int) -> int | None:
    """Non attribué : revenus attendus − épargne visée − cibles ; None sans revenus attendus."""
    return None if income is None else income - savings - targeted


# dépenses par jour et par catégorie, dans le périmètre du budget (totals._SCOPE)
_DAILY = (
    "SELECT v.booking_date, coalesce(v.category_id, :unc), "
    "CASE WHEN c.grp IS NOT NULL THEN c.grp WHEN v.amount_minor < 0 THEN 'variable' "
    "ELSE 'income' END, sum(v.amount_minor), v.currency "
    "FROM v_entry_allocation v JOIN entries e ON e.seq = v.entry_seq "
    "JOIN accounts a ON a.id = v.account_id LEFT JOIN categories c ON c.id = v.category_id "
    "WHERE {scope} AND e.kind != 'opening' AND v.booking_date >= :s AND v.booking_date < :e "
    "GROUP BY 1, 2, 3, 5"
)


def daily(conn: Connection, month: str, skip: frozenset[str], until: date | None) -> list[int]:
    """Dépensé cumulé à la fin de chaque jour du mois, hors catégories `skip` (suivies à
    l'année, hors budget), jusqu'à `until` compris (le mois entier sans lui). Comme le dépensé
    du budget, une catégorie remboursée au-delà de son coût ne descend pas sous 0 ; le dernier
    point vaut ce dépensé."""
    start, after = period_rules.bounds(month)
    last = after - timedelta(days=1) if until is None else min(until, after - timedelta(days=1))
    if last < start:
        return []
    scope, params = scope_clause(conn)
    rows = conn.execute(
        text(_DAILY.format(scope=scope)),
        {
            **params,
            "unc": UNCATEGORIZED,
            "s": start.isoformat(),
            "e": (last + timedelta(days=1)).isoformat(),
        },
    ).fetchall()
    base = base_currency()
    refund_to = refund_target(conn)
    refund_grp = category_groups(conn).get(refund_to or "", "")
    fx: FxTable | None = None
    by_day: dict[str, dict[str, int]] = {}
    for day, cat, grp, total, ccy in rows:
        if cat == REFUNDS and refund_to is not None:
            cat, grp = refund_to, refund_grp  # versés dans leur catégorie, comme report_for
        if grp not in EXPENSE_GROUPS or cat in skip:
            continue
        minor = int(total)
        if ccy != base:
            fx = fx or FxTable(conn)
            converted = fx.to_base(minor, str(ccy), str(day))
            if converted is None:
                continue  # sans change ce jour-là : le budget le signale déjà (missing_fx)
            minor = converted
        slot = by_day.setdefault(str(day), {})
        slot[str(cat)] = slot.get(str(cat), 0) - minor
    running: dict[str, int] = {}
    out: list[int] = []
    day = start
    while day <= last:
        for cat, spent in by_day.get(day.isoformat(), {}).items():
            running[cat] = running.get(cat, 0) + spent
        out.append(sum(max(0, v) for v in running.values()))
        day += timedelta(days=1)
    return out


def month_plan(
    conn: Connection,
    months: list[str],
    lines: list[Line],
    *,
    budget: int | None,
    provisions: int,
    today: date | None,
    days_left: int,
    aggregates_only: bool,
) -> dict[str, object]:
    """Le plan de la période (`plan`), le reste à dépenser réel du mois en cours (`spendable`), et
    pour un mois seul sa courbe (`daily`, `prev_daily`) : `budget` la somme des cibles du mois,
    `provisions` le douzième des cibles annuelles, `today` le jour d'aujourd'hui si la période
    est en cours. La portée `aggregates` n'a ni courbe ni détail par catégorie d'épargne : un
    point ou une ligne pourrait révéler une transaction."""
    n, month = len(months), months[-1]
    groups = category_groups(conn)
    skip = yearly(conn) | off_budget(conn)
    names = category_names(conn)
    income, source = expected_income(conn, month)
    expected = income * n if income is not None else None
    saving = savings_targets(conn, month, groups)
    put = {x.category: -x.minor for x in lines if x.group == "savings"}
    savings = sum(t.monthly for t in saving.values()) * n
    targeted = (budget or 0) + provisions
    # le mois en cours : ce qui est encore attendu ; un mois clos n'attend plus rien
    pending = (
        sum(d.amount for d in upcoming.month_dues(conn, month, today) if d.status != "paid")
        if today is not None and n == 1
        else 0
    )
    plan: dict[str, object] = {
        "income": _money(expected),
        "income_source": source,
        "savings": in_base(savings),
        "targets": in_base(targeted),
        "pending": in_base(pending),
        "provisions": in_base(provisions),
        "unassigned": _money(unassigned(expected, savings, targeted)),
        "savings_lines": []
        if aggregates_only
        else [
            {
                "category": c,
                "name": names.get(c, c),
                "target": in_base(t.monthly * n),
                "done": in_base(max(0, put.get(c, 0))),
            }
            for c, t in sorted(saving.items())
        ],
    }
    curve = n == 1 and not aggregates_only
    real = (
        spendable.spendable(
            conn,
            today,
            pending=pending,
            targets={c: t.monthly for c, t in saving.items()},
            put=put,
            days_left=days_left,
        )
        if today is not None and n == 1
        else None
    )
    return {
        "plan": plan,
        "spendable": real,
        "daily": daily(conn, month, skip, today) if curve else [],
        "prev_daily": daily(conn, shift_month(month, -1), skip, None) if curve else [],
    }


def _money(minor: int | None) -> dict[str, object] | None:
    return None if minor is None else in_base(minor)
