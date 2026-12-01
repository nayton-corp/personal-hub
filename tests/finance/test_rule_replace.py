"""« Toujours classer X ainsi » vers une autre catégorie : la nouvelle règle remplace l'ancienne
règle de l'utilisateur au même motif. Sans cela, à priorité égale, l'ancienne gagnait (identifiant
plus ancien) et l'écriture restait dans son ancienne catégorie."""

from __future__ import annotations

from hub.core.context import HubContext
from hub.domains.finance.classement.app import rules
from hub.domains.finance.domain import FinanceDomain
from tests.factories.camt import Tx
from tests.finance.conftest import ready_account
from tests.finance.test_double_sas import (  # noqa: F401  (fixtures)
    D,
    accept,
    create,
    ctx,
    current,
    entry_id,
    fin,
    load,
)

ALWAYS = {"pattern": "zorglub", "direction": "debit", "priority": 4}


def active(fin: FinanceDomain) -> dict[str, str]:
    with fin.engine().connect() as conn:
        return {
            r.id: r.category_id
            for r in rules.list_rules(conn, active_only=True)
            if r.id.startswith("user-")
        }


def test_always_again_replaces_the_previous_choice(ctx: HubContext, fin: FinanceDomain) -> None:
    ready_account(fin)
    load(fin, [Tx("10.00", True, D, counterparty="Zorglub Fictif")])
    first = accept(ctx, create(ctx, "create_rule", {**ALWAYS, "category_id": "abonnements"}))
    assert first.result is not None
    assert current(fin, "Zorglub Fictif") == ("abonnements", "rule")

    p = create(ctx, "create_rule", {**ALWAYS, "category_id": "logement", "replace": True})
    assert p.preview["details"]["count"] == 1
    assert p.preview["details"]["replaces"] == [
        {"rule_id": first.result["rule_id"], "category_id": "abonnements"}
    ]
    assert "remplace la règle vers Abonnements" in p.preview["summary"]
    out = accept(ctx, p)
    assert out.result is not None
    assert out.result["changed"] == 1
    assert out.result["replaced"] == [first.result["rule_id"]]
    assert current(fin, "Zorglub Fictif") == ("logement", "rule")
    assert active(fin) == {out.result["rule_id"]: "logement"}


def test_without_replace_the_older_rule_keeps_winning(ctx: HubContext, fin: FinanceDomain) -> None:
    """Le comportement d'avant, gardé pour l'assistant et les règles créées une à une."""
    ready_account(fin)
    load(fin, [Tx("10.00", True, D, counterparty="Zorglub Fictif")])
    accept(ctx, create(ctx, "create_rule", {**ALWAYS, "category_id": "abonnements"}))
    p = create(ctx, "create_rule", {**ALWAYS, "category_id": "logement"})
    assert p.preview["details"]["count"] == 0
    assert p.preview["details"]["replaces"] == []
    accept(ctx, p)
    assert current(fin, "Zorglub Fictif") == ("abonnements", "rule")
    assert len(active(fin)) == 2


def test_replace_keeps_other_motifs_accounts_and_packs(ctx: HubContext, fin: FinanceDomain) -> None:
    acc = ready_account(fin)
    load(fin, [Tx("10.00", True, D, counterparty="Zorglub Fictif")])
    other = {**ALWAYS, "pattern": "bidule", "category_id": "abonnements"}
    accept(ctx, create(ctx, "create_rule", other))
    one_account = {**ALWAYS, "category_id": "abonnements", "account_id": acc.id}
    accept(ctx, create(ctx, "create_rule", one_account))
    p = create(ctx, "create_rule", {**ALWAYS, "category_id": "logement", "replace": True})
    assert p.preview["details"]["replaces"] == []
    accept(ctx, p)
    assert sorted(active(fin).values()) == ["abonnements", "abonnements", "logement"]


def test_replace_never_takes_a_human_decision(ctx: HubContext, fin: FinanceDomain) -> None:
    ready_account(fin)
    load(fin, [Tx("10.00", True, D, counterparty="Zorglub Fictif")])
    accept(ctx, create(ctx, "create_rule", {**ALWAYS, "category_id": "abonnements"}))
    eid = entry_id(fin, "Zorglub Fictif")
    accept(ctx, create(ctx, "recategorize", {"entry_id": eid, "category_id": "cadeaux"}))
    out = accept(
        ctx, create(ctx, "create_rule", {**ALWAYS, "category_id": "logement", "replace": True})
    )
    assert out.result is not None
    assert out.result["changed"] == 0
    assert current(fin, "Zorglub Fictif") == ("cadeaux", "user")
