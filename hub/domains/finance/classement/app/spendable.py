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
- Par jour : le reste ÷ les jours restants, aujourd'hui compris ; rien s'il est négatif.
- `as_of` : la plus récente des dernières données des comptes, pour dire de quand date le solde.
  Pas la plus ancienne : un compte qui ne bouge plus (une devise de voyage) n'a pas de
  mouvement récent sans pour autant être périmé ; une source en panne se voit dans l'état des
  sources.
Seulement pour la période en cours : un mois clos n'a pas de solde « à dépenser ».
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import Connection, text

from hub.domains.finance.registre.app.fx import FxTable
from hub.domains.finance.registre.app.reads import budget_accounts, in_list, last_dates
from hub.domains.finance.registre.model.amounts import in_base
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


def savings_left(targets: dict[str, int], put: dict[str, int]) -> int:
    """L'épargne visée pas encore versée : par catégorie, la cible moins le versé, sans négatif."""
    return sum(max(0, t - max(0, put.get(c, 0))) for c, t in targets.items())


def rest(cash: int, pending: int, to_save: int) -> int:
    return cash - pending - to_save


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
    value = rest(cash, pending, to_save)
    dates = last_dates(conn)
    known = [dates[a] for a in accounts if a in dates]
    return {
        "balance": in_base(cash),
        "pending": in_base(pending),
        "savings_left": in_base(to_save),
        "rest": in_base(value),
        "per_day": None if (p := per_day(value, days_left)) is None else in_base(p),
        "accounts": len(accounts),
        "as_of": max(known) if known else None,
        "missing_fx": missing,
    }
