"""Tests for src/services/auth/vibemind_einstieg.py (Bausteine des Einstiegs ueber VibeMind)."""

from src.services.auth import vibemind_einstieg
from src.services.auth.vibemind_einstieg import (
    einlass,
    einstellungen_lesen,
    weiter_pfad,
)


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


def test_adresse_nie_aus_dem_ausweis():
    # Die Adresse kommt nur aus der Auskunft des Zugangsdienstes (Auskunft.mail).
    assert not hasattr(vibemind_einstieg, "email_aus_ausweis")
    assert not hasattr(vibemind_einstieg, "_nutzlast")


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
