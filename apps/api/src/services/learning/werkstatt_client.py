"""Requests to learning-api for the course page: what is in the Werkstatt, and changing it there.

Every request carries the shared service key and the ``actor_id`` of a person this server has checked;
who may do what is decided before (``kursseite.kurszugang``), Learning gets no role."""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Collection
from dataclasses import dataclass
from itertools import batched
from typing import Any

import httpx

from src.services.learning.person_token import KEY_ENV

logger = logging.getLogger(__name__)

URL_ENV = "LEARNING_RETRIEVAL_SERVICE_URL"  # learning-api, already configured for retrieval
_VORSATZ = "/api/v1/kursseite"
_KEY_MIN_LENGTH = 32

NICHT_ERREICHBAR = "werkstatt_nicht_erreichbar"
ANTWORT_UNGUELTIG = "werkstatt_antwort_ungueltig"
KURS_UNBEKANNT = "kurs_unbekannt"
ZU_GROSS = "zu_gross"
KEIN_BILD = "kein_bild"
_KONFLIKT = "konflikt"
# What the browser may learn about a refusal; anything else means the Werkstatt is not usable now.
_BEKANNT = {
    404: frozenset({
        KURS_UNBEKANNT, "aufgabe_unbekannt", "fassung_unbekannt", "nicht_veroeffentlicht", "runde_unbekannt",
        "auswahl_unbekannt", "freigabe_unbekannt",
    }),
    409: frozenset({
        _KONFLIKT, "schon_uebernommen", "wird_gebaut", "zu_viele_wartend", "runde_offen",
        "runde_nicht_wiederholbar", "schon_gewaehlt", "freigabe_ueberholt", "freigabe_abgelaufen",
        "freigabe_gleichzeitig",
    }),
    413: frozenset({ZU_GROSS}),
    422: frozenset({"rechte_fehlen", "bild_unbekannt", KEIN_BILD, "zu_viele_punkte", "learnhouse_abgelehnt"}),
    502: frozenset({"entwurf_nicht_lesbar"}),
    503: frozenset({"pruefung_nicht_moeglich"}),
}

BESTAND_TIMEOUT_S = 3.0
_BESTAND_BLOCK = 500  # as many as Learning takes at once


class WerkstattFehler(Exception):
    """Learning's refusal as it may be passed on; its message stays here."""

    def __init__(self, status: int, code: str, daten: dict[str, Any] | None = None) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.daten = daten or {}


@dataclass(frozen=True)
class Bestand:
    """Learning ``course_id`` of the courses in the Werkstatt, and of those that could be taken over."""

    werkstatt: frozenset[str]
    uebernehmbar: frozenset[str]


def _nicht_erreichbar(grund: object) -> WerkstattFehler:
    logger.warning("werkstatt not reachable: %s", grund)
    return WerkstattFehler(503, NICHT_ERREICHBAR)


def _json(response: httpx.Response) -> dict[str, Any] | None:
    try:
        inhalt = response.json()
    except ValueError:
        return None
    return inhalt if isinstance(inhalt, dict) else None


def _abgelehnt(response: httpx.Response) -> WerkstattFehler:
    inhalt = _json(response) or {}
    code = inhalt.get("code")
    if not isinstance(code, str) or code not in _BEKANNT.get(response.status_code, ()):
        return _nicht_erreichbar(response.status_code)
    if code != _KONFLIKT:
        return WerkstattFehler(response.status_code, code)
    neueste = inhalt.get("neueste")
    return WerkstattFehler(response.status_code, code, {"neueste": neueste if type(neueste) is int else None})


async def werkstatt(
    method: str,
    pfad: str,
    *,
    actor: str,
    json: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
    content: bytes | None = None,
    content_type: str | None = None,
    timeout: float = 60.0,
) -> Any:
    """Learning's answer (a JSON object), or ``WerkstattFehler``.

    ``pfad`` is below ``/api/v1/kursseite`` and made of checked ids only. ``content`` goes out as it is, with
    its ``content_type``, in place of ``json``."""
    key = os.environ.get(KEY_ENV, "")
    if len(key) < _KEY_MIN_LENGTH:
        raise _nicht_erreichbar("no service key configured")
    basis = os.environ.get(URL_ENV, "http://learning-api:8090").rstrip("/")
    koepfe = {"X-LearnHouse-Learning-Service-Key": key, "X-Learning-Actor": actor}
    if content_type is not None:
        koepfe["Content-Type"] = content_type
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.request(
                method, f"{basis}{_VORSATZ}{pfad}", headers=koepfe, json=json, content=content, params=params
            )
    except (httpx.HTTPError, httpx.InvalidURL) as fehler:
        raise _nicht_erreichbar(type(fehler).__name__) from None
    if response.status_code not in (200, 201):
        raise _abgelehnt(response)
    inhalt = _json(response)
    if inhalt is None:
        raise _nicht_erreichbar("answer is no JSON object")
    return inhalt


def _kennungen(antwort: dict[str, Any], feld: str) -> list[str]:
    werte = antwort.get(feld)
    if not isinstance(werte, list) or not all(isinstance(wert, str) for wert in werte):
        raise _nicht_erreichbar(f"no usable {feld}")
    return werte


async def bestand(course_ids: Collection[str], *, actor: str) -> Bestand | None:
    """Which of these courses are in the Werkstatt or could be taken over; ``None``: Learning did not say.

    A list waits for this, so all of it together takes at most ``BESTAND_TIMEOUT_S``."""
    in_werkstatt: set[str] = set()
    uebernehmbar: set[str] = set()
    try:
        async with asyncio.timeout(BESTAND_TIMEOUT_S):
            for block in batched(course_ids, _BESTAND_BLOCK):
                antwort = await werkstatt(
                    "POST", "/bestand", actor=actor, json={"course_ids": list(block)}, timeout=BESTAND_TIMEOUT_S
                )
                in_werkstatt.update(_kennungen(antwort, "werkstatt"))
                uebernehmbar.update(_kennungen(antwort, "uebernehmbar"))
    except WerkstattFehler:
        return None
    except TimeoutError:
        logger.warning("werkstatt not reachable: no answer in time")
        return None
    return Bestand(werkstatt=frozenset(in_werkstatt), uebernehmbar=frozenset(uebernehmbar))
