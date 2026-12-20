"""Reste à dépenser (réel) : l'argent qu'il y a vraiment sur les comptes de dépense, moins ce qui
doit encore en sortir d'ici la fin de la période. Le budget (cibles, rythme, écart) reste du
prévu ; ce chiffre-ci ne l'est pas, il suit les soldes.

- Comptes de dépense : les comptes courants (`kind = 'cash'`) marqués « compte de dépense »
  (`budget_account`). Une poche d'épargne, un compte épargne n'en sont pas : leur argent est mis
  de côté.
- Solde : la somme des écritures de chaque compte, convertie dans la devise de base au cours du
  jour ; un compte sans cours est laissé de côté et signalé.
- Ce qui doit encore sortir : les charges fixes du mois pas encore passées (upcoming.py) et
  l'épargne visée pas encore versée (par catégorie d'épargne, la cible moins le versé).
- Reçu en avance : un salaire, un remboursement ou une rentrée sur une charge fixe arrivés sur
  ces comptes dans les jours d'avance avant le mois suivant (registre/app/early.py) comptent
  pour lui : ils sont sur le compte, mais pas à dépenser ce mois-ci.
- Par jour : le reste ÷ les jours restants, aujourd'hui compris ; rien s'il est négatif.
- `as_of` : la plus récente des dernières données des comptes, pour dire de quand date le solde.
  Pas la plus ancienne : un compte qui ne bouge plus (une devise de voyage) n'a pas de
  mouvement récent sans pour autant être périmé ; une source en panne se voit dans l'état des
  sources.
Seulement pour la période en cours : un mois clos n'a pas de solde « à dépenser ».
"""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import Connection, text

from hub.domains.finance.registre.app.early import EARLY
from hub.domains.finance.registre.app.fx import FxTable
from hub.domains.finance.registre.app.reads import budget_accounts, in_list, last_dates
from hub.domains.finance.registre.model import period
from hub.domains.finance.registre.model.amounts import in_base, shift_month
from hub.kernel.money import base_currency


def spending_accounts(conn: Connection) -> list[str]:
    """Les comptes de dépense : les comptes courants parmi les comptes du budget."""
    found = set(budget_accounts(conn))
    cash = conn.execute(text("SELECT id FROM accounts WHERE kind = 'cash'")).scalars()
    return sorted(str(a) for a in cash if str(a) in found)


_BALANCES = (
    "SELECT currency, sum(amount_minor) FROM entries WHERE account_id IN {ids} GROUP BY currency"
)


def balance(conn: Connection, accounts: list[str], today: date) -> tuple[int, list[str]]:
    """(solde total en devise de base, devises laissées de côté faute de cours)."""
    if not accounts:
        return 0, []
    ids, params = in_list("a", accounts)
    rows = conn.execute(
        text(_BALANCES.format(ids=ids)),
        params,
    ).fetchall()
    base = base_currency()
    total, missing = 0, []
    fx: FxTable | None = None
    for ccy, minor in rows:
        if ccy == base:
            total += int(minor)
            continue
        fx = fx or FxTable(conn)
        converted = fx.to_base(int(minor), str(ccy), today.isoformat())
        if converted is None:
            missing.append(str(ccy))
        else:
            total += converted
    return total, sorted(missing)


_AHEAD = (
    "SELECT v.currency, v.booking_date, sum(v.amount_minor) FROM v_budget_allocation v "
    "JOIN entries e ON e.seq = v.entry_seq LEFT JOIN categories c ON c.id = v.category_id "
    "WHERE v.account_id IN {ids} AND e.kind = 'movement' AND {early} "
    "AND v.booking_date >= :s AND v.booking_date <= :t GROUP BY 1, 2"
)


def ahead(conn: Connection, accounts: list[str], today: date) -> int:
    """L'argent déjà arrivé sur les comptes de dépense qui compte pour le mois budgétaire
    suivant (reçu en avance), en devise de base ; une devise sans cours est laissée de côté."""
    days = period.early_days()
    if not accounts or not days:
        return 0
    _, after = period.bounds(period.month_of(today))
    ids, params = in_list("a", accounts)
    rows = conn.execute(
        text(_AHEAD.format(ids=ids, early=EARLY)),
        {**params, "s": (after - timedelta(days=days)).isoformat(), "t": today.isoformat()},
    ).fetchall()
    base = base_currency()
    total = 0
    fx: FxTable | None = None
    for ccy, day, minor in rows:
        if ccy == base:
            total += int(minor)
            continue
        fx = fx or FxTable(conn)
        converted = fx.to_base(int(minor), str(ccy), str(day))
        total += converted or 0
    return total


def savings_left(targets: dict[str, int], put: dict[str, int]) -> int:
    """L'épargne visée pas encore versée : par catégorie, la cible moins le versé, sans négatif."""
    return sum(max(0, t - max(0, put.get(c, 0))) for c, t in targets.items())


def rest(cash: int, pending: int, to_save: int, early: int = 0) -> int:
    return cash - pending - to_save - early


def per_day(value: int, days_left: int) -> int | None:
    """Le reste ÷ les jours restants, aujourd'hui compris (`days_left` les compte après)."""
    return None if value < 0 else value // (days_left + 1)


def spendable(
    conn: Connection,
    today: date,
    *,
    pending: int,
    targets: dict[str, int],
    put: dict[str, int],
    days_left: int,
) -> dict[str, object]:
    accounts = spending_accounts(conn)
    cash, missing = balance(conn, accounts, today)
    to_save = savings_left(targets, put)
    early = ahead(conn, accounts, today)
    value = rest(cash, pending, to_save, early)
    dates = last_dates(conn)
    known = [dates[a] for a in accounts if a in dates]
    return {
        "balance": in_base(cash),
        "pending": in_base(pending),
        "savings_left": in_base(to_save),
        "ahead": in_base(early),
        "ahead_for": shift_month(period.month_of(today), 1),
        "rest": in_base(value),
        "per_day": None if (p := per_day(value, days_left)) is None else in_base(p),
        "accounts": len(accounts),
        "as_of": max(known) if known else None,
        "missing_fx": missing,
    }
