"""Tests for src/services/auth/vibemind_einstieg.py (Bausteine des Einstiegs ueber VibeMind)."""

import base64
import json

from src.services.auth import vibemind_einstieg
from src.services.auth.vibemind_einstieg import (
    einlass,
    einstellungen_lesen,
    email_aus_ausweis,
    weiter_pfad,
)


def _b64(daten: bytes) -> str:
    return base64.urlsafe_b64encode(daten).rstrip(b"=").decode("ascii")


def _ausweis(nutzlast: dict) -> str:
    kopf = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    return f"{kopf}.{_b64(json.dumps(nutzlast).encode())}.{_b64(b'sig')}"


def test_einstellungen_aus_wenn_leer():
    e = einstellungen_lesen({})
    assert e.an is False
    assert e.org_slug == ""
    assert e.web_url == ""


def test_einstellungen_an():
    e = einstellungen_lesen(
        {
            "LEARNHOUSE_VIBEMIND_EINSTIEG": " AN ",
            "LEARNHOUSE_VIBEMIND_ORG_SLUG": "acme",
            "LEARNHOUSE_VIBEMIND_WEB_URL": "http://web.example.invalid:13000/",
        }
    )
    assert e.an is True
    assert e.org_slug == "acme"
    assert e.web_url == "http://web.example.invalid:13000"


def test_web_url_nur_http():
    for roh in ("javascript:alert(1)", "ftp://x"):
        assert einstellungen_lesen({"LEARNHOUSE_VIBEMIND_WEB_URL": roh}).web_url == ""


def test_email_nur_fuer_dasselbe_mitglied():
    wert = _ausweis({"sub": "u-1", "email": "Ada@Example.Invalid"})
    assert email_aus_ausweis(wert, "member:u-1") == "ada@example.invalid"
    assert email_aus_ausweis(wert, "member:u-2") is None
    assert email_aus_ausweis(wert, "key:u-1") is None


def test_email_kaputter_ausweis():
    assert email_aus_ausweis("x", "member:u-1") is None
    assert email_aus_ausweis("a.b.c", "member:u-1") is None
    assert email_aus_ausweis(_ausweis({"sub": "u-1"}), "member:u-1") is None
    assert email_aus_ausweis(_ausweis({"sub": "u-1", "email": ""}), "member:u-1") is None


def test_weiter_nur_pfad():
    assert weiter_pfad(None) == "/"
    assert weiter_pfad("/kurse") == "/kurse"
    assert weiter_pfad("//example.invalid") == "/"
    assert weiter_pfad("/\\example.invalid") == "/"
    assert weiter_pfad("https://example.invalid") == "/"
    assert weiter_pfad("kurse") == "/"


def test_einlass_einmal_je_prozess(monkeypatch):
    monkeypatch.setattr(vibemind_einstieg, "_einlass", None)
    monkeypatch.setenv("VIBEMIND_ZUGANG_ORGANISATION", "acme")
    erster = einlass()
    assert einlass() is erster
    assert erster.einstellungen.dienst == "learnhouse"
    assert erster.einstellungen.organisation == "acme"
