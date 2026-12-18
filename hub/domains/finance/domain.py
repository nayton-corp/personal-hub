"""Domaine Finance : registre BCF, import camt.053 (lot 1), lectures de l'app (lot 2),
règles de catégorisation et propositions du Double Sas (lot 3), outils de l'assistant et
sentinelles (lot 7)."""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Any

import typer
from fastapi import APIRouter
from sqlalchemy import Connection, Engine, event, text

from hub.core import inbox, integrity, profile
from hub.core.domain import (
    DomainTask,
    Event,
    Health,
    Hit,
    McpTool,
    Needs,
    ProposalKind,
    Ref,
)
from hub.core.manifest import Manifest, Observation, Severity
from hub.core.search import excerpt
from hub.domains.finance import manifest, nightly
from hub.domains.finance.api import build_router
from hub.domains.finance.classement.app import packs, recurring, sentinels
from hub.domains.finance.cli import build_cli
from hub.domains.finance.handlers import build_kinds
from hub.domains.finance.packs import CountryPack, instance
from hub.domains.finance.patrimoine.app import (
    checks,
    crypto_pairing,
    fund_needs,
    snapshots,
    strategy_detect,
    strategy_watch,
    transfers,
)
from hub.domains.finance.registre.app import ledger, reads
from hub.domains.finance.registre.model import period
from hub.domains.finance.sources.app import rework, statements
from hub.domains.finance.sources.app.importer import ImportService
from hub.domains.finance.sources.infra.files import Archiver, recipient_from_key
from hub.domains.finance.tools import FinanceTools
from hub.kernel.clock import local_today
from hub.kernel.ids import Urn, urn
from hub.kernel.money import base_currency
from hub.platform import migrations as runner
from hub.platform.db import begin_immediate, make_engine
from hub.platform.logging import get_logger
from hub.platform.settings import Settings

MIGRATIONS = Path(__file__).parent / "migrations"
SCHEMA_VERSION = 24  # 0024_source_gaps
log = get_logger("hub.finance")
LEGACY_ARCHIVE = re.compile(r"\d{4}|duplicates")
SEVERITY: dict[str, Severity] = {"budget_over": "alert", "budget_likely": "warning"}


def _read_period(dbapi_conn: sqlite3.Connection, _record: Any, _proxy: Any) -> None:
    """Chaque connexion relit les règles du mois budgétaire : un réglage posé par une
    proposition vaut aussitôt pour le planificateur et le CLI, qui tournent dans d'autres
    processus."""
    try:
        rows = dbapi_conn.execute(
            "SELECT valid_from, start_day FROM budget_period_rules ORDER BY created_at, id"
        ).fetchall()
    except sqlite3.OperationalError as exc:  # base pas encore migrée : dit, jamais tu (audit m6)
        log.warning("period.rules_unavailable", error=type(exc).__name__)
        rows = []
    period.set_rules([(str(r[0]), int(r[1])) for r in rows])
    try:
        early = dbapi_conn.execute(
            "SELECT days FROM budget_early_rules ORDER BY created_at DESC, id DESC LIMIT 1"
        ).fetchone()
    except sqlite3.OperationalError as exc:
        log.warning("period.early_unavailable", error=type(exc).__name__)
        early = None
    period.set_early_days(int(early[0]) if early else 0)


class CurrencyMismatch(RuntimeError):
    pass


class FinanceDomain:
    name = "finance"
    description = manifest.DESCRIPTION
    schema_version = SCHEMA_VERSION
    scopes = frozenset({"finance:read", "finance:propose", "finance:aggregates"})

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.path = settings.db_path("finance")
        self._engine = make_engine(self.path)
        event.listen(self._engine, "checkout", _read_period)
        section = settings.domain("finance")
        key_file = settings.secrets.age_key_file
        recipient = section.get("archive_recipient") or recipient_from_key(key_file)
        self.importer = ImportService(
            self._engine,
            inbox=settings.paths.inbox_of(self.name),
            archiver=Archiver(settings.paths.archive_of(self.name), recipient, key_file),
            lock_file=settings.paths.data / "finance.history.lock",
            on_applied=self.refresh_snapshots,
        )
        cap = section.get("pillar3a_cap_minor")
        self.pillar3a_cap: int | None = int(cap) if cap is not None else None
        self.proposal_kinds: Mapping[str, ProposalKind] = build_kinds(self)

    def pack(self) -> CountryPack:
        """Le pack du pays du profil : ce que l'instance sait de son pays."""
        return instance.of(self.settings)

    def pillar3a(self) -> dict[str, Any]:
        """Options de l'épargne-retraite plafonnée pour les chiffres clés et les sentinelles :
        le module `pillar3a` s'ouvre selon le pays du profil, le plafond et la catégorie
        viennent du pack."""
        return {
            "pillar3a": profile.load(self.settings).has("pillar3a"),
            "pillar3a_cap": self.pillar3a_cap,
            "pack": self.pack(),
        }

    def process_inbox(self) -> dict[str, int]:
        return self.importer.process_inbox().counters()

    def manifest(self) -> Manifest:
        return manifest.MANIFEST

    def observations(self, limit: int) -> list[Observation]:
        """Les alertes des sentinelles des 31 derniers jours, en constats."""
        with self._engine.connect() as conn:
            alerts = sentinels.recent(conn, self.today())[:limit]
        return [
            Observation(
                a["id"],  # opaque : la clé nomme la catégorie
                a["kind"],
                SEVERITY.get(a["kind"], "info"),
                a["title"],
                a["on_date"],
                detail=a["detail"],
            )
            for a in alerts
        ]

    def engine(self) -> Engine:
        return self._engine

    def collector_needs(self, connector: str) -> Needs:
        """Les fonds détenus dont le collecteur « market » cherche la composition (ISIN, date de
        la dernière connue) : jamais une quantité ni un montant."""
        if connector != "market":
            return {}
        with self._engine.connect() as conn:
            return {"funds": fund_needs.needs(conn, self.today().isoformat())}

    def migrate(self, *, seed: bool = True) -> None:
        """Migre ; une base neuve reçoit les packs de règles `base` et celui du pays du profil
        (`seed=False` pour une reconstruction, qui recopie les règles de la base d'origine)."""
        fresh = runner.current(MIGRATIONS, self.path) is None
        runner.upgrade(MIGRATIONS, self.path)
        # S4 : l'archive d'avant (archive/AAAA/MM, archive/duplicates) passe sous archive/finance
        inbox.adopt(
            self.settings.paths.archive,
            self.name,
            lambda n: LEGACY_ARCHIVE.fullmatch(n) is not None,
        )
        self.check_currency()
        if fresh and seed:
            with begin_immediate(self._engine) as conn:
                for pack in packs.defaults_for(profile.load(self.settings).country):
                    packs.install(conn, pack, run=False)

    def recorded_currency(self) -> str:
        with self._engine.connect() as conn:
            return str(conn.execute(text("SELECT code FROM base_currency")).scalar_one())

    def check_currency(self) -> None:
        """La devise de base est fixée à la création de la base : `HUB_CURRENCY` doit la suivre."""
        recorded, wanted = self.recorded_currency(), base_currency()
        if recorded != wanted:
            raise CurrencyMismatch(
                f"finance.db est tenue en {recorded}, HUB_CURRENCY demande {wanted} : "
                f"remettre HUB_CURRENCY={recorded} dans deploy/.env"
            )

    def is_current(self) -> bool:
        return runner.current(MIGRATIONS, self.path) == runner.head(MIGRATIONS)

    def router(self) -> APIRouter:
        return build_router(self)

    def cli(self) -> typer.Typer | None:
        return build_cli(self, type(self))

    def mcp_tools(self) -> list[McpTool]:
        return FinanceTools(self).build()

    def search(self, q: str, limit: int, scopes: frozenset[str]) -> list[Hit]:
        with self._engine.connect() as conn:
            found = reads.search(conn, q, limit)
        return [
            Hit(
                urn("finance", "entry", e["id"]),
                e["counterparty"] or e["label"] or "écriture",
                e["booking_date"],
                len(found) - rank,
                excerpt([e["label"], e["remittance"]], q),
            )
            for rank, e in enumerate(found)
        ]

    def resolve(self, value: str) -> Ref | None:
        u = Urn.parse(value)
        with self._engine.connect() as conn:
            if u.type == "entry":
                row = conn.execute(
                    text("SELECT counterparty, label, booking_date FROM entries WHERE id = :i"),
                    {"i": u.id},
                ).first()
                if row:
                    return Ref(
                        value,
                        ledger.party(row[0]) or row[1] or "écriture",
                        row[2],
                        f"/finance/entries/{u.id}",
                    )
            elif u.type == "account":
                row = conn.execute(
                    text("SELECT name FROM accounts WHERE id = :i"), {"i": u.id}
                ).first()
                if row:
                    return Ref(value, row[0], None, f"/finance/accounts/{u.id}")
            elif u.type == "import":
                row = conn.execute(
                    text("SELECT file_name, received_at FROM imports WHERE id = :i"), {"i": u.id}
                ).first()
                if row:
                    return Ref(value, row[0], row[1][:10], f"/finance/imports/{u.id}")
        return None

    def events_since(self, cursor: int, limit: int) -> list[Event]:
        with self._engine.connect() as conn:
            return integrity.events_since(conn, cursor, limit)

    def applied(self, proposal_ids: Sequence[str]) -> Mapping[str, dict[str, Any]]:
        with self._engine.connect() as conn:
            return integrity.applied(conn, proposal_ids)

    def record_applied(
        self, conn: Connection, proposal_id: str, kind: str, result: dict[str, Any]
    ) -> None:
        ledger.LEDGER.record_applied(conn, proposal_id, kind, result)

    def request_reviews(self) -> int:
        """Redemande une carte `apply_import` pour chaque import en attente : une carte expirée
        est ainsi régénérée tant que l'import reste à valider (création idempotente)."""
        with begin_immediate(self._engine) as conn:
            ids = conn.execute(
                text("SELECT id FROM imports WHERE status = 'needs_review' ORDER BY received_at")
            ).scalars()
            return sum(statements.request_review(conn, i) for i in list(ids))

    def verify_ledger(self) -> ledger.VerifyResult:
        with self._engine.connect() as conn:
            return ledger.verify(conn)

    def today(self) -> date:
        """Date civile de l'instance : fixe « aujourd'hui » pour les chiffres de l'app."""
        return local_today()

    def refresh_snapshots(self, *, force: bool = False) -> snapshots.Refresh:
        refreshed = snapshots.refresh(self._engine, self.today(), force=force)
        if refreshed.recomputed:
            self.refresh_derived()
        return refreshed

    def refresh_derived(self) -> dict[str, int]:
        """Virements appariés, abonnements (qui laissent les virements de côté), et les liens
        crypto que les mouvements non reliés laissent deviner, demandés en cartes."""
        with begin_immediate(self._engine) as conn:
            pairs = transfers.refresh(conn)
            found = recurring.refresh(conn, self.today())
            asked = crypto_pairing.request(conn, self.today().isoformat())
        log.info("derived.refreshed", transfers=pairs, recurring=found, crypto_links=asked)
        return {"transfers": pairs, "recurring": found, "crypto_links": asked}

    def run_sentinels(self) -> list[sentinels.Alert]:
        with begin_immediate(self._engine) as conn:
            raised = sentinels.run(conn, self.today(), **self.pillar3a())
        for a in raised:
            log.info("sentinel.alert", kind=a.kind)
        return raised

    def run_strategies(self) -> list[strategy_watch.Opened]:
        with begin_immediate(self._engine) as conn:
            opened = strategy_watch.run(conn, self.today())
        for o in opened:
            log.info("strategy.step", kind=o.kind, reminder=o.reminder)
        return opened

    def detect_strategies(self) -> int:
        """Les achats réguliers repérés dans le journal, demandés en cartes (strategy_detect.py)."""
        with begin_immediate(self._engine) as conn:
            return strategy_detect.request(conn, self.today())

    def explain_detection(self) -> list[strategy_detect.Tried]:
        """Pourquoi aucun achat régulier n'est proposé, cible par cible (compteurs et raisons)."""
        with self._engine.connect() as conn:
            return strategy_detect.explain(conn, self.today())

    def tasks(self) -> Sequence[DomainTask]:
        return nightly.build(self)

    def nightly(self) -> None:
        """Chaque morceau de la nuit (nightly.py) ; un échec est journalisé, la suite passe."""
        for task in self.tasks():
            if task.run is None:
                continue
            try:
                log.info("finance.nightly", task=task.id, said=task.run())
            except Exception as exc:
                log.error("finance.nightly_failed", task=task.id, error=str(exc)[:120])

    def health(self) -> Health:
        if not self.path.exists():
            return Health(ok=False, db="missing", schema_version=self.schema_version)
        try:
            current = self.is_current()
            if current:
                self.check_currency()
        except CurrencyMismatch:
            return Health(ok=False, db="currency_mismatch", schema_version=self.schema_version)
        except Exception:
            return Health(ok=False, db="error", schema_version=self.schema_version)
        return Health(
            ok=current,
            db="ok" if current else "outdated",
            schema_version=self.schema_version,
            warnings=self._stuck_imports() if current else (),
        )

    def _stuck_imports(self) -> tuple[str, ...]:
        """Un import encore « staged » une heure après sa réception : sa reprise automatique
        n'a pas abouti (archive illisible, importeur arrêté)."""
        with self._engine.connect() as conn:
            stuck = rework.stuck(conn)
        return ("imports.stuck",) if stuck else ()

    def verify(self) -> Health:
        health = self.health()
        if not health.ok:
            return health
        result = self.verify_ledger()
        with self._engine.connect() as conn:  # les chiffres (docs/finance-politique.md)
            figures_ok, figures = checks.figures(conn, self.today().isoformat())
        # l'intégrité (la chaîne du registre) fait foi et bloque ; un écart entre deux calculs
        # avertit sans bloquer une mise à jour, correctif de sécurité compris (audit 10/11, V1)
        return Health(
            ok=result.ok,
            db=health.db,
            schema_version=self.schema_version,
            detail={"ledger": result.public(), "figures": figures},
            warnings=(*health.warnings, *(() if figures_ok else ("figures.crypto_gap",))),
        )


def create(settings: Settings) -> FinanceDomain:
    """Point d'entrée `hub.domains` (pyproject.toml)."""
    return FinanceDomain(settings)
