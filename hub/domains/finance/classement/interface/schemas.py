"""Formes de sortie des routes du classement et du budget (audit M10) ; règles :
registre/interface/schemas.py. Les états d'une ligne ou d'une période sont des mots du serveur
(`classement/model/pace.py`), jamais recalculés par l'app."""

from __future__ import annotations

from pydantic import ConfigDict, Field

from hub.domains.finance.registre.interface.schemas import MoneyOut, Out


class MissingFxOut(Out):
    currency: str
    on_date: str
    count: int


class CategoryTotalOut(Out):
    category: str
    group: str
    count: int
    total: MoneyOut


class SummaryOut(Out):
    month: str
    currency: str
    income: MoneyOut
    expenses: MoneyOut
    savings: MoneyOut
    transfers: MoneyOut
    uncategorized: MoneyOut
    by_group: dict[str, MoneyOut]
    by_category: list[CategoryTotalOut]
    missing_fx: list[MissingFxOut]


class YearlyOut(Out):
    model_config = ConfigDict(extra="allow", populate_by_name=True)

    from_: str | None = Field(default=None, alias="from")
    target: MoneyOut | None  # suivie à l'année sans cible en vigueur ce mois-là
    spent: MoneyOut
    ratio: str | None
    pace: str | None = None  # part écoulée de l'année
    set_aside: MoneyOut | None = None  # à mettre de côté par mois d'ici décembre


class BudgetLineOut(Out):
    category: str
    name: str
    group: str
    count: int
    spent: MoneyOut
    target: MoneyOut | None
    ratio: str | None
    over: bool
    rest: MoneyOut | None = None
    projected: MoneyOut | None = None
    state: str | None = None
    yearly: YearlyOut | None = None
    paid_on: str | None = None  # charge fixe : son dernier paiement de la période
    expected_on: str | None = None  # charge fixe du mois en cours : le jour habituel


class BudgetStateOut(Out):
    kind: str
    over_by: MoneyOut | None


class SavingsLineOut(Out):
    category: str
    name: str
    target: MoneyOut  # cible de la période
    done: MoneyOut  # versé pendant la période


class OffBudgetOut(Out):
    category: str
    name: str
    net: MoneyOut  # envoyé − reçu sur la période ; positif : plus envoyé que reçu
    count: int


class PlanOut(Out):
    """Le plan du mois (refonte du budget, lot A, plan.py)."""

    income: MoneyOut | None  # revenus attendus ; None sans saisie ni historique
    income_source: str | None  # set (saisis) | average (moyenne des 3 mois d'avant)
    savings: MoneyOut  # épargne visée
    targets: MoneyOut  # cibles des dépenses, douzième des cibles annuelles compris
    pending: MoneyOut  # charges fixes du mois encore attendues
    provisions: MoneyOut  # douzième des cibles annuelles, mis de côté
    unassigned: MoneyOut | None  # revenus − épargne − cibles ; négatif : le plan dépasse
    savings_lines: list[SavingsLineOut]


class SpendableOut(Out):
    """Le reste à dépenser réel du mois en cours (spendable.py) : soldes des comptes de dépense
    moins ce qui doit encore en sortir."""

    balance: MoneyOut  # solde des comptes de dépense, en devise de base
    pending: MoneyOut  # charges fixes du mois encore attendues
    savings_left: MoneyOut  # épargne visée pas encore versée
    ahead: MoneyOut  # reçu en avance : sur le compte, mais compté pour le mois suivant
    ahead_for: str  # le mois budgétaire suivant, pour qui cet argent compte
    rest: MoneyOut  # solde − attendu − épargne à verser − reçu en avance
    per_day: MoneyOut | None  # reste ÷ jours restants, aujourd'hui compris ; rien si négatif
    accounts: int  # nombre de comptes de dépense
    as_of: str | None  # la plus ancienne des dernières données de ces comptes
    missing_fx: list[str]  # devises laissées de côté faute de cours


class CategorySpentOut(Out):
    category: str
    spent: MoneyOut


class BudgetOut(Out):
    month: str
    period: str
    months: list[str]
    start: str
    end: str
    current: bool
    days_left: int
    currency: str
    income: MoneyOut
    expenses: MoneyOut
    budgeted_expenses: MoneyOut
    budget: MoneyOut | None
    rest_to_live: MoneyOut | None
    projection: MoneyOut | None
    expected: str | None
    pace: str | None
    over_count: int
    state: BudgetStateOut
    lines: list[BudgetLineOut]
    missing_fx: list[MissingFxOut]
    off_budget: list[OffBudgetOut]  # catégories hors budget, en net
    plan: PlanOut
    spendable: SpendableOut | None  # le reste à dépenser réel, mois en cours seulement
    daily: list[int]  # dépensé cumulé à la fin de chaque jour, en unités mineures
    prev_daily: list[int]  # la même courbe pour le mois d'avant, entier
    year_spent: list[CategorySpentOut]  # dépensé sur 12 mois par catégorie (mois, app seule)


class UpcomingItemOut(Out):
    kind: str  # fixed (les abonnements repérés restent dans /recurring)
    category: str | None
    name: str  # la catégorie
    on: str  # payée le, ou attendue le
    amount: MoneyOut
    status: str  # paid | due | late (pas vue 3 jours après le jour habituel)
    suggested_target: MoneyOut | None  # fixe sans cible : son habitude, arrondie
    via: str | None = None  # abonnements repérés rangés dans la catégorie, qui la datent


class UpcomingOut(Out):
    month: str
    currency: str
    count: int
    paid_count: int
    due_total: MoneyOut  # ce qui reste à payer ce mois
    late_count: int
    items: list[UpcomingItemOut]  # vide pour la portée aggregates


class BudgetTotalsOut(Out):
    month: str
    period: str
    months: list[str]
    start: str
    end: str
    currency: str
    income: MoneyOut
    expenses: MoneyOut
    fixed: MoneyOut
    variable: MoneyOut
    savings: MoneyOut
    invested: MoneyOut
    budget: MoneyOut | None
    budget_used: str | None
    rate: str | None


class MonthTotalsOut(Out):
    month: str
    income: MoneyOut
    expenses: MoneyOut
    fixed: MoneyOut
    variable: MoneyOut
    savings: MoneyOut
    invested: MoneyOut
    rate: str | None
    budget: MoneyOut | None = None  # le budget du mois (hors catégories suivies à l'année)
    budgeted_expenses: MoneyOut | None = None  # ce qui en a été dépensé
    over: MoneyOut | None = None  # le dépassement, 0 sinon


class BudgetMonthsOut(Out):
    currency: str
    series: list[MonthTotalsOut]


class FlowItemOut(Out):
    category: str
    name: str
    count: int
    total: MoneyOut


class FlowGroupOut(Out):
    group: str
    total: MoneyOut
    items: list[FlowItemOut]


class FlowsOut(Out):
    month: str
    period: str
    months: list[str]
    currency: str
    income: MoneyOut
    sources: list[FlowItemOut]
    groups: list[FlowGroupOut]
    remainder: MoneyOut


class WidgetDueOut(Out):
    """Une charge fixe du mois pour le widget : payée ou pas, quand, et combien."""

    category: str
    name: str  # la catégorie
    on: str  # payée le, ou attendue le
    status: str  # paid | due | late
    amount: MoneyOut  # sa cible, sinon ce qu'elle coûte d'habitude


class WidgetBudgetOut(BudgetOut):
    """Le budget tel que l'écran Budget le montre, pour l'app et le widget du tailnet : les
    catégories une à une. Un jeton d'agrégats n'a que les totaux (`fixed` et `icons` vides)."""

    fixed: list[WidgetDueOut]  # les charges fixes, payées ou attendues
    icons: dict[str, str]  # catégorie → « icône:teinte » choisie ou du pack (sinon : au widget)
    flows: FlowsOut  # revenus → fixe, variable, épargne → catégories


class TrendPointOut(Out):
    month: str
    count: int
    total: MoneyOut


class TrendOut(Out):
    category: str | None
    series: list[TrendPointOut]


class ReviewSampleOut(Out):
    id: str
    account_id: str
    booking_date: str
    amount: MoneyOut
    label: str | None
    remittance: str | None


class ReviewGroupOut(Out):
    key: str
    counterparty: str
    direction: str
    count: int
    total: MoneyOut
    min: MoneyOut
    max: MoneyOut
    first_date: str
    last_date: str
    accounts: list[str]
    bank_tx_codes: list[str]
    labels: list[str]
    remittances: list[str]
    history: list[str]
    guess: str | None
    entry_ids: list[str]
    samples: list[ReviewSampleOut]


class TodoOut(Out):
    to_categorize: int
    today: str


class ReviewOut(Out):
    groups: list[ReviewGroupOut]


class PackOut(Out):
    name: str
    label: str
    description: str
    country: str | None
    version: int
    installed: int | None
    rules: int


class RulePacksOut(Out):
    items: list[PackOut]
    suggested: list[str]
    active_rules: int


class RecurringByCategoryOut(Out):
    category: str
    monthly: MoneyOut


class RecurringItemOut(Out):
    label: str
    category: str | None
    category_name: str | None
    cadence: str
    amount: MoneyOut
    last_amount: MoneyOut
    monthly: MoneyOut
    occurrences: int
    last_date: str
    next_date: str
    active: bool
    account: str | None
    last_entry_id: str | None
    key: str  # pour le corriger (set_recurring)
    found_label: str  # le nom repéré, avant un renommage


class RecurringRemovedOut(Out):
    key: str
    label: str
    cadence: str
    amount: MoneyOut


class RecurringOut(Out):
    as_of: str
    count: int
    due_30d: int
    monthly_total: list[MoneyOut]
    by_category: list[RecurringByCategoryOut]
    items: list[RecurringItemOut] | None = None
    removed: list[RecurringRemovedOut] | None = None  # retirés à la main, à remettre
