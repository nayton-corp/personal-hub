"""Budget : l'argent versé sur un de mes comptes d'épargne compte en épargne (migration 0035)."""

from sqlalchemy import text

from hub.domains.finance.classement.app.totals import Totals, period_report
from hub.domains.finance.domain import FinanceDomain
from hub.platform.db import begin_immediate
from tests.factories.camt import IBAN, IBAN_2
from tests.finance.conftest import add_account, rows, without_seed_rules
from tests.finance.test_wealth import _entry

POCKET_IBAN = "CH1304835012345678007"  # troisième compte fictif


def test_money_put_on_a_savings_account_counts_as_savings(finance: FinanceDomain) -> None:
    without_seed_rules(finance)
    current = add_account(finance, budget_account=True)
    savings = add_account(finance, iban=IBAN_2, budget_account=True)
    trip = add_account(finance, iban=POCKET_IBAN, budget_account=True)
    with begin_immediate(finance.engine()) as conn:
        conn.execute(text("UPDATE accounts SET goal = 'safety' WHERE id = :i"), {"i": savings.id})
        conn.execute(text("UPDATE accounts SET goal = 'projects' WHERE id = :i"), {"i": trip.id})
        # versé sur l'épargne, puis en partie repris
        _entry(conn, current, "2026-10-02", -50_000, iban=IBAN_2)
        _entry(conn, savings, "2026-10-02", 50_000, iban=IBAN)
        _entry(conn, savings, "2026-10-20", -10_000, iban=IBAN)
        _entry(conn, current, "2026-10-20", 10_000, iban=IBAN_2)
        # versé sur une poche de projet : un déplacement, compté quand on dépense
        _entry(conn, current, "2026-10-05", -20_000, iban=POCKET_IBAN)
        _entry(conn, trip, "2026-10-05", 20_000, iban=IBAN)
    finance.refresh_derived()
    assert rows(finance, "SELECT count(*) FROM transfer_links") == [(3,)]
    with finance.engine().connect() as conn:
        lines = period_report(conn, "2026-10-01", "2026-11-01").lines
        # partout ailleurs, un virement entre mes comptes reste neutre
        own = conn.execute(
            text("SELECT count(*) FROM v_entry_allocation WHERE category_id = 'transfer-own'")
        ).scalar_one()
    assert own == 6
    saved = [x for x in lines if x.category == "epargne-comptes"]
    # seul le côté du compte courant compte : versé 500, repris 100
    assert [(x.group, x.minor, x.count) for x in saved] == [("savings", -40_000, 2)]
    assert Totals.of(lines).invested == 40_000
