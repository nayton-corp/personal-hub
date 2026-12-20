"""finance.db : une rentrée reçue en avance peut rester dans son mois.

La règle des jours d'avance (0036) fait compter un salaire, un remboursement ou une rentrée sur
une charge fixe pour le mois budgétaire qui va commencer. `budget_keep` garde une écriture dans
le mois de sa date quand elle couvre des frais du mois en cours : posée par une proposition
(`keep_in_month`), en ajout seul, la dernière ligne d'une écriture l'emporte (`keep` 0 la rend à
la règle). `v_budget_kept` : les écritures gardées dans leur mois.

Revision ID: 0037_budget_keep
Revises: 0036_early_income
Create Date: 2026-12-20
"""

from __future__ import annotations

from alembic import op

revision = "0037_budget_keep"
down_revision = "0036_early_income"
branch_labels = None
depends_on = None

STATEMENTS = [
    """
    CREATE TABLE budget_keep (
      id          TEXT PRIMARY KEY,                    -- ULID
      entry_seq   INTEGER NOT NULL REFERENCES entries(seq),
      keep        INTEGER NOT NULL CHECK (keep IN (0, 1)),
      created_at  TEXT NOT NULL,
      actor       TEXT NOT NULL,
      proposal_id TEXT
    )
    """,
    "CREATE INDEX budget_keep_entry ON budget_keep (entry_seq, created_at, id)",
    "CREATE VIEW v_budget_kept AS SELECT k.entry_seq FROM budget_keep k WHERE k.keep = 1 "
    "AND k.id = (SELECT k2.id FROM budget_keep k2 WHERE k2.entry_seq = k.entry_seq "
    "ORDER BY k2.created_at DESC, k2.id DESC LIMIT 1)",
]


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    raise NotImplementedError("pas de retour arrière : restaurer la sauvegarde")
