"""Relevé de compte SwissBorg (« Account statement », .xlsx) : l'historique des soldes par actif.

SwissBorg n'a pas d'API publique. Son export (Profil → Documents → Relevé de compte, format
Excel, toute la période) liste chaque mouvement : achat, vente, dépôt, retrait, rendement,
avec sa contre-valeur dans la devise de référence du profil (USD, CHF, EUR… : celle que
nomment les en-têtes « Gross amount (XXX) »). Le fichier se relit depuis le premier mouvement :
les soldes s'additionnent, puis chaque jour où un solde bouge devient un relevé complet des
positions du compte `crypto:swissborg`, comme le CSV de positions (`manual`). Le cours de chaque
actif ce jour-là est celui des mouvements du fichier (contre-valeur ÷ quantité), dans la devise
de référence ; quand elle n'est pas le franc, son change en francs vient des mouvements en
francs. Un franc (ou un euro) en attente est une position `SYM:CHF`.

Sens des montants : achat, dépôt, rendement et remise de frais créditent le net ; vente et
retrait débitent le brut (les frais d'un retrait sont pris dessus) ; un frais périodique est un
retrait de brut nul et de net négatif, qui débite ce net.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal, InvalidOperation, localcontext

from hub.domains.finance.patrimoine.model import instruments
from hub.domains.finance.patrimoine.model.instruments import AssetError, DocumentError
from hub.domains.finance.sources.app import manual
from hub.domains.finance.sources.infra import xlsx
from hub.kernel.money import DECIMAL_CONTEXT

SOURCE = "swissborg"
ACCOUNT = "crypto:swissborg"
HEADER = (
    "Local time",
    "Time in UTC",
    "Type",
    "Currency",
    "Gross amount",
    "Gross amount (USD)",
    "Fee",
    "Fee (USD)",
    "Net amount",
    "Net amount (USD)",
    "Note",
)
_REF = re.compile(r"[A-Z]{3}")
CREDITS = frozenset({"Buy", "Deposit", "Payouts", "Fee Adjustment"})
DEBITS = frozenset({"Sell", "Withdrawal"})
HEADER_SEARCH = 40  # lignes d'en-tête du relevé (nom, adresse, période) avant le tableau
QUANTUM = Decimal("1e-12")


class SwissborgError(DocumentError):
    pass


@dataclass(frozen=True)
class Move:
    day: str
    utc: str
    kind: str
    currency: str
    gross: Decimal
    gross_ref: Decimal
    fee: Decimal
    fee_ref: Decimal
    net: Decimal
    net_ref: Decimal
    key: str = ""  # identifiant stable de la ligne : écritures sans doublon d'un relevé à l'autre

    @property
    def delta(self) -> Decimal:
        if self.kind in CREDITS:
            return self.net
        # frais périodique : brut nul, net négatif (les frais) ; retrait : frais pris sur le brut
        return -self.gross + min(self.net, Decimal(0))


@dataclass(frozen=True)
class Day:
    snapshot: manual.Snapshot
    ref_chf: Decimal | None  # 1 unité de la devise de référence en CHF (mouvements en francs)
    moves: tuple[Move, ...] = ()


@dataclass(frozen=True)
class Statement:
    days: list[Day]
    ref: str = "USD"  # devise des contre-valeurs du relevé (en-têtes « … (XXX) »)

    @property
    def on_date(self) -> str:
        return self.days[0].snapshot.on_date if self.days else ""

    def rows(self) -> list[tuple[int, str | None, str | None]]:
        return [(i, None, d.snapshot.on_date) for i, d in enumerate(self.days)]


def _header(row: list[str]) -> str | None:
    """La devise de référence si la ligne est l'en-tête du tableau (même devise aux trois
    colonnes de contre-valeur), sinon None."""
    cells = tuple(row[: len(HEADER)])
    if len(cells) != len(HEADER):
        return None
    ref = cells[5][len("Gross amount (") : -1] if cells[5].endswith(")") else ""
    if not _REF.fullmatch(ref):
        return None
    return ref if cells == tuple(h.replace("(USD)", f"({ref})") for h in HEADER) else None


def _header_row(table: list[list[str]]) -> tuple[int, str] | None:
    for i, row in enumerate(table[:HEADER_SEARCH]):
        ref = _header(row)
        if ref is not None:
            return i, ref
    return None


def detect(name: str, data: bytes) -> str | None:
    if not xlsx.is_xlsx(name, data):
        return None
    try:
        return SOURCE if _header_row(xlsx.rows(data)) is not None else None
    except xlsx.XlsxError:
        return None


def _dec(text: str, signed: bool = False) -> Decimal:
    try:
        with localcontext(DECIMAL_CONTEXT):
            out = Decimal(text)
    except InvalidOperation:
        raise AssetError("nombre illisible") from None
    if not out.is_finite() or (out < 0 and not signed):
        raise AssetError("montant négatif ou illisible")
    return out


def _moves(table: list[list[str]], start: int) -> list[Move]:
    out = []
    for n, raw in enumerate(table[start + 1 :], start=start + 2):
        row = raw + [""] * (len(HEADER) - len(raw))
        if not any(row):
            continue
        local, utc, kind, currency, gross, gross_ref, fee, fee_ref, net, net_ref = row[:10]
        if kind not in CREDITS | DEBITS:
            raise SwissborgError(f"ligne {n} : type de mouvement inconnu ({kind[:30]})")
        try:
            day = date.fromisoformat(local[:10]).isoformat()
            date.fromisoformat(utc[:10])
        except ValueError:
            raise SwissborgError(f"ligne {n} : date illisible") from None
        try:
            instruments.instrument_key(currency, "crypto")
            move = Move(
                day,
                utc,
                kind,
                currency.upper(),
                _dec(gross),
                _dec(gross_ref),
                _dec(fee or "0"),
                _dec(fee_ref or "0"),
                _dec(net, signed=kind in DEBITS),
                _dec(net_ref or "0", signed=kind in DEBITS),
            )
        except AssetError as exc:
            raise SwissborgError(f"ligne {n} : {exc}") from None
        out.append(move)
    if not out:
        raise SwissborgError("relevé sans mouvement")
    out.sort(key=lambda m: (m.utc, m.day))
    seen: dict[str, int] = defaultdict(int)
    keyed = []
    for m in out:
        base = f"{m.utc}|{m.kind}|{m.currency}|{m.gross}|{m.net}"
        seen[base] += 1  # lignes identiques à la même seconde (rééquilibrage d'un thème)
        keyed.append(replace(m, key=f"{base}|{seen[base]}"))
    return keyed


def instrument_of(currency: str) -> tuple[str, str, str]:
    """(clé d'instrument, type, nom) ; une devise est une position de liquidités."""
    if instruments.known_currency(currency):
        return f"SYM:{currency}", "other", f"{currency} en attente"
    return instruments.crypto_key(currency), "crypto", instruments.CRYPTO_NAMES.get(currency, "")


def parse(data: bytes) -> Statement:
    try:
        table = xlsx.rows(data)
    except xlsx.XlsxError as exc:
        raise SwissborgError(str(exc)) from None
    found = _header_row(table)
    if found is None:
        raise SwissborgError("pas un relevé SwissBorg")
    start, ref_ccy = found
    by_day: dict[str, list[Move]] = defaultdict(list)
    for m in _moves(table, start):
        by_day[m.day].append(m)
    balances: dict[str, Decimal] = defaultdict(Decimal)
    days = []
    with localcontext(DECIMAL_CONTEXT):
        for day in sorted(by_day):
            moves = by_day[day]
            touched = set()
            qty: dict[str, Decimal] = defaultdict(Decimal)
            ref: dict[str, Decimal] = defaultdict(Decimal)
            for m in moves:
                balances[m.currency] += m.delta
                touched.add(m.currency)
                qty[m.currency] += m.gross
                ref[m.currency] += m.gross_ref
            negative = [c for c, b in balances.items() if b < -QUANTUM]
            if negative:
                raise SwissborgError(f"{day} : solde {negative[0]} négatif (relevé incomplet ?)")
            rows = []
            for currency in sorted(balances):
                held = balances[currency].quantize(QUANTUM)
                if held <= 0 and currency not in touched:
                    continue
                key, kind, name = instrument_of(currency)
                if kind == "other":
                    price, price_ccy = Decimal(1), currency
                elif qty[currency] > 0 and ref[currency] > 0:
                    price, price_ccy = ref[currency] / qty[currency], ref_ccy
                else:
                    price, price_ccy = Decimal(0), ref_ccy  # dernier cours connu
                rows.append(manual.Row(key, name, kind, max(held, Decimal(0)), price, price_ccy))
            rate = (
                qty["CHF"] / ref["CHF"]
                if ref_ccy != "CHF" and qty.get("CHF", 0) > 0 and ref.get("CHF", 0) > 0
                else None
            )
            days.append(Day(manual.Snapshot(ACCOUNT, day, rows), rate, tuple(moves)))
    return Statement(days, ref_ccy)
