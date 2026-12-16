"""La route du widget d'écran d'accueil : sans jeton pour un login Tailscale choisi, nulle part
ailleurs que sur `/widget/`, et jamais plus que des totaux."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from hub.api.app import create_app
from hub.core import tokens
from hub.core.context import HubContext
from hub.core.registry import Registry
from hub.domains.finance.domain import FinanceDomain
from hub.platform.settings import Auth
from tests.finance.conftest import finance_settings

ME = {"Tailscale-User-Login": "Moi@Exemple.ch"}
PATH = "/api/finance/widget/budget"


def _hub(tmp_path: Path, logins: str = "") -> HubContext:
    settings = finance_settings(tmp_path).model_copy(update={"auth": Auth(widget_logins=logins)})
    hub = HubContext.build(settings, Registry([FinanceDomain(settings)]))
    hub.migrate_all()
    return hub


@pytest.fixture
def ctx(tmp_path: Path) -> Iterator[HubContext]:
    hub = _hub(tmp_path, "autre@exemple.org, moi@exemple.ch")
    yield hub
    hub.dispose()


@pytest.fixture
def client(ctx: HubContext) -> Iterator[TestClient]:
    with TestClient(create_app(ctx), base_url="https://hub.example.ts.net") as c:
        yield c


def test_a_chosen_tailnet_login_reads_the_budget_without_a_token(client: TestClient) -> None:
    r = client.get(PATH, headers=ME)
    assert r.status_code == 200
    b = r.json()
    assert b["current"] is True
    assert b["period"] == "m"
    assert {"spendable", "days_left", "daily", "prev_daily", "lines", "state"} <= b.keys()


def test_nobody_else_reads_it(client: TestClient) -> None:
    assert client.get(PATH).status_code == 401
    assert (
        client.get(PATH, headers={"Tailscale-User-Login": "inconnu@exemple.ch"}).status_code == 401
    )
    assert client.get(PATH, headers={"Tailscale-User-Login": ""}).status_code == 401


def test_the_tailnet_login_opens_nothing_but_widget_routes(client: TestClient) -> None:
    for path in ("/api/finance/budget", "/api/finance/entries", "/api/finance/accounts"):
        assert client.get(path, headers=ME).status_code == 401, path
    assert client.get("/api/domains", headers=ME).status_code == 401
    # un chemin qui contient « /widget/ » ailleurs n'ouvre rien non plus : aucune portée ne suit
    assert client.get("/api/finance/budget?x=/widget/", headers=ME).status_code == 401


def test_off_by_default(tmp_path: Path) -> None:
    hub = _hub(tmp_path)
    try:
        with TestClient(create_app(hub), base_url="https://hub.example.ts.net") as c:
            assert c.get(PATH, headers=ME).status_code == 401
    finally:
        hub.dispose()


def test_an_aggregates_token_reads_it_too_and_a_collector_does_not(
    client: TestClient, ctx: HubContext
) -> None:
    def bearer(scope: str) -> dict[str, str]:
        with ctx.core.engine.begin() as conn:
            _info, secret = tokens.create(conn, scope, [scope], "system:test", days=30)
        return {"Authorization": f"Bearer {secret}"}

    assert client.get(PATH, headers=bearer("aggregates")).status_code == 200
    assert client.get(PATH, headers=bearer("core:collector")).status_code == 403
    # un jeton faux reste refusé, même avec l'en-tête du tailnet
    bad = {"Authorization": "Bearer hub_faux", **ME}
    assert client.get(PATH, headers=bad).status_code == 401


def test_no_token_can_be_given_the_widget_scope() -> None:
    with pytest.raises(tokens.ScopeError):
        tokens.expand_scopes(["finance:widget"])


# --- les charges fixes une à une : pour le widget du tailnet, pas pour un jeton d'agrégats

from tests.finance import test_app_reads as seeded  # noqa: E402

year_ctx = seeded.ctx
fin = seeded.fin
year = seeded.year


def test_the_widget_reads_the_budget_as_the_app_shows_it_and_a_token_only_totals(
    year_ctx: HubContext, year: FinanceDomain
) -> None:
    object.__setattr__(year_ctx.settings.auth, "widget_logins", "moi@exemple.ch")
    with TestClient(create_app(year_ctx), base_url="https://hub.example.ts.net") as c:
        b = c.get(PATH, headers=ME).json()
        rent = next(d for d in b["fixed"] if d["category"] == "logement")
        assert rent["status"] in {"paid", "due", "late"}
        assert rent["on"][:7] == b["month"]
        # pas d'abonnement sur une charge : la catégorie, la date, l'état et le montant
        assert set(rent) == {"category", "name", "on", "status", "amount"}
        assert rent["amount"]["minor"] == 150_000
        # comme l'écran Budget : une charge sans cible et pas payée ce mois n'y est pas
        with year.engine().connect() as conn:
            goal = {str(r[0]) for r in conn.exec_driver_sql("SELECT category_id FROM budgets")}
        assert all(d["status"] == "paid" or d["category"] in goal for d in b["fixed"])
        # les catégories une à une, comme l'écran Budget : aucune fondue dans « Autres »
        assert "autres" not in {line["category"] for line in b["lines"]}
        assert {g["group"] for g in b["flows"]["groups"]} >= {"fixed", "variable"}
        assert isinstance(b["icons"], dict)
        with year_ctx.core.engine.begin() as conn:
            _info, secret = tokens.create(conn, "agg", ["aggregates"], "system:test", days=30)
        with year.engine().begin() as conn:
            conn.exec_driver_sql("UPDATE categories SET icon = 'home:2' WHERE id = 'logement'")
        assert c.get(PATH, headers=ME).json()["icons"]["logement"] == "home:2"
        agg = c.get(PATH, headers={"Authorization": f"Bearer {secret}"})
        assert agg.status_code == 200
        assert (agg.json()["fixed"], agg.json()["icons"]) == ([], {})
        assert agg.json()["flows"]["month"] == b["month"]
