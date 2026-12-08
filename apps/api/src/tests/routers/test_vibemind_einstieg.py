"""Endpoint tests for GET /api/v1/auth/vibemind/einstieg (src/routers/vibemind_einstieg.py).

Der Einstieg meldet einen Nutzer mit dem Ausweis der VibeMind-App bei LearnHouse an.
Die Auskunft des Zugangsdienstes wird hier durch ein festes Ergebnis ersetzt. Die Adresse,
nach der das Konto gesucht wird, kommt nur aus der Auskunft (``Auskunft.mail``), nie aus
dem Ausweis: Im Ausweis steht die Adresse, die der Nutzer selbst ohne Bestaetigung aendern kann.
"""

import base64
import json
import logging
from datetime import datetime
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from src.core.events.database import get_db_session
from src.db.organization_config import OrganizationConfig
from src.db.organizations import Organization
from src.db.roles import Role, RoleTypeEnum
from src.db.user_mfa import UserMFA
from src.db.user_organizations import UserOrganization
from src.db.users import User
from src.routers import vibemind_einstieg as einstieg_router
from src.security.auth import JWT_COOKIE_NAME, JWT_REFRESH_COOKIE_NAME, decode_jwt
from src.security.session_context import AMR_CLAIM, SORG_CLAIM
from src.services.auth import vibemind_einstieg
from src.services.auth.vibemind_einlass import Auskunft, Einlass, Einstellungen

WEB_URL = "http://web.example.invalid:13000"
PFAD = "/api/v1/auth/vibemind/einstieg"
EMAIL = "ada@example.invalid"
MALLORY = "mallory@example.invalid"


def _ausweis(sub: str = "m-1", email: str = EMAIL) -> str:
    def teil(daten: dict) -> str:
        roh = json.dumps(daten).encode("utf-8")
        return base64.urlsafe_b64encode(roh).decode("ascii").rstrip("=")

    return teil({"alg": "none"}) + "." + teil({"sub": sub, "email": email}) + ".sig"


AUSWEIS = _ausweis()


class _Einlass:
    def __init__(self, auskunft: Auskunft):
        self.auskunft = auskunft
        self.fragen_mit: list = []

    def fragen(self, wert, bereich):
        self.fragen_mit.append((wert, bereich))
        return self.auskunft


@pytest.fixture(autouse=True)
def einstellungen(monkeypatch):
    monkeypatch.setenv("LEARNHOUSE_VIBEMIND_EINSTIEG", "an")
    monkeypatch.setenv("LEARNHOUSE_VIBEMIND_ORG_SLUG", "acme")
    monkeypatch.setenv("LEARNHOUSE_VIBEMIND_WEB_URL", WEB_URL)


@pytest.fixture(autouse=True)
def ohne_ratenbremse():
    # check_login_rate_limit braucht Redis; hier immer erlaubt.
    with patch.object(einstieg_router, "check_login_rate_limit", return_value=(True, 0)):
        yield


@pytest.fixture
def einlass_mit(monkeypatch):
    def setzen(auskunft: Auskunft) -> _Einlass:
        falsch = _Einlass(auskunft)
        monkeypatch.setattr(vibemind_einstieg, "einlass", lambda: falsch)
        return falsch

    return setzen


@pytest.fixture
def erlaubt(einlass_mit):
    return einlass_mit(Auskunft("erlaubt", "member:m-1", False, EMAIL))


@pytest.fixture
def app(db):
    app = FastAPI()
    app.include_router(einstieg_router.router, prefix="/api/v1/auth/vibemind")
    app.dependency_overrides[get_db_session] = lambda: db
    yield app
    app.dependency_overrides.clear()


@pytest.fixture
async def client(app):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest.fixture
async def https_client(app):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://test") as c:
        yield c


@pytest.fixture
async def acme(db):
    o = Organization(
        id=7,
        name="Acme",
        slug="acme",
        email="org@example.invalid",
        org_uuid="org_acme",
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
    )
    db.add(o)
    await db.commit()
    await db.refresh(o)
    return o


@pytest.fixture
async def ada(db):
    u = User(
        id=31,
        username="ada",
        first_name="Ada",
        last_name="Example",
        email=EMAIL,
        password="hashed_password",
        user_uuid="user_ada",
        email_verified=True,
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


@pytest.fixture
async def mitglied(db, acme, ada):
    rolle = Role(
        id=4,
        name="User",
        org_id=acme.id,
        role_type=RoleTypeEnum.TYPE_ORGANIZATION,
        role_uuid="role_user",
        rights={},
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
    )
    db.add(rolle)
    await db.commit()
    db.add(
        UserOrganization(
            user_id=ada.id,
            org_id=acme.id,
            role_id=rolle.id,
            creation_date=str(datetime.now()),
            update_date=str(datetime.now()),
        )
    )
    await db.commit()
    return ada


@pytest.fixture
async def mallory(db, mitglied, acme):
    # Ein zweites Konto in derselben Organisation, Rolle wie Ada.
    u = User(
        id=33,
        username="mallory",
        first_name="Mallory",
        last_name="Example",
        email=MALLORY,
        password="hashed_password",
        user_uuid="user_mallory",
        email_verified=True,
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
    )
    db.add(u)
    await db.commit()
    db.add(
        UserOrganization(
            user_id=u.id,
            org_id=acme.id,
            role_id=4,
            creation_date=str(datetime.now()),
            update_date=str(datetime.now()),
        )
    )
    await db.commit()
    await db.refresh(u)
    return u


def _bearer(wert: str = AUSWEIS) -> dict:
    return {"Authorization": f"Bearer {wert}"}


def _set_cookie_zeilen(response) -> list:
    return response.headers.get_list("set-cookie")


def _cookie_zeile(response, name: str) -> str:
    for zeile in _set_cookie_zeilen(response):
        if zeile.startswith(name + "="):
            return zeile
    raise AssertionError(f"kein Set-Cookie fuer {name}")


def _log_texte(caplog) -> str:
    # Ohne die DEBUG-Zeilen des SQLite-Treibers der Tests: aiosqlite schreibt jede
    # Abfrage samt Parametern, unabhaengig vom Einstieg (im Betrieb Postgres, kein DEBUG).
    eigene = [r for r in caplog.records if not r.name.startswith("aiosqlite")]
    return "\n".join(r.getMessage() + " " + str(r.args) for r in eigene)


def _kopf_pruefen(response) -> None:
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["referrer-policy"] == "no-referrer"


def _seite_pruefen(response, status: int) -> None:
    assert response.status_code == status
    _kopf_pruefen(response)
    assert response.headers["content-type"].startswith("text/html")
    assert f'href="{WEB_URL}/login"' in response.text
    assert "Mit Passwort anmelden" in response.text
    assert AUSWEIS not in response.text
    assert EMAIL not in response.text
    assert _set_cookie_zeilen(response) == []


async def test_einstieg_aus_404(client, monkeypatch, erlaubt):
    monkeypatch.setenv("LEARNHOUSE_VIBEMIND_EINSTIEG", "aus")
    response = await client.get(PFAD, headers=_bearer())
    assert response.status_code == 404
    assert response.json() == {"detail": "Not Found"}
    _kopf_pruefen(response)
    assert erlaubt.fragen_mit == []


async def test_einstieg_ohne_org_slug_404(client, monkeypatch, erlaubt):
    monkeypatch.delenv("LEARNHOUSE_VIBEMIND_ORG_SLUG")
    response = await client.get(PFAD, headers=_bearer())
    assert response.status_code == 404
    _kopf_pruefen(response)


async def test_einstieg_ratenbremse_429(client, erlaubt):
    with patch.object(einstieg_router, "check_login_rate_limit", return_value=(False, 120)):
        response = await client.get(PFAD, headers=_bearer())
    _seite_pruefen(response, 429)
    assert response.headers["retry-after"] == "120"
    assert erlaubt.fragen_mit == []


async def test_einstieg_ohne_bearer_401(client, erlaubt):
    response = await client.get(PFAD)
    _seite_pruefen(response, 401)
    assert "VibeMind-App" in response.text
    assert erlaubt.fragen_mit == []


async def test_einstieg_unbekannt_401(client, einlass_mit):
    falsch = einlass_mit(Auskunft("unbekannt"))
    response = await client.get(PFAD, headers=_bearer())
    _seite_pruefen(response, 401)
    assert falsch.fragen_mit == [(AUSWEIS, "learning")]


async def test_einstieg_bereich_fehlt_403(client, einlass_mit, mitglied):
    einlass_mit(Auskunft("bereich_fehlt", "member:m-1", False, EMAIL))
    response = await client.get(PFAD, headers=_bearer())
    _seite_pruefen(response, 403)
    assert "Kein Zugang zu Lernen" in response.text


async def test_einstieg_zugang_nicht_erreichbar_503(client, einlass_mit):
    einlass_mit(Auskunft("nicht_erreichbar"))
    response = await client.get(PFAD, headers=_bearer())
    _seite_pruefen(response, 503)
    assert "/login" in response.text


async def test_einstieg_alte_auskunft_503(client, einlass_mit, mitglied):
    # Im Ausfall gemerkte Antwort: auch "erlaubt" oeffnet den Einstieg nicht.
    einlass_mit(Auskunft("erlaubt", "member:m-1", alt=True, mail=EMAIL))
    response = await client.get(PFAD, headers=_bearer())
    _seite_pruefen(response, 503)
    assert "/login" in response.text


@pytest.mark.parametrize(
    "art, status",
    [
        ("kein_wert", 401),
        ("fremd", 403),
        ("gesperrt", 403),
        ("nicht_eingerichtet", 503),
        ("etwas_neues", 403),
    ],
)
async def test_einstieg_auskunft_zuordnung(client, einlass_mit, mitglied, art, status):
    subjekt, mail = ("member:m-1", EMAIL) if art == "gesperrt" else ("", "")
    einlass_mit(Auskunft(art, subjekt, False, mail))
    response = await client.get(PFAD, headers=_bearer())
    _seite_pruefen(response, status)


@pytest.mark.parametrize("mail", ["", EMAIL])
async def test_einstieg_schluessel_statt_mitglied_403(
    client, einlass_mit, mitglied, mail, caplog
):
    # Ein Schluessel bringt nie eine Adresse; auch wenn doch eine kaeme, zaehlt sie nicht.
    einlass_mit(Auskunft("erlaubt", "key:k-1", False, mail))
    caplog.set_level(logging.INFO, logger="learnhouse.auth.vibemind_einstieg")
    response = await client.get(PFAD, headers=_bearer())
    _seite_pruefen(response, 403)
    assert "noch kein Konto" in response.text
    texte = _log_texte(caplog)
    assert "abgelehnt grund=schluessel" in texte
    assert "keine_adresse" not in texte


async def test_einstieg_adresse_aus_auskunft_nicht_aus_ausweis(
    client, einlass_mit, mitglied, mallory
):
    # Im Ausweis steht die Adresse, die der Nutzer selbst aendern kann (hier Mallorys).
    # Massgeblich ist allein die hinterlegte Adresse aus der Auskunft (Adas).
    einlass_mit(Auskunft("erlaubt", "member:m-1", False, EMAIL))
    response = await client.get(PFAD, headers=_bearer(_ausweis(email=MALLORY)))
    assert response.status_code == 302
    access = _cookie_zeile(response, JWT_COOKIE_NAME).split(";")[0].split("=", 1)[1]
    nutzlast = decode_jwt(access)
    assert nutzlast["sub"] == mitglied.email
    assert nutzlast["sub"] != mallory.email


async def test_einstieg_auskunft_ohne_mail_403(client, einlass_mit, mitglied):
    # Der Ausweis traegt Adas Adresse, die Auskunft keine: kein Konto, keine Sitzung.
    einlass_mit(Auskunft("erlaubt", "member:m-1", False, ""))
    response = await client.get(PFAD, headers=_bearer(_ausweis(email=EMAIL)))
    _seite_pruefen(response, 403)
    assert "noch kein Konto" in response.text
    assert "set-cookie" not in response.headers


@pytest.mark.parametrize(
    "mail",
    [
        "   ",
        "ada @example.invalid",
        "ada@example.invalid\x00",
        "ada@exa\tmple.invalid",
        "ada@example.invalid\x7f",
        "ada\u2028@example.invalid",
    ],
)
async def test_einstieg_auskunft_mail_mit_leer_oder_steuerzeichen_403(
    client, einlass_mit, mitglied, mail
):
    einlass_mit(Auskunft("erlaubt", "member:m-1", False, mail))
    response = await client.get(PFAD, headers=_bearer())
    _seite_pruefen(response, 403)
    assert "noch kein Konto" in response.text


async def test_einstieg_auskunft_mail_mit_rand_wird_gekuerzt(client, einlass_mit, mitglied):
    einlass_mit(Auskunft("erlaubt", "member:m-1", False, f"  {EMAIL}\n"))
    response = await client.get(PFAD, headers=_bearer())
    assert response.status_code == 302
    _cookie_zeile(response, JWT_COOKIE_NAME)


async def _konto_in_acme(db, user_id: int, username: str, email: str) -> User:
    # Ein weiteres Konto in acme, Rolle wie Ada (Rolle 4 legt die Fixture mitglied an).
    u = User(
        id=user_id,
        username=username,
        first_name=username.capitalize(),
        last_name="Example",
        email=email,
        password="hashed_password",
        user_uuid=f"user_{username}",
        email_verified=True,
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
    )
    db.add(u)
    await db.commit()
    db.add(
        UserOrganization(
            user_id=u.id,
            org_id=7,
            role_id=4,
            creation_date=str(datetime.now()),
            update_date=str(datetime.now()),
        )
    )
    await db.commit()
    await db.refresh(u)
    return u


async def test_einstieg_kelvin_zeichen_in_der_auskunft_403(client, db, einlass_mit, mitglied):
    # U+212A (Kelvin-Zeichen) wird von str.lower() zu ASCII "k" gefaltet. Die Adresse in
    # der Auskunft ist damit eine andere als die von Kim und darf Kims Konto nicht treffen.
    await _konto_in_acme(db, 34, "kim", "kim@example.invalid")
    einlass_mit(Auskunft("erlaubt", "member:m-1", False, "\u212aim@example.invalid"))
    response = await client.get(PFAD, headers=_bearer())
    _seite_pruefen(response, 403)
    assert "noch kein Konto" in response.text
    assert "set-cookie" not in response.headers


async def _lower_wie_postgres(db) -> None:
    # SQLite faltet in lower() nur ASCII; Postgres (UTF-8) faltet auch andere Zeichen.
    # Fuer diesen Test lower() auf der Test-Verbindung durch str.lower() ersetzen.
    verbindung = await db.connection()

    def setzen(sync_verbindung) -> None:
        sync_verbindung.connection.dbapi_connection.create_function(
            "lower", 1, lambda s: s.lower() if isinstance(s, str) else s
        )

    await verbindung.run_sync(setzen)


async def test_einstieg_gespeicherte_adresse_nicht_ascii_403(
    client, db, einlass_mit, mitglied, caplog
):
    # Gespeichert ist eine Doppelgaenger-Adresse mit dem Kelvin-Zeichen. Faltet die Datenbank
    # sie in lower() auf "kim@example.invalid", findet die Suche genau dieses eine Konto.
    # Es darf trotzdem nicht angemeldet werden.
    await _konto_in_acme(db, 35, "kim2", "\u212aim@example.invalid")
    await _lower_wie_postgres(db)
    einlass_mit(Auskunft("erlaubt", "member:m-1", False, "kim@example.invalid"))
    caplog.set_level(logging.INFO, logger="learnhouse.auth.vibemind_einstieg")
    response = await client.get(PFAD, headers=_bearer())
    _seite_pruefen(response, 403)
    assert "noch kein Konto" in response.text
    assert "set-cookie" not in response.headers
    # Der Grund beweist, dass die Suche das Konto fand und erst die ASCII-Pruefung ablehnte,
    # nicht etwa "kein_konto".
    assert "abgelehnt grund=konto_nicht_ascii" in _log_texte(caplog)


async def test_einstieg_mit_dem_echten_einlass(client, monkeypatch, mitglied, acme):
    # Der echte Einlass (Byte-Kopie aus vibemind-os) liest die Antwort des Zugangsdienstes;
    # nur das Holen ist ersetzt. Die Adresse kommt aus subject.mail, nicht aus dem Ausweis.
    gefragt: list = []

    def holen(adresse: str, organisation: str, wert: str):
        gefragt.append((adresse, organisation))
        koerper = {
            "organization": {"slug": "acme"},
            "subject": {"kind": "member", "id": "m-1", "mail": EMAIL},
            "access": {"spaces": ["learning"], "blocked": None},
        }
        return 200, json.dumps(koerper).encode("utf-8")

    echt = Einlass(
        Einstellungen(
            dienst="learnhouse",
            stufe="scharf",
            adresse="https://zugang.example.invalid",
            organisation="acme",
        ),
        holen=holen,
    )
    monkeypatch.setattr(vibemind_einstieg, "einlass", lambda: echt)
    response = await client.get(PFAD, headers=_bearer(_ausweis(email=MALLORY)))
    assert response.status_code == 302
    assert response.headers["location"] == f"{WEB_URL}/"
    access = _cookie_zeile(response, JWT_COOKIE_NAME).split(";")[0].split("=", 1)[1]
    assert decode_jwt(access)["sub"] == mitglied.email
    assert gefragt == [("https://zugang.example.invalid", "acme")]


async def test_einstieg_kein_konto_403(client, erlaubt, acme):
    response = await client.get(PFAD, headers=_bearer())
    _seite_pruefen(response, 403)
    assert "noch kein Konto" in response.text
    assert EMAIL not in response.text


async def test_einstieg_nicht_in_org_403(client, erlaubt, acme, ada):
    response = await client.get(PFAD, headers=_bearer())
    _seite_pruefen(response, 403)
    assert "noch kein Konto" in response.text


async def test_einstieg_sso_aus_403(client, db, erlaubt, mitglied, acme):
    db.add(
        OrganizationConfig(
            org_id=acme.id,
            config={
                "config_version": "2.0",
                "admin_toggles": {"security": {"allowed_auth_methods": ["password"]}},
            },
            creation_date=str(datetime.now()),
            update_date=str(datetime.now()),
        )
    )
    await db.commit()
    response = await client.get(PFAD, headers=_bearer())
    _seite_pruefen(response, 403)
    assert "Anmeldeart" in response.text


async def test_einstieg_erfolg(client, db, erlaubt, mitglied, acme):
    assert mitglied.last_login_at is None
    response = await client.get(PFAD, params={"weiter": "/kurse"}, headers=_bearer())
    assert response.status_code == 302
    assert response.headers["location"] == f"{WEB_URL}/kurse"
    _kopf_pruefen(response)
    access = _cookie_zeile(response, JWT_COOKIE_NAME).split(";")[0].split("=", 1)[1]
    _cookie_zeile(response, JWT_REFRESH_COOKIE_NAME)
    nutzlast = decode_jwt(access)
    assert nutzlast[AMR_CLAIM] == "sso"
    assert nutzlast[SORG_CLAIM] == acme.id
    assert response.headers["cache-control"] == "no-store"
    await db.refresh(mitglied)
    assert mitglied.last_login_at


async def test_einstieg_gespeicherte_email_gross_klein(client, db, erlaubt, mitglied):
    # In LearnHouse steht die Adresse gemischt geschrieben, in der Auskunft klein.
    mitglied.email = "Ada@Example.Invalid"
    db.add(mitglied)
    await db.commit()
    response = await client.get(PFAD, headers=_bearer())
    assert response.status_code == 302
    assert response.headers["location"] == f"{WEB_URL}/"
    _cookie_zeile(response, JWT_COOKIE_NAME)


async def test_einstieg_weiter_fremd_wird_wurzel(client, erlaubt, mitglied):
    response = await client.get(
        PFAD, params={"weiter": "//boese.example.invalid/x"}, headers=_bearer()
    )
    assert response.status_code == 302
    assert response.headers["location"] == f"{WEB_URL}/"


async def test_einstieg_cookies_ueber_http_ohne_secure(client, erlaubt, mitglied):
    response = await client.get(PFAD, headers=_bearer())
    assert response.status_code == 302
    zeilen = _set_cookie_zeilen(response)
    assert len(zeilen) == 3
    for zeile in zeilen:
        assert "secure" not in zeile.lower()
        assert "path=/" in zeile.lower()
        assert "samesite=lax" in zeile.lower()
    sitzung = _cookie_zeile(response, "LH_session")
    assert sitzung.startswith("LH_session=1;")
    assert "httponly" not in sitzung.lower()
    assert "httponly" in _cookie_zeile(response, JWT_COOKIE_NAME).lower()
    assert "httponly" in _cookie_zeile(response, JWT_REFRESH_COOKIE_NAME).lower()
    assert "max-age=28800" in _cookie_zeile(response, JWT_COOKIE_NAME).lower()
    assert "max-age=2592000" in _cookie_zeile(response, JWT_REFRESH_COOKIE_NAME).lower()
    assert "max-age=2592000" in sitzung.lower()


async def test_einstieg_cookies_ueber_https_mit_secure(https_client, erlaubt, mitglied):
    response = await https_client.get(PFAD, headers=_bearer())
    assert response.status_code == 302
    zeilen = _set_cookie_zeilen(response)
    assert len(zeilen) == 3
    for zeile in zeilen:
        assert "secure" in zeile.lower()


async def test_einstieg_cookies_hinter_eigenem_proxy_mit_secure(client, erlaubt, mitglied):
    # Der Testclient kommt von 127.0.0.1; einem Proxy auf dem eigenen Rechner wird geglaubt.
    response = await client.get(
        PFAD, headers={**_bearer(), "X-Forwarded-Proto": "https"}
    )
    assert response.status_code == 302
    for zeile in _set_cookie_zeilen(response):
        assert "secure" in zeile.lower()


async def test_einstieg_eigener_proxy_meldet_http_ohne_secure(https_client, erlaubt, mitglied):
    # Wie is_request_secure: Beim vertrauten Proxy entscheidet X-Forwarded-Proto vor dem Schema.
    response = await https_client.get(
        PFAD, headers={**_bearer(), "X-Forwarded-Proto": "http"}
    )
    assert response.status_code == 302
    zeilen = _set_cookie_zeilen(response)
    assert len(zeilen) == 3
    for zeile in zeilen:
        assert "secure" not in zeile.lower()


async def test_einstieg_gross_klein(client, einlass_mit, mitglied):
    # In der Auskunft steht die Adresse gross geschrieben, in LearnHouse klein.
    einlass_mit(Auskunft("erlaubt", "member:m-1", False, "ADA@EXAMPLE.INVALID"))
    response = await client.get(PFAD, headers=_bearer())
    assert response.status_code == 302
    _cookie_zeile(response, JWT_COOKIE_NAME)


async def test_einstieg_mfa(client, db, erlaubt, mitglied):
    now = str(datetime.now())
    db.add(
        UserMFA(
            user_id=mitglied.id,
            secret_encrypted="ciphertext",
            confirmed_at=now,
            creation_date=now,
            update_date=now,
        )
    )
    await db.commit()
    response = await client.get(PFAD, params={"weiter": "/kurse"}, headers=_bearer())
    assert response.status_code == 302
    ort = response.headers["location"]
    # /login ist der Anmeldepfad der Web-Oberflaeche; /auth/login waere dort 404.
    assert ort.startswith(f"{WEB_URL}/login?mfa_token=")
    assert "redirect_to=%2Fkurse" in ort
    zeilen = _set_cookie_zeilen(response)
    assert not any(z.startswith(JWT_COOKIE_NAME + "=") for z in zeilen)
    assert not any(z.startswith(JWT_REFRESH_COOKIE_NAME + "=") for z in zeilen)
    # Eine alte Marke wuerde /login auf /home umleiten und das mfa_token verlieren.
    assert len(zeilen) == 1
    marke = _cookie_zeile(response, "LH_session").lower()
    assert "max-age=0" in marke
    assert "path=/" in marke
    assert "samesite=lax" in marke
    assert "secure" not in marke
    _kopf_pruefen(response)


async def test_einstieg_mfa_ueber_https_marke_secure(https_client, db, erlaubt, mitglied):
    now = str(datetime.now())
    db.add(
        UserMFA(
            user_id=mitglied.id,
            secret_encrypted="ciphertext",
            confirmed_at=now,
            creation_date=now,
            update_date=now,
        )
    )
    await db.commit()
    response = await https_client.get(PFAD, headers=_bearer())
    assert response.status_code == 302
    marke = _cookie_zeile(response, "LH_session").lower()
    assert "max-age=0" in marke
    assert "secure" in marke


async def test_einstieg_zwei_konten_nur_gross_klein_403(client, db, erlaubt, mitglied):
    # Zwei Konten, deren Adressen sich nur in Gross- und Kleinschreibung unterscheiden:
    # keins wird beliebig gewaehlt.
    db.add(
        User(
            id=32,
            username="ada2",
            first_name="Ada",
            last_name="Zwei",
            email="Ada@Example.Invalid",
            password="hashed_password",
            user_uuid="user_ada2",
            email_verified=True,
            creation_date=str(datetime.now()),
            update_date=str(datetime.now()),
        )
    )
    await db.commit()
    response = await client.get(PFAD, headers=_bearer())
    _seite_pruefen(response, 403)
    assert "noch kein Konto" in response.text


async def test_einstieg_fehler_ohne_daten_im_log(client, erlaubt, mitglied, caplog):
    caplog.set_level(logging.DEBUG)
    with patch.object(
        einstieg_router, "resolve_org", side_effect=RuntimeError(f"kaputt {EMAIL}")
    ):
        response = await client.get(PFAD, headers=_bearer())
    _seite_pruefen(response, 500)
    texte = _log_texte(caplog)
    assert EMAIL not in texte
    assert AUSWEIS not in texte


async def test_einstieg_kein_ausweis_im_log(client, einlass_mit, mitglied, caplog):
    caplog.set_level(logging.DEBUG)
    for auskunft in (
        Auskunft("erlaubt", "member:m-1", False, EMAIL),
        Auskunft("erlaubt", "member:m-1", False, ""),
        Auskunft("unbekannt"),
        Auskunft("bereich_fehlt", "member:m-1", False, EMAIL),
        Auskunft("nicht_erreichbar"),
    ):
        einlass_mit(auskunft)
        await client.get(PFAD, headers=_bearer())
    texte = _log_texte(caplog)
    assert "vibemind-einstieg" in texte
    assert AUSWEIS not in texte
    assert EMAIL not in texte
    assert EMAIL.split("@")[0] + "@" not in texte
