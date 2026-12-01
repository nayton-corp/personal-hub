"""Chiffres de l'app (ticket L2-02) : les neuf calculs du dashboard prototype, côté serveur et
en centimes.

Le « mois en cours » vient toujours du paramètre `month` et « aujourd'hui » de l'appelant ;
rien n'est déduit des données. Le début d'année est le 31 décembre précédent. Les rapports
sont des décimales en texte (`"0.2534"`), jamais des flottants.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from sqlalchemy import Connection, text

from hub.domains.finance import thresholds
from hub.domains.finance.classement.app.totals import (
    EXPENSE_GROUPS as EXPENSE_GROUPS,
)
from hub.domains.finance.classement.app.totals import (
    Line,
    Lines,
    Totals,
    period_report,
)
from hub.domains.finance.packs import CountryPack
from hub.domains.finance.packs import instance as packs
from hub.domains.finance.registre.app.reads import budget_accounts, in_list, last_dates
from hub.domains.finance.registre.model import institutions
from hub.domains.finance.registre.model.amounts import (
    MIN_COUNT_FOR_AGGREGATES,
    OTHERS,
    UNCATEGORIZED,
    in_base,
    ratio,
    span,
)
from hub.kernel.money import base_currency

PENSION_DEPOSITS = institutions.like_any(
    "bank_tx_code", institutions.prefixes(pension_deposit=True)
)
FLOW_GROUPS = ("fixed", "variable", "savings")
NAMES_EXTRA = {UNCATEGORIZED: "À catégoriser", OTHERS: "Autres"}


# --- périodes ---------------------------------------------------------------------------------


# --- briques ----------------------------------------------------------------------------------


def category_names(conn: Connection) -> dict[str, str]:
    names = {r[0]: r[1] for r in conn.execute(text("SELECT id, name FROM categories"))}
    return {**names, **NAMES_EXTRA}


@dataclass(frozen=True)
class Target:
    """La cible d'une catégorie telle que saisie, avec sa cadence (audit M4)."""

    amount: int
    cadence: str  # month | year

    @property
    def monthly(self) -> int:
        """La cible du mois ; d'une cible annuelle, un douzième (lecture seulement)."""
        return self.amount if self.cadence == "month" else (self.amount + 6) // 12

    @property
    def annual(self) -> int:
        return self.amount if self.cadence == "year" else self.amount * 12


def target_of(monthly: int, amount: int | None, cadence: str | None, fallback: str) -> Target:
    """Une ligne de `budgets` : le montant saisi s'il est là, sinon l'ancien mensuel relu avec la
    cadence du réglage (`budget_cadence`)."""
    if amount is not None and cadence is not None:
        return Target(int(amount), cadence)
    cadence = fallback or "month"
    return Target(int(monthly) * 12 if cadence == "year" else int(monthly), cadence)


_TARGETS = (
    "SELECT b.category_id, b.monthly_minor, b.amount_minor, b.cadence, c.cadence FROM budgets b "
    "LEFT JOIN budget_cadence c ON c.category_id = b.category_id "
    "WHERE b.currency = :ccy AND b.seq = (SELECT max(seq) FROM budgets "
    "WHERE category_id = b.category_id{where})"
)


def category_modes(conn: Connection) -> dict[str, str]:
    """Mode budgétaire de chaque catégorie (lot Q) : le choisi, sinon celui du pack du pays."""
    pack = packs.current()
    rows = conn.execute(text("SELECT id, mode FROM categories"))
    return {str(r[0]): str(r[1]) if r[1] else pack.mode_of(str(r[0])) for r in rows}


def off_budget(conn: Connection) -> frozenset[str]:
    """Catégories hors budget : ni dans le dépensé, ni dans le reste, ni dans les revenus."""
    return frozenset(c for c, m in category_modes(conn).items() if m == "off_budget")


def targets(conn: Connection, month: str) -> dict[str, Target]:
    """Cible en vigueur au début du mois, par catégorie (la dernière ligne gagne). Une dernière
    ligne à zéro retire la cible : la catégorie redevient « hors budget », elle n'est pas
    « dépassée » au premier centime (audit du 10/11, B3). Une catégorie qui n'est pas en mode
    « avec cible » (lot Q) n'en a pas, même si une ancienne ligne en porte une."""
    rows = conn.execute(
        text(_TARGETS.format(where=" AND valid_from <= :m")),
        {"m": f"{month}-01", "ccy": base_currency()},
    )
    found = {r[0]: target_of(r[1], r[2], r[3], r[4]) for r in rows}
    for cat, delta in moves(conn, month).items():  # lot D : déplacé pour ce mois seulement
        was = found.get(cat)
        if was is None or was.cadence == "month":
            found[cat] = Target((was.amount if was else 0) + delta, "month")
    modes = category_modes(conn)
    return {c: t for c, t in found.items() if t.amount > 0 and modes.get(c, "target") == "target"}


def moves(conn: Connection, month: str) -> dict[str, int]:
    """Ce que les déplacements du mois (`budget_moves`) ajoutent (ou retirent) à chaque cible."""
    out: dict[str, int] = {}
    rows = conn.execute(
        text(
            "SELECT from_category, to_category, amount_minor FROM budget_moves "
            "WHERE month = :m AND currency = :ccy"
        ),
        {"m": month, "ccy": base_currency()},
    )
    for src, dst, amount in rows:
        out[str(src)] = out.get(str(src), 0) - int(amount)
        out[str(dst)] = out.get(str(dst), 0) + int(amount)
    return out


def category_groups(conn: Connection) -> dict[str, str]:
    return {r[0]: r[1] for r in conn.execute(text("SELECT id, grp FROM categories"))}


def yearly(conn: Connection) -> frozenset[str]:
    """Catégories suivies à l'année (vacances, entretien) : la cadence de leur dernière cible,
    sinon le réglage `budget_cadence` ; elles sortent du budget et du reste à vivre du mois."""
    rows = conn.execute(text(_TARGETS.format(where="")), {"ccy": base_currency()}).fetchall()
    found = {str(r[0]) for r in rows if target_of(r[1], r[2], r[3], r[4]).cadence == "year"}
    known = {str(r[0]) for r in rows}
    settings = conn.execute(text("SELECT category_id FROM budget_cadence WHERE cadence = 'year'"))
    return frozenset(found | {str(r[0]) for r in settings if str(r[0]) not in known})


def expense_budget(conn: Connection, month: str) -> int | None:
    groups, year = category_groups(conn), yearly(conn)
    found = {
        c: t.monthly
        for c, t in targets(conn, month).items()
        if groups.get(c) in EXPENSE_GROUPS and c not in year
    }
    return sum(found.values()) if found else None


def monthly_expenses(lines: list[Line], year: frozenset[str]) -> int:
    """Dépenses de la période hors catégories suivies à l'année, en positif ; une catégorie
    remboursée au-delà de ce qu'elle a coûté compte pour 0 (totals.netted)."""
    return -sum(
        min(0, x.minor) for x in lines if x.group in EXPENSE_GROUPS and x.category not in year
    )


# « Remboursements » (caisse maladie, retours) : déduits de la dépense qu'ils remboursent, comme
# un remboursement classé dans sa catégorie, pas comptés en revenu (le standard des apps de budget)
REFUNDS = "remboursements"
REFUNDS_TO = "sante"


def refund_target(conn: Connection) -> str | None:
    """La catégorie de dépense où vont les remboursements, si elle existe."""
    groups = category_groups(conn)
    return REFUNDS_TO if groups.get(REFUNDS_TO) in EXPENSE_GROUPS else None


def refunds_moved(lines: list[Line], target: str | None, groups: dict[str, str]) -> list[Line]:
    """Les lignes « Remboursements » versées dans la catégorie `target` (même groupe qu'elle)."""
    if target is None or not any(x.category == REFUNDS for x in lines):
        return lines
    out: dict[tuple[str, str], Line] = {}
    for x in lines:
        if x.category == REFUNDS:
            x = Line(target, groups[target], x.minor, x.count)
        key = (x.category, x.group)
        was = out.get(key)
        out[key] = x if was is None else Line(*key, was.minor + x.minor, was.count + x.count)
    return sorted(out.values(), key=lambda x: (x.minor, x.category))


def report_for(conn: Connection, months: list[str]) -> Lines:
    """Les totaux par catégorie du budget de la période, sans les catégories hors budget, les
    remboursements déduits de la catégorie qu'ils remboursent."""
    start, end = span(months)
    report = period_report(conn, start, end)
    off = off_budget(conn)
    lines = [x for x in report.lines if x.category not in off]
    lines = refunds_moved(lines, refund_target(conn), category_groups(conn))
    return Lines(lines, report.missing_fx)


def off_budget_lines(conn: Connection, months: list[str]) -> list[Line]:
    """Les catégories hors budget de la période (montant signé : négatif, plus envoyé que reçu)."""
    off = off_budget(conn)
    if not off:
        return []
    start, end = span(months)
    found: dict[str, Line] = {}
    for x in period_report(conn, start, end).lines:
        if x.category in off:
            was = found.get(x.category)
            found[x.category] = (
                x
                if was is None
                else Line(x.category, was.group, was.minor + x.minor, was.count + x.count)
            )
    return sorted(found.values(), key=lambda x: (x.minor, x.category))


def lines_for(conn: Connection, months: list[str]) -> list[Line]:
    return report_for(conn, months).lines


def merge_small(items: list[dict[str, Any]], key: str = "total") -> list[dict[str, Any]]:
    """Portée aggregates : une catégorie de moins de 3 écritures rejoint « Autres »."""
    kept = [i for i in items if i["count"] >= MIN_COUNT_FOR_AGGREGATES]
    small = [i for i in items if i["count"] < MIN_COUNT_FOR_AGGREGATES]
    if not small:
        return kept
    other: dict[str, Any] = {
        "category": OTHERS,
        "name": NAMES_EXTRA[OTHERS],
        key: in_base(sum(i[key]["minor"] for i in small)),
        "count": sum(i["count"] for i in small),
    }
    for extra in ("group",):
        if extra in small[0]:
            other[extra] = small[0][extra] if len({i[extra] for i in small}) == 1 else "mixed"
    if "target" in small[0]:
        tg = [i["target"]["minor"] for i in small if i["target"]]
        other["target"] = in_base(sum(tg)) if tg else None
        other["ratio"] = ratio(other[key]["minor"], sum(tg)) if tg else None
        other["over"] = bool(tg) and other[key]["minor"] > sum(tg)
    return [*kept, other]


def totals_json(t: Totals) -> dict[str, Any]:
    return {
        "income": in_base(t.income),
        "expenses": in_base(t.expenses),
        "fixed": in_base(t.fixed),
        "variable": in_base(t.variable),
        "savings": in_base(t.savings),
        "invested": in_base(t.invested),
        "rate": ratio(t.savings, t.income),
    }


def last_clbds(conn: Connection) -> list[tuple[str, str | None]]:
    rows = conn.execute(
        text(
            "SELECT a.id, (SELECT max(on_date) FROM checkpoints c WHERE c.account_id = a.id "
            "AND c.kind = 'CLBD') FROM accounts a WHERE a.kind = 'cash' AND a.closed_on IS NULL"
        )
    ).fetchall()
    return [(r[0], r[1]) for r in rows]


def stale_accounts(conn: Connection, today: date, days: int | None = None) -> int:
    """Comptes affichés dont la dernière donnée (écriture, position, solde de clôture) a plus de
    `days` jours (réglage `stale_account_days`). Un compte jamais alimenté n'en fait pas partie."""
    limit = (today - timedelta(days=days or thresholds.current().stale_account_days)).isoformat()
    ids = conn.execute(
        text("SELECT id FROM accounts WHERE closed_on IS NULL AND hidden = 0")
    ).scalars()
    dates = last_dates(conn)
    return sum(1 for a in ids if (d := dates.get(a)) is not None and d < limit)


def to_categorize(conn: Connection) -> int:
    return int(
        conn.execute(
            text(
                # un côté de virement apparié n'attend pas de catégorie (lot 6, v_entry_shown)
                "SELECT count(*) FROM entries e LEFT JOIN v_entry_shown vc "
                "ON vc.entry_seq = e.seq WHERE vc.category_id IS NULL AND e.kind = 'movement'"
            )
        ).scalar_one()
    )


def pillar3a_year(
    conn: Connection, year: int, until: date, cap: int | None, pack: CountryPack
) -> dict[str, Any]:
    """Versements de l'épargne-retraite plafonnée (pilier 3a) de l'année : ceux que la
    fondation a reçus (avis de versement) ou, à défaut, les paiements catégorisés dans la
    catégorie du pack sur les comptes courants ; le plus grand des deux, pour qu'un historique
    incomplet ou une catégorie manquante ne sous-estime rien. `cap` : `[finance]
    pillar3a_cap_minor`, sinon le plafond du pack (une année absente prend le dernier connu)."""
    if cap is None:
        cap = pack.pension_cap(year) or 0
    period = {"ccy": base_currency(), "s": f"{year}-01-01", "e": until.isoformat()}
    ids, params = in_list("a", budget_accounts(conn))
    from_bank = 0
    if pack.pension_category:
        from_bank = -int(
            conn.execute(
                text(
                    "SELECT coalesce(sum(amount_minor), 0) FROM v_entry_allocation "
                    f"WHERE category_id = :c AND account_id IN {ids} AND currency = :ccy "
                    "AND booking_date >= :s AND booking_date <= :e"
                ),
                {**params, **period, "c": pack.pension_category},
            ).scalar_one()
        )
    at_viac = int(
        conn.execute(
            text(
                "SELECT coalesce(sum(amount_minor), 0) FROM entries "
                f"WHERE ({PENSION_DEPOSITS}) AND currency = :ccy "
                "AND booking_date >= :s AND booking_date <= :e"
            ),
            period,
        ).scalar_one()
    )
    paid = max(from_bank, at_viac)
    return {
        "year": year,
        "cap": in_base(cap),
        "paid": in_base(paid),
        "margin": in_base(max(0, cap - paid)),
        "source": "viac" if at_viac and at_viac >= from_bank else "bank",
    }


# --- routes -----------------------------------------------------------------------------------


# --- export -----------------------------------------------------------------------------------
