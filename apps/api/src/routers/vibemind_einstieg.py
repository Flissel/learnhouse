"""Einstieg ueber VibeMind: ``GET /api/v1/auth/vibemind/einstieg``.

Die VibeMind-App oeffnet "Lernen" mit ihrem eigenen Ausweis (``Authorization: Bearer``)
statt mit einem Magic-Link. Der Einstieg laesst den Ausweis vom Zugangsdienst pruefen
(Bereich ``learning``), sucht das Konto mit der Adresse, die der Zugangsdienst fuer das
Mitglied hinterlegt hat (``Auskunft.mail``), in der eingestellten Organisation und meldet es
mit ``amr = "sso"`` an. Danach leitet er auf die Web-Oberflaeche. Die Adresse im Ausweis wird
nicht gelesen: Der Nutzer kann sie in VibeMind ohne Bestaetigung aendern.

Nur mit ``LEARNHOUSE_VIBEMIND_EINSTIEG=an`` eingeschaltet, sonst 404. Kein Ausweis, keine
E-Mail-Adresse und keine Adresse steht in einem Log, einer Fehlerseite oder einer Antwort.
"""

import html
import logging
import os
import urllib.parse
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy import func
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession
from starlette.concurrency import run_in_threadpool
from starlette.responses import Response

from src.core.events.database import get_db_session
from src.db.user_organizations import UserOrganization
from src.db.users import User
from src.routers.auth import get_cookie_domain_for_request
from src.security.auth import JWT_COOKIE_NAME, JWT_REFRESH_COOKIE_NAME
from src.security.session_context import AUTH_METHOD_SSO
from src.services.auth import vibemind_einstieg
from src.services.auth.magic_login import resolve_org
from src.services.auth.session import issue_session_or_challenge
from src.services.auth.vibemind_einlass import Auskunft, bearer_aus
from src.services.orgs.auth_policy import enforce_login_auth_method
from src.services.security.account_lockout import update_login_info
from src.services.security.rate_limiting import (
    _is_trusted_proxy,
    check_login_rate_limit,
    get_client_ip,
)

router = APIRouter()

_logger = logging.getLogger("learnhouse.auth.vibemind_einstieg")

BEREICH = "learning"
SITZUNG_MARKE = "LH_session"
_ACCESS_MAX = int(timedelta(hours=8).total_seconds())
_REFRESH_MAX = int(timedelta(days=30).total_seconds())

# Feste Texte der Fehlerseiten. Nichts aus der Anfrage wird eingesetzt.
_OEFFNEN = (
    "Bitte in der VibeMind-App öffnen",
    "Diese Seite meldet dich mit deiner Anmeldung bei VibeMind an. "
    "Öffne „Lernen“ bitte in der VibeMind-App.",
)
_KEIN_ZUGANG = (
    "Kein Zugang zu Lernen",
    "Deine Anmeldung bei VibeMind gibt dir keinen Zugang zu Lernen.",
)
_KEIN_KONTO = (
    "Für deine Anmeldung gibt es hier noch kein Konto",
    "Zu deiner Anmeldung bei VibeMind gehört hier noch kein Konto in dieser Organisation.",
)
_ANMELDEART_AUS = (
    "Diese Anmeldeart ist für die Organisation aus",
    "Die Organisation erlaubt die Anmeldung über VibeMind gerade nicht.",
)
_NICHT_ERREICHBAR = (
    "Anmeldung gerade nicht möglich",
    "Der Zugangsdienst von VibeMind antwortet gerade nicht. Versuche es gleich noch einmal.",
)
_ZU_VIELE = (
    "Zu viele Versuche",
    "Bitte warte ein paar Minuten und versuche es dann noch einmal.",
)
_FEHLER = (
    "Etwas ist schiefgegangen",
    "Die Anmeldung über VibeMind hat gerade nicht geklappt. Versuche es gleich noch einmal.",
)

_SEITE = """<!DOCTYPE html>
<html lang="de">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{titel}</title>
</head>
<body style="font-family: system-ui, sans-serif; max-width: 32rem; margin: 4rem auto; padding: 0 1rem;">
<h1 style="font-size: 1.4rem;">{titel}</h1>
<p>{text}</p>
<p><a href="{login}">Mit Passwort anmelden</a></p>
</body>
</html>
"""


def _kopf(response: Response) -> Response:
    """Jede Antwort des Einstiegs: nicht zwischenspeichern, keinen Referrer weitergeben."""
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


def _seite(status: int, titel: str, text: str, web_url: str) -> HTMLResponse:
    """Kurze deutsche Fehlerseite mit Link auf die Passwort-Anmeldung."""
    inhalt = _SEITE.format(
        titel=html.escape(titel),
        text=html.escape(text),
        login=html.escape(web_url + "/login", quote=True),
    )
    return _kopf(HTMLResponse(inhalt, status_code=status))  # type: ignore[return-value]


def _browser_https(request: Request) -> bool:
    """Ob der Browser die Seite ueber https sieht (dann erst ``Secure``-Cookies).

    Reihenfolge wie ``is_request_secure``: Kommt die direkte Verbindung von Loopback oder
    einer privaten Adresse, entscheidet ``X-Forwarded-Proto``, wenn es ``https`` oder
    ``http`` lautet. Sonst entscheidet das Schema der Adresse. Anders als
    ``is_request_secure`` gibt es keinen Rueckfall auf den Entwicklungsmodus: Reines http
    ist hier nie ``Secure``, denn Chromium verwirft ein ``Secure``-Cookie von einer
    http-Adresse.
    """
    direkt = request.client.host if request.client else None
    if direkt and _is_trusted_proxy(direkt):
        weitergeleitet = request.headers.get("x-forwarded-proto", "").lower()
        if weitergeleitet == "https":
            return True
        if weitergeleitet == "http":
            return False
    return request.url.scheme == "https"


def _sitzung_setzen(response: Response, access: str, refresh: str, request: Request) -> None:
    """Setzt die Sitzung so wie die Web-Oberflaeche (``getCookieOptions``)."""
    sicher = _browser_https(request)
    domain = get_cookie_domain_for_request(request)
    gemeinsam = {"path": "/", "samesite": "lax", "secure": sicher, "domain": domain}
    response.set_cookie(JWT_COOKIE_NAME, access, max_age=_ACCESS_MAX, httponly=True, **gemeinsam)
    response.set_cookie(JWT_REFRESH_COOKIE_NAME, refresh, max_age=_REFRESH_MAX, httponly=True, **gemeinsam)
    response.set_cookie(SITZUNG_MARKE, "1", max_age=_REFRESH_MAX, httponly=False, **gemeinsam)


def _sitzung_marke_loeschen(response: Response, request: Request) -> None:
    """Laesst eine alte ``LH_session``-Marke ablaufen (gleicher Pfad, Domain, Secure).

    Sonst schickt die Web-Oberflaeche ``/login`` sofort auf ``/home`` weiter und das
    ``mfa_token`` geht verloren.
    """
    sicher = _browser_https(request)
    domain = get_cookie_domain_for_request(request)
    response.set_cookie(
        SITZUNG_MARKE,
        "",
        max_age=0,
        httponly=False,
        path="/",
        samesite="lax",
        secure=sicher,
        domain=domain,
    )


def _adresse(auskunft: Auskunft) -> str:
    """Die hinterlegte Adresse aus der Auskunft, klein geschrieben; "" wenn es keine gibt.

    Nur bei einem Mitglied (``member:``), nie bei einem Schluessel. Bleibt nach dem Kuerzen
    ein Leer- oder Steuerzeichen in der Adresse, gilt sie als leer (fail-closed). Nur ASCII,
    geprueft VOR ``lower()``: ``str.lower()`` faltet Zeichen wie das Kelvin-Zeichen (U+212A)
    auf ein ASCII-``k``, danach saehe die Adresse wie ASCII aus und traefe ein fremdes Konto.
    """
    roh = auskunft.mail.strip() if auskunft.subjekt.startswith("member:") else ""
    if not roh.isascii():
        return ""
    email = roh.lower()
    if any(z.isspace() or not z.isprintable() for z in email):
        return ""
    return email


def _abgelehnt(grund: str) -> None:
    # Nur der Grund, nie Ausweis, E-Mail-Adresse oder Adresse.
    _logger.info("vibemind-einstieg abgelehnt grund=%s", grund)


async def _einsteigen(
    request: Request, db_session: AsyncSession, web_url: str, org_slug: str
) -> Response:
    erlaubt, warten = check_login_rate_limit(request)
    if not erlaubt:
        _abgelehnt("zu_viele")
        antwort = _seite(status.HTTP_429_TOO_MANY_REQUESTS, *_ZU_VIELE, web_url)
        if warten:
            antwort.headers["Retry-After"] = str(int(warten))
        return antwort

    wert = bearer_aus(request.headers.get("authorization"))
    if wert is None:
        _abgelehnt("kein_bearer")
        return _seite(status.HTTP_401_UNAUTHORIZED, *_OEFFNEN, web_url)

    # Die Auskunft kann bis zur Zeitgrenze des Einlasses dauern: nicht im Event-Loop warten.
    auskunft = await run_in_threadpool(vibemind_einstieg.einlass().fragen, wert, BEREICH)
    if auskunft.alt:
        # Eine im Ausfall gemerkte Antwort (bis zu Stunden alt) reicht nicht fuer eine
        # neue Sitzung von 8 h / 30 Tagen, auch wenn sie "erlaubt" lautet.
        _abgelehnt("alte_auskunft")
        return _seite(status.HTTP_503_SERVICE_UNAVAILABLE, *_NICHT_ERREICHBAR, web_url)
    if auskunft.art != "erlaubt":
        _abgelehnt(auskunft.art if auskunft.art.isidentifier() else "anders")
        if auskunft.art in ("kein_wert", "unbekannt"):
            return _seite(status.HTTP_401_UNAUTHORIZED, *_OEFFNEN, web_url)
        if auskunft.art in ("nicht_erreichbar", "nicht_eingerichtet"):
            return _seite(status.HTTP_503_SERVICE_UNAVAILABLE, *_NICHT_ERREICHBAR, web_url)
        return _seite(status.HTTP_403_FORBIDDEN, *_KEIN_ZUGANG, web_url)

    # Nur die hinterlegte Adresse aus der Auskunft, nie die Adresse im Ausweis.
    email = _adresse(auskunft)
    if not email:
        _abgelehnt("keine_adresse" if auskunft.subjekt.startswith("member:") else "schluessel")
        return _seite(status.HTTP_403_FORBIDDEN, *_KEIN_KONTO, web_url)

    org = await resolve_org(org_slug, db_session)
    if org is None:
        _abgelehnt("keine_org")
        return _seite(status.HTTP_403_FORBIDDEN, *_KEIN_KONTO, web_url)
    # Hoechstens zwei lesen: Passen mehrere Konten (Adressen, die sich nur in Gross- und
    # Kleinschreibung unterscheiden), wird keins beliebig ausgewaehlt.
    treffer = (
        await db_session.execute(select(User).where(func.lower(User.email) == email).limit(2))
    ).scalars().all()
    if len(treffer) != 1:
        _abgelehnt("kein_konto" if not treffer else "mehrere_konten")
        return _seite(status.HTTP_403_FORBIDDEN, *_KEIN_KONTO, web_url)
    user = treffer[0]
    if not isinstance(user.email, str) or not user.email.isascii():
        # Postgres lower() kann eine gespeicherte Doppelgaenger-Adresse auf ASCII falten.
        _abgelehnt("konto_nicht_ascii")
        return _seite(status.HTTP_403_FORBIDDEN, *_KEIN_KONTO, web_url)
    mitglied = (
        await db_session.execute(
            select(UserOrganization).where(
                UserOrganization.user_id == user.id,
                UserOrganization.org_id == org.id,
            )
        )
    ).scalars().first()
    if mitglied is None:
        _abgelehnt("nicht_in_org")
        return _seite(status.HTTP_403_FORBIDDEN, *_KEIN_KONTO, web_url)

    try:
        await enforce_login_auth_method(db_session, org.id, AUTH_METHOD_SSO)
    except HTTPException as fehler:
        if fehler.status_code != status.HTTP_403_FORBIDDEN:
            raise
        _abgelehnt("anmeldeart_aus")
        return _seite(status.HTTP_403_FORBIDDEN, *_ANMELDEART_AUS, web_url)

    weiter = vibemind_einstieg.weiter_pfad(request.query_params.get("weiter"))
    issue = await issue_session_or_challenge(
        db_session, user, amr=AUTH_METHOD_SSO, org_id=org.id
    )
    if issue.mfa_required:
        abfrage = urllib.parse.urlencode({"mfa_token": issue.mfa_token, "redirect_to": weiter})
        _logger.info("vibemind-einstieg zweiter_faktor")
        # /login, nicht /auth/login: Nur /login ist in der Web-Oberflaeche ein Anmeldepfad
        # (die Middleware schreibt ihn auf /auth/login um), /auth/login waere dort 404.
        antwort = RedirectResponse(f"{web_url}/login?{abfrage}", status_code=status.HTTP_302_FOUND)
        _sitzung_marke_loeschen(antwort, request)
        return _kopf(antwort)

    await update_login_info(user, get_client_ip(request), db_session)
    antwort = RedirectResponse(f"{web_url}{weiter}", status_code=status.HTTP_302_FOUND)
    _sitzung_setzen(antwort, issue.access_token, issue.refresh_token, request)
    _logger.info("vibemind-einstieg angemeldet")
    return _kopf(antwort)


@router.get(
    "/einstieg",
    summary="Sign in with the VibeMind app sign-in",
    include_in_schema=False,
)
async def einstieg(
    request: Request,
    db_session: AsyncSession = Depends(get_db_session),
) -> Response:
    einstellungen = vibemind_einstieg.einstellungen_lesen(os.environ)
    if not einstellungen.an or not einstellungen.org_slug or not einstellungen.web_url:
        return _kopf(JSONResponse({"detail": "Not Found"}, status_code=status.HTTP_404_NOT_FOUND))
    try:
        return await _einsteigen(request, db_session, einstellungen.web_url, einstellungen.org_slug)
    except Exception as fehler:  # noqa: BLE001 - jede Antwort bleibt eine Seite ohne Daten
        # Nur der Typ: Meldungen (etwa von SQLAlchemy) koennen Werte der Anfrage enthalten.
        _logger.error("vibemind-einstieg fehler typ=%s", type(fehler).__name__)
        return _seite(status.HTTP_500_INTERNAL_SERVER_ERROR, *_FEHLER, einstellungen.web_url)
