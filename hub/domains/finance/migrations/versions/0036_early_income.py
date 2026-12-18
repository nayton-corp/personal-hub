"""finance.db : l'argent reçu juste avant le début du mois budgétaire compte au mois suivant.

`budget_early_rules` : le nombre de jours avant le début d'un mois budgétaire où un salaire (la
catégorie `salaire`) ou une rentrée classée dans une charge fixe (une colocataire qui rembourse
le loyer) compte déjà pour ce mois-là : le salaire de décembre versé le 20 paie le mois qui
commence le 25. Un réglage posé par une proposition (`set_early_days`), en ajout seul : la
dernière ligne l'emporte. 0 le coupe, 15 au plus. Une instance dont le mois budgétaire commence
déjà le jour de la paie (une règle autre que le 1er) part de 10 jours ; les autres de 0 : avec
des mois civils, un salaire du 25 paie le mois où il arrive, rien ne doit changer pour elles.

Revision ID: 0036_early_income
Revises: 0035_own_savings
Create Date: 2026-12-18
"""

from __future__ import annotations

from alembic import op

revision = "0036_early_income"
down_revision = "0035_own_savings"
branch_labels = None
depends_on = None

STATEMENTS = [
    """
    CREATE TABLE budget_early_rules (
      id          TEXT PRIMARY KEY,                    -- ULID
      days        INTEGER NOT NULL CHECK (days BETWEEN 0 AND 15),
      created_at  TEXT NOT NULL,
      actor       TEXT NOT NULL,
      proposal_id TEXT
    )
    """,
    "INSERT INTO budget_early_rules (id, days, created_at, actor) "
    "SELECT 'default-early-days', CASE WHEN EXISTS (SELECT 1 FROM budget_period_rules "
    "WHERE start_day != 1) THEN 10 ELSE 0 END, strftime('%Y-%m-%dT%H:%M:%fZ', 'now'), "
    "'migration'",
]


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    raise NotImplementedError("pas de retour arrière : restaurer la sauvegarde")
