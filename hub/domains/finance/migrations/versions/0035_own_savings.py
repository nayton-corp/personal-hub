"""finance.db : l'argent mis de côté sur ses propres comptes compte en épargne au budget.

Un virement entre mes comptes (`transfer-own`) reste neutre partout (patrimoine, journal). Pour
le budget seulement, `v_budget_allocation` le range dans la catégorie d'épargne `epargne-comptes`
quand il va d'un compte à l'objectif « courant » ou « projets » vers un compte à l'objectif
d'épargne (réserve, long terme, retraite), ou l'inverse : versé vers ce compte, il compte en
épargne ; repris depuis lui, il la diminue. Seul le côté du compte qui n'est pas d'épargne est
rangé : le côté qui reçoit reste neutre, les deux ne s'annulent donc pas. Une catégorie posée à
la main ou par une règle sur le virement garde la priorité (elle n'est pas `transfer-own`).
L'objectif d'un compte qui n'en a pas reçu se déduit comme `account_list.default_goal`.

Revision ID: 0035_own_savings
Revises: 0034_recurring_choices
Create Date: 2026-12-15
"""

from __future__ import annotations

from alembic import op

revision = "0035_own_savings"
down_revision = "0034_recurring_choices"
branch_labels = None
depends_on = None


# l'objectif d'un compte, déduit comme account_list.default_goal quand il n'en a pas reçu
_GOAL = (
    "coalesce(X.goal, CASE WHEN X.kind = 'pension' THEN 'retirement' "
    "WHEN X.kind IN ('securities', 'crypto') THEN 'long_term' "
    "WHEN X.budget_account = 1 THEN 'current' ELSE 'safety' END)"
)
_SAVINGS = "('safety', 'long_term', 'retirement')"
# l'autre côté du virement (`OTHER`) est sur un compte d'épargne, celui-ci non ; une requête par
# sens pour que chacune passe par l'index de transfer_links
_SIDE = (
    "EXISTS (SELECT 1 FROM transfer_links t JOIN entries o ON o.seq = t.OTHER "
    "JOIN accounts a ON a.id = v.account_id JOIN accounts b ON b.id = o.account_id "
    "WHERE t.SELF = v.entry_seq AND GOAL_B IN SAVINGS AND GOAL_A NOT IN SAVINGS)".replace(
        "GOAL_B", _GOAL.replace("X.", "b.")
    )
    .replace("GOAL_A", _GOAL.replace("X.", "a."))
    .replace("SAVINGS", _SAVINGS)
)
_OWN_SAVINGS = (
    _SIDE.replace("SELF", "debit_seq").replace("OTHER", "credit_seq")
    + " OR "
    + _SIDE.replace("SELF", "credit_seq").replace("OTHER", "debit_seq")
)

STATEMENTS = [
    "INSERT OR IGNORE INTO categories (id, name, grp) "
    "VALUES ('epargne-comptes', 'Épargne sur mes comptes', 'savings')",
    "CREATE VIEW v_budget_allocation AS "
    "SELECT v.entry_seq, v.booking_date, v.account_id, v.currency, "
    "CASE WHEN v.category_id = 'transfer-own' AND (OWN) THEN 'epargne-comptes' "
    "ELSE v.category_id END AS category_id, v.amount_minor "
    "FROM v_entry_allocation v".replace("OWN", _OWN_SAVINGS),
]


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    raise NotImplementedError("pas de retour arrière : restaurer la sauvegarde")
