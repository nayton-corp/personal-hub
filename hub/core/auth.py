"""Qui parle et ce qu'il peut faire : jeton Bearer à portées, ou session passkey (portée app).

Un widget d'écran d'accueil ne peut garder ni jeton ni session : sur les seules routes
`/widget/`, un appareil du tailnet parle au nom de son login Tailscale, s'il est dans
`auth.widget_logins`, avec la seule portée `<domaine>:widget`."""

from __future__ import annotations

import fnmatch
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request

from hub.core import sessions, tokens
from hub.core.context import HubContext
from hub.core.errors import Problem
from hub.platform.db import begin_immediate

SESSION_COOKIE = "hub_session"
TAILNET_LOGIN = "tailscale-user-login"


@dataclass(frozen=True)
class Principal:
    actor: str  # URN d'acteur : token:<id> ou passkey:<credential_id>
    scopes: frozenset[str]
    is_app: bool = False  # session passkey : portée app

    def allows(self, scope: str) -> bool:
        if self.is_app:
            return True
        return any(fnmatch.fnmatchcase(scope, granted) for granted in self.scopes)

    def allows_any(self, *scopes: str) -> bool:
        return any(self.allows(s) for s in scopes)


def ctx(request: Request) -> HubContext:
    value: HubContext = request.app.state.hub
    return value


Ctx = Annotated[HubContext, Depends(ctx)]


def _bearer(request: Request) -> str | None:
    header = request.headers.get("authorization")
    if not header:
        return None
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "bearer" or not value:
        raise Problem("auth.invalid")
    return value.strip()


def current_principal(request: Request, hub: Ctx) -> Principal:
    secret = _bearer(request)
    if secret is not None:
        with hub.core.engine.connect() as conn:
            info = tokens.verify(conn, secret)
        if info is None:
            raise Problem("auth.invalid")
        if tokens.needs_touch(info):
            # `last_used_at` au plus une fois par minute (audit m7) : les collecteurs, qui
            # appellent chaque minute pile, ne se mettent plus en file sur un verrou d'écriture ;
            # IMMEDIATE pour les rares écritures simultanées (sinon « database is locked »)
            with begin_immediate(hub.core.engine) as conn:
                tokens.touch(conn, info.id)
        return Principal(actor=info.actor, scopes=frozenset(info.scopes))
    cookie = request.cookies.get(SESSION_COOKIE)
    if cookie:
        with hub.core.engine.connect() as conn:
            session = sessions.get_valid(conn, cookie)
        if session is None:
            raise Problem("auth.invalid", "session expirée")
        return Principal(actor=session.actor, scopes=frozenset({"app"}), is_app=True)
    widget = _widget(request, hub)
    if widget is not None:
        return widget
    raise Problem("auth.missing")


def _widget(request: Request, hub: HubContext) -> Principal | None:
    """L'appareil du tailnet qui lit une route `/widget/` : reconnu à l'en-tête que
    `tailscale serve` pose (et retire à qui l'enverrait), jamais ailleurs que sur ces routes."""
    allowed = {x.strip().lower() for x in hub.settings.auth.widget_logins.split(",")} - {""}
    login = request.headers.get(TAILNET_LOGIN, "").strip().lower()
    if not allowed or login not in allowed or "/widget/" not in request.url.path:
        return None
    return Principal(actor="system:widget", scopes=frozenset({"*:widget"}))


CurrentPrincipal = Annotated[Principal, Depends(current_principal)]


def require(*scopes: str) -> Callable[[Principal], Principal]:
    """Dépendance FastAPI : l'une des portées suffit. `app` désigne la session passkey."""
    wanted = tuple(s for s in scopes if s != "app")

    def dependency(principal: CurrentPrincipal) -> Principal:
        if principal.is_app or (wanted and principal.allows_any(*wanted)):
            return principal
        raise Problem("auth.scope")

    return dependency


def require_app_session(principal: CurrentPrincipal) -> Principal:
    if not principal.is_app:
        raise Problem("auth.scope", "réservé à l'app après passkey")
    return principal


AppSession = Annotated[Principal, Depends(require_app_session)]
