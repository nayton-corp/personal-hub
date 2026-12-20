"""L'argent reçu en avance (period.early_days) : quelles écritures la règle déplace au mois
budgétaire suivant, le mois où compte une écriture, et la proposition `keep_in_month` qui garde
une rentrée dans le mois de sa date (migration 0037)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import NamedTuple

from pydantic import BaseModel
from sqlalchemy import Connection, text

from hub.core.domain import Preview
from hub.domains.finance.registre.app.kinds import (
    EntryId,
    Params,
    bad,
    entry_brief,
    entry_row,
    fp,
    shown_amount,
)
from hub.domains.finance.registre.model import period
from hub.kernel.clock import now_iso
from hub.kernel.ids import new_id

# Catégories de revenu que la règle déplace ; une rentrée sur une charge fixe aussi.
EARLY_INCOME = ("salaire", "remboursements")
# la clause SQL (alias v : une vue d'allocation, c : categories) d'une écriture que la règle
# déplace : une rentrée de ces catégories ou d'une charge fixe, sauf si elle est gardée
EARLY = (
    "(v.amount_minor > 0 AND (v.category_id IN ('salaire', 'remboursements') "
    "OR c.grp = 'fixed') AND v.entry_seq NOT IN (SELECT entry_seq FROM v_budget_kept))"
)


def _eligible(conn: Connection, amount_minor: int, category: str | None) -> bool:
    if amount_minor <= 0 or category is None:
        return False
    if category in EARLY_INCOME:
        return True
    grp = conn.execute(text("SELECT grp FROM categories WHERE id = :c"), {"c": category}).scalar()
    return grp == "fixed"


def _kept(conn: Connection, seq: int) -> bool:
    row = conn.execute(text("SELECT 1 FROM v_budget_kept WHERE entry_seq = :s"), {"s": seq}).first()
    return row is not None


class Budget(NamedTuple):
    """Le mois budgétaire d'une écriture : `month` celui de sa date, `counts_in` celui où elle
    compte, `early` reçue en avance (la règle la déplace), `kept` gardée dans son mois."""

    month: str
    counts_in: str
    early: bool
    kept: bool


def entry_budget(
    conn: Connection, seq: int, day: str, amount_minor: int, category: str | None
) -> Budget:
    on = date.fromisoformat(day)
    month = period.month_of(on)
    early = _eligible(conn, amount_minor, category) and period.budget_month(on, True) != month
    kept = early and _kept(conn, seq)
    return Budget(month, period.budget_month(on, early and not kept), early, kept)


def detail(conn: Connection, entry_id: str) -> dict[str, object]:
    """Le mois budgétaire d'une écriture pour son détail dans l'app (`Budget`)."""
    e = entry_row(conn, entry_id)
    return entry_budget(
        conn, int(e.seq), str(e.booking_date), int(e.amount_minor), e.category_id
    )._asdict()


class KeepInMonth(Params):
    entry_id: EntryId
    keep: bool = True


class _Entry(NamedTuple):
    seq: int
    id: str
    day: str
    shown: str
    brief: dict[str, object]
    budget: Budget


def _entry(conn: Connection, entry_id: str) -> _Entry:
    e = entry_row(conn, entry_id)
    state = entry_budget(conn, e.seq, e.booking_date, int(e.amount_minor), e.category_id)
    if not state.early:
        raise bad("cette écriture n'est pas reçue en avance : elle compte déjà dans son mois")
    shown = shown_amount(e.amount_minor, e.currency)
    return _Entry(int(e.seq), str(e.id), str(e.booking_date), shown, entry_brief(e), state)


class KeepInMonthHandler:
    """Garde une rentrée reçue en avance dans le mois de sa date (`keep`), ou la rend à la
    règle des jours d'avance."""

    def preview(self, conn: Connection, params: BaseModel) -> Preview:
        assert isinstance(params, KeepInMonth)  # noqa: S101
        e = _entry(conn, params.entry_id)
        where = (
            e.budget.month if params.keep else period.budget_month(date.fromisoformat(e.day), True)
        )
        return Preview(
            summary=f"Rentrée de {e.shown} comptée dans le budget de {where}",
            details={"entries": [e.brief], "keep": params.keep},
            fingerprint=fp("keep_in_month", e.id, e.budget.kept),
        )

    def apply(self, conn: Connection, params: BaseModel, proposal_id: str) -> dict[str, object]:
        assert isinstance(params, KeepInMonth)  # noqa: S101
        e = _entry(conn, params.entry_id)
        conn.execute(
            text(
                "INSERT INTO budget_keep (id, entry_seq, keep, created_at, actor, proposal_id) "
                "VALUES (:id, :s, :k, :at, 'proposal', :p)"
            ),
            {"id": new_id(), "s": e.seq, "k": int(params.keep), "at": now_iso(), "p": proposal_id},
        )
        return {"entry_id": e.id, "keep": params.keep, "was": e.budget.kept}


def keep_inverse(
    params: Mapping[str, object], result: Mapping[str, object]
) -> tuple[str, dict[str, object]]:
    """Repose l'état d'avant."""
    return "keep_in_month", {"entry_id": str(result["entry_id"]), "keep": bool(result["was"])}
