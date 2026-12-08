"""Bausteine des Einstiegs ueber VibeMind.

Die VibeMind-App meldet einen Nutzer bei LearnHouse mit ihrem eigenen Ausweis an (dem
Anmelde-Token der App) statt mit einem Magic-Link per E-Mail. Der Einstieg selbst (Router)
baut auf diesen Bausteinen auf:

* :func:`einstellungen_lesen` liest Schalter, Organisation und Ziel der Weiterleitung;
* :func:`weiter_pfad` laesst als Ziel nur einen Pfad auf der eigenen Web-Oberflaeche zu;
* :func:`einlass` liefert die Pruefung (``vibemind_einlass.Einlass``) einmal je Prozess.

Die E-Mail-Adresse, nach der das Konto gesucht wird, kommt allein aus der Auskunft des
Zugangsdienstes (``Auskunft.mail``, die hinterlegte Adresse des Mitglieds). Die Adresse im
Ausweis wird nicht gelesen: Der Nutzer kann sie in VibeMind ohne Bestaetigung aendern.

Nichts hier schreibt einen Ausweis, eine E-Mail-Adresse oder eine Adresse in ein Log.
"""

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
