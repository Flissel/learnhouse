"""Bausteine des Einstiegs ueber VibeMind.

Die VibeMind-App meldet einen Nutzer bei LearnHouse mit ihrem eigenen Ausweis an (dem
Anmelde-Token der App) statt mit einem Magic-Link per E-Mail. Der Einstieg selbst (Router)
baut auf diesen Bausteinen auf:

* :func:`einstellungen_lesen` liest Schalter, Organisation und Ziel der Weiterleitung;
* :func:`email_aus_ausweis` holt die E-Mail-Adresse aus einem Ausweis, den die Auskunft des
  Zugangsdienstes schon bestaetigt hat;
* :func:`weiter_pfad` laesst als Ziel nur einen Pfad auf der eigenen Web-Oberflaeche zu;
* :func:`einlass` liefert die Pruefung (``vibemind_einlass.Einlass``) einmal je Prozess.

Nichts hier schreibt einen Ausweis, eine E-Mail-Adresse oder eine Adresse in ein Log.
"""

import base64
import binascii
import json
import os
import threading
import urllib.parse
from dataclasses import dataclass
from typing import Mapping, Optional

from src.services.auth import vibemind_einlass

DIENST = "learnhouse"
_PFAD_MAX = 2048


@dataclass(frozen=True)
class EinstiegEinstellungen:
    an: bool        # nur bei LEARNHOUSE_VIBEMIND_EINSTIEG=an
    org_slug: str   # Kurzname der LearnHouse-Organisation; "" wenn leer
    web_url: str    # Ursprung der Web-Oberflaeche ohne "/" am Ende; "" wenn leer oder ungueltig


def _web_url(roh: str) -> str:
    text = roh.strip()
    if not text:
        return ""
    try:
        teile = urllib.parse.urlsplit(text)
        host = teile.hostname or ""
        teile.port  # wirft bei einem Port, der keine Zahl ist
    except ValueError:
        return ""
    if teile.scheme not in ("http", "https") or not host:
        return ""
    return urllib.parse.urlunsplit((teile.scheme, teile.netloc, teile.path.rstrip("/"), "", ""))


def einstellungen_lesen(env: Mapping[str, str]) -> EinstiegEinstellungen:
    """Liest die Einstellungen des Einstiegs. Falsches wird leer bzw. aus, nie geraten."""
    return EinstiegEinstellungen(
        an=(env.get("LEARNHOUSE_VIBEMIND_EINSTIEG") or "").strip().lower() == "an",
        org_slug=(env.get("LEARNHOUSE_VIBEMIND_ORG_SLUG") or "").strip(),
        web_url=_web_url(env.get("LEARNHOUSE_VIBEMIND_WEB_URL") or ""),
    )


def _nutzlast(wert: str) -> Optional[dict]:
    teile = wert.split(".")
    if len(teile) != 3 or not teile[1]:
        return None
    stueck = teile[1]
    try:
        roh = base64.urlsafe_b64decode(stueck + "=" * (-len(stueck) % 4))
        daten = json.loads(roh.decode("utf-8"))
    except (binascii.Error, ValueError):  # UnicodeDecodeError und JSONDecodeError sind ValueError
        return None
    return daten if isinstance(daten, dict) else None


def email_aus_ausweis(wert: str, subjekt: str) -> Optional[str]:
    """E-Mail-Adresse aus dem Ausweis, in Kleinbuchstaben, oder ``None``.

    Prueft die Signatur NICHT: Die Auskunft des Zugangsdienstes hat genau diesen Wert schon
    bestaetigt und ``subjekt`` geliefert. Die Adresse gilt nur, wenn ``subjekt`` dasselbe
    Mitglied nennt wie ``sub`` im Ausweis. Wirft nie.
    """
    if not isinstance(wert, str) or not isinstance(subjekt, str):
        return None
    if not wert or len(wert) > vibemind_einlass.WERT_MAX:
        return None
    daten = _nutzlast(wert)
    if daten is None:
        return None
    sub = daten.get("sub")
    email = daten.get("email")
    if not isinstance(sub, str) or not sub or subjekt != f"member:{sub}":
        return None
    if not isinstance(email, str):
        return None
    email = email.strip()
    if not email or "@" not in email:
        return None
    return email.lower()


def weiter_pfad(roh: Optional[str]) -> str:
    """Nur ein Pfad, der mit ``/`` beginnt und nicht mit ``//`` oder ``/\\``; sonst ``/``.

    Steuerzeichen (die ein Browser aus Adressen entfernt) und uebergrosse Werte werden
    ebenfalls zu ``/``.
    """
    if not isinstance(roh, str) or not roh.startswith("/") or len(roh) > _PFAD_MAX:
        return "/"
    if roh.startswith("//") or roh.startswith("/\\"):
        return "/"
    if any(ord(z) < 0x20 or ord(z) == 0x7F for z in roh):
        return "/"
    return roh


_einlass: Optional[vibemind_einlass.Einlass] = None
_einlass_sperre = threading.Lock()


def einlass() -> vibemind_einlass.Einlass:
    """Die Pruefung des Einstiegs, einmal je Prozess aus ``os.environ`` (Dienst ``learnhouse``)."""
    global _einlass
    if _einlass is None:
        with _einlass_sperre:
            if _einlass is None:
                _einlass = vibemind_einlass.Einlass(
                    vibemind_einlass.einstellungen_lesen(os.environ, DIENST)
                )
    return _einlass
