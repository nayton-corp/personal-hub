"""Relevé de compte SwissBorg : écritures au registre et mouvements de parts de chaque ligne.

La lecture du fichier (soldes rejoués, relevés de positions, devise de référence) est dans
`swissborg_statement` ; ce module écrit ce qu'elle rend.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import Connection, text

from hub.domains.finance.patrimoine.app import assets, crypto_moves, links, valuation
from hub.domains.finance.patrimoine.model import instruments
from hub.domains.finance.patrimoine.model.instruments import Result
from hub.domains.finance.registre.app import catalog, ledger
from hub.domains.finance.registre.app.opening import open_account
from hub.domains.finance.sources.app import ibkr_writer, manual
from hub.domains.finance.sources.app.swissborg_statement import (
    ACCOUNT,
    CREDITS,
    HEADER,
    SOURCE,
    Day,
    Move,
    Statement,
    SwissborgError,
    detect,
    instrument_of,
    parse,
)
from hub.kernel.ids import urn
from hub.kernel.money import Money, base_currency

__all__ = [
    "ACCOUNT",
    "HEADER",
    "SOURCE",
    "Day",
    "Move",
    "Statement",
    "SwissborgError",
    "apply",
    "detect",
    "parse",
]


def _legs(m: Move) -> list[tuple[str, str, str, Decimal, Decimal]]:
    """Écritures d'une ligne : (jambe, code, libellé, montant, contre-valeur), signés."""
    c, out = m.currency, []
    if m.kind == "Buy":
        out.append(("buy", "SWISSBORG/TRADE/BUY", f"Achat {c}", m.gross, m.gross_ref))
        out.append(("fee", "SWISSBORG/FEE/TRADE", f"Frais d'échange {c}", -m.fee, -m.fee_ref))
    elif m.kind == "Sell":
        out.append(("sell", "SWISSBORG/TRADE/SELL", f"Vente {c}", -m.gross, -m.gross_ref))
    elif m.kind == "Deposit":
        out.append(("main", "SWISSBORG/DEPOSIT", f"Dépôt {c}", m.gross, m.gross_ref))
        out.append(("fee", "SWISSBORG/FEE/DEPOSIT", f"Frais de dépôt {c}", -m.fee, -m.fee_ref))
    elif m.kind == "Payouts":
        out.append(("main", "SWISSBORG/INCOME/YIELD", f"Rendement {c}", m.gross, m.gross_ref))
        out.append(("fee", "SWISSBORG/FEE/YIELD", f"Frais sur rendement {c}", -m.fee, -m.fee_ref))
    elif m.kind == "Fee Adjustment":
        out.append(("main", "SWISSBORG/FEE/REFUND", f"Remise de frais {c}", m.net, m.net_ref))
    elif m.gross > 0:  # retrait, frais pris sur le brut
        out.append(("main", "SWISSBORG/WITHDRAWAL", f"Retrait {c}", -m.net, -m.net_ref))
        out.append(("fee", "SWISSBORG/FEE/WITHDRAWAL", f"Frais de retrait {c}", -m.fee, -m.fee_ref))
    else:  # frais périodique : net négatif
        out.append(("main", "SWISSBORG/FEE/PERIODIC", f"Frais périodiques {c}", m.net, m.net_ref))
    return out


def _delta_ref(m: Move) -> Decimal:
    if m.kind in CREDITS or m.gross == 0:
        return m.net_ref
    return -m.gross_ref


class _Values:
    """Montant d'une ligne en devise de base : la devise elle-même, sinon sa contre-valeur dans
    la devise de référence du relevé, au change du jour (celui du relevé, sinon le dernier
    connu)."""

    def __init__(self, conn: Connection, ref: str) -> None:
        self.ref = ref
        self.fx = valuation.FxTable(conn, [ref])

    def of(self, m: Move, amount: Decimal, value: Decimal) -> int | None:
        if m.currency == self.fx.base:
            return Money.from_decimal(amount, self.fx.base).minor
        if self.ref == self.fx.base:
            return Money.from_decimal(value, self.fx.base).minor
        return self.fx.convert(value, self.ref, m.day)


def _day_before(on: str) -> str:
    return (date.fromisoformat(on) - timedelta(days=1)).isoformat()


def apply(
    conn: Connection, import_id: str, doc: Statement, indexes: set[int] | None
) -> list[tuple[int, Result]]:
    days = [(i, d) for i, d in enumerate(doc.days) if indexes is None or i in indexes]
    if base_currency() == "CHF":
        for _i, d in days:
            if d.ref_chf is not None:
                assets.add_fx(conn, d.snapshot.on_date, doc.ref, "CHF", d.ref_chf, SOURCE)
    account = catalog.account_by_ref(conn, ACCOUNT)
    if (
        account is not None
        and days
        and not conn.execute(
            text("SELECT 1 FROM entries WHERE account_id = :a LIMIT 1"), {"a": account.id}
        ).first()
    ):
        open_account(
            conn, account.id, _day_before(days[0][1].snapshot.on_date), 0, account.currency
        )
    values = _Values(conn, doc.ref)
    writer = ibkr_writer.Writer(conn, import_id, ACCOUNT, Result(), namespace=SOURCE)
    out = []
    for i, d in days:
        result = manual.apply_snapshot(conn, import_id, d.snapshot, SOURCE)
        if account is not None and result.status == "applied":
            writer.result = result
            for m in d.moves:
                _write_move(conn, import_id, writer, account, values, m)
        out.append((i, result))
    for account_id, count in sorted(writer.touched.items()):
        ledger.append_event(
            conn,
            "entries.appended",
            urn("finance", "account", account_id),
            {"import_id": import_id, "count": count},
        )
    return out


def _write_move(
    conn: Connection,
    import_id: str,
    writer: ibkr_writer.Writer,
    account: catalog.Account,
    values: _Values,
    m: Move,
) -> None:
    """Les écritures de la ligne (montant en devise de base, quantité en libellé) et son
    mouvement de parts dans `trades`, qui donne le prix de revient."""
    legs = [
        (leg, code, label, q, ref, values.of(m, q, ref)) for leg, code, label, q, ref in _legs(m)
    ]
    cost = values.of(m, m.delta, _delta_ref(m))
    peer = None
    if m.kind in ("Deposit", "Withdrawal") and not instruments.known_currency(m.currency):
        # l'autre côté sur un autre de mes comptes (Binance, Ledger) : sa valeur
        leg, code, label, q, ref, _v = legs[0]
        peer = links.counterpart(conn, ACCOUNT, m.currency, m.day, q)
        if peer:
            legs[0] = (leg, code, label, q, ref, -peer[1])
            if cost is not None and all(v is not None for *_x, v in legs):
                cost = sum(int(v or 0) for *_x, v in legs)
    if cost is None or any(v is None for *_x, v in legs):
        writer.result.review("missing_fx")
        return
    for leg, code, label, qty, ref, amount in legs:
        if amount:
            seq = writer.entry(
                account,
                f"{m.key}|{leg}",
                m.day,
                amount,
                code,
                label,
                counterparty="SwissBorg",
                remittance=f"{instruments.qty_text(qty)} {m.currency}",
            )
            if seq is None:
                continue
            # la jambe (le net d'un retrait : ce qui arrive sur le portefeuille), pour l'apparier
            # à son arrivée sur un autre compte
            crypto_moves.record(
                conn,
                seq,
                code,
                m.currency,
                qty,
                usd=str(ref) if values.ref == "USD" else None,
                created_at=writer.created,
            )
            if peer and leg == "main":
                crypto_moves.link(
                    conn,
                    seq,
                    "transfer",
                    peer[0],
                    peer[2],
                    actor="import",
                    created_at=writer.created,
                )
    if m.delta == 0:
        return
    key, _kind, _name = instrument_of(m.currency)
    trade_key = ledger.dedup_hash(f"{SOURCE}|{m.key}|trade")
    if conn.execute(text("SELECT 1 FROM trades WHERE dedup_key = :k"), {"k": trade_key}).first():
        return
    ledger.append(
        conn,
        "trades",
        {
            "account_id": account.id,
            "trade_date": m.day,
            "isin": key,
            "quantity": instruments.qty_text(m.delta),
            "amount_minor": cost,
            "currency": account.currency,
            "dedup_key": trade_key,
            "import_id": import_id,
            "created_at": writer.created,
        },
    )
