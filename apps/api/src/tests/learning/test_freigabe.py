"""Releasing a course from its page: who may, what Learning is asked, and what of its answer passes."""

from __future__ import annotations

import copy
import json
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import select

# Imported at collection, see test_verwaltung_routen.
import src.routers.learning.freigabe  # noqa: F401
from src.db.courses.courses import Course
from src.db.organizations import Organization
from src.db.users import APITokenUser, SuperadminAPITokenUser
from src.security.session_context import SessionProvenance, set_session_provenance
from src.services.learning.kursverwaltung import wer_sieht
from src.services.learning.sichtbarkeit import SICHT_ALLE, SICHT_BESTIMMTE, sicht_setzen
from src.services.learning.verwaltung import NICHT_ERLAUBT, Verweigert
from src.tests.learning.test_bootstrap import SERVICE_HEADER, SERVICE_KEY
from src.tests.learning.test_gespraech import _objekte
from src.tests.learning.test_kursleitung import KURS_B, _ohne_nebenwirkungen, leute  # noqa: F401  (fixtures)
from src.tests.learning.test_kursseite import (
    AUFGABE,
    BASIS,
    KURS_ID,
    NICHT_ERREICHBAR,
    _belegte_verbindungen,
    _ersetzen,
    _kennungen,
    _Learning,
)
from src.tests.learning.test_kursverwaltung import A, _gruppe
from src.tests.learning.test_sichtbarkeit import (  # noqa: F401  (fixtures)
    KURS,
    NUR_SSO,
    _ohne_sitzungsherkunft,
    _regel,
    kurs,
)
from src.tests.learning.test_verwaltung_routen import _client, _Wer, lernmodus  # noqa: F401  (fixture)

FREIGABE = "55555555-5555-4555-8555-555555555555"
FOLGE = [{"kapitel": "Anfang", "aufgaben": ["Erste", "Zweite"]}]
# The example of the contract, with every kind of change; ``sichtbar`` is not Learning's.
VERGLEICH = {
    "freigabe_id": FREIGABE, "nummer": 7, "gueltig_s": 600, "letzte": "2026-12-20T10:00:00+00:00",
    "freigebbar": True, "blockiert": False, "nichts_geaendert": False, "uebungen_fehlen": False,
    "titel": {"alt": "Kurs A", "neu": "Kurs A, neu"},
    "fach": {"alt": "terminal", "neu": "mathe"},
    "reihenfolge": {"vorher": FOLGE, "jetzt": [{"kapitel": "Anfang", "aufgaben": ["Zweite", "Erste"]}]},
    "aufgaben": [
        {"art": "neu", "task_id": AUFGABE, "titel": "Dritte", "nummer": 3, "kapitel": "Anfang",
         "fassung_alt": None, "fassung_neu": 1},
        {"art": "geaendert", "task_id": AUFGABE, "titel": "Erste", "nummer": 2, "kapitel": "Anfang",
         "fassung_alt": 2, "fassung_neu": 4},
        {"art": "textkorrektur", "task_id": AUFGABE, "titel": "Zweite", "nummer": 1, "kapitel": "Anfang",
         "fassung_alt": 1, "fassung_neu": 2},
        {"art": "geloescht", "task_id": AUFGABE, "titel": "Weg", "nummer": None, "kapitel": "Ende",
         "fassung_alt": 5, "fassung_neu": None},
    ],
    "unveraendert": 9,
    "lektionen_weg": [{"titel": "Alte Lektion", "zusammengefuehrt": False}],
    "code_regeln": [{"text": "Netzzugriff", "alt": "mit Frage", "neu": "nie"}],
    "befunde": [{"text": "Ein Hinweis", "blockiert": False, "task_id": AUFGABE}],
}
SICHTBAR = {
    "sichtbarkeit": None, "kundengruppen": [], "weitere_gruppen": [], "ohne_anmeldung": False, "veroeffentlicht": True}

# way: path, seconds to wait, Learning's status and answer, what the browser gets
WEGE: dict[str, tuple[str, float, int, dict[str, Any], dict[str, Any]]] = {
    "vergleichen": ("", 150.0, 201, VERGLEICH, {**VERGLEICH, "sichtbar": SICHTBAR}),
    "freigeben": (f"/{FREIGABE}/freigeben", 150.0, 200, *[{"nummer": 7, "uebungen_bereit": True}] * 2),
    "uebungen": ("/uebungen", 60.0, 200, *[{"uebungen_bereit": True}] * 2),
}


class _Freigabe(_Learning):
    """Answers each way as the contract says, unless ``antwort`` is set."""

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.antwort is not None:
            return super().__call__(request)
        self.anfragen.append(request)
        pfad = request.url.path.removeprefix(f"/api/v1/kursseite/{KURS_ID}/freigabe")
        for ende, _, status, antwort, _ in WEGE.values():
            if (request.method, pfad) == ("POST", ende):
                return httpx.Response(status, json=antwort)
        return httpx.Response(404, json={"detail": "Not Found"})


@pytest.fixture
def learning(lernmodus, monkeypatch) -> _Freigabe:  # noqa: F811
    monkeypatch.setenv("LEARNING_RETRIEVAL_SERVICE_URL", "http://learning-api:8090/")
    learning = _Freigabe()
    _ersetzen(monkeypatch, learning)
    return learning


async def _ruf(client, weg: str, uuid: str = KURS, koerper: Any = None, **kwargs) -> httpx.Response:
    return await client.post(
        f"{BASIS}/{uuid}/werkstatt/freigabe{WEGE[weg][0]}", json={} if koerper is None else koerper, **kwargs)


async def _alle(client, uuid: str = KURS) -> dict[str, int]:
    return {weg: (await _ruf(client, weg, uuid)).status_code for weg in WEGE}


ERLAUBT = {weg: status for weg, (_, _, status, *_) in WEGE.items()}


def _ueberall(status: int) -> dict[str, int]:
    return dict.fromkeys(WEGE, status)


@pytest.fixture
async def als_admin(db, leute, kurs, learning) -> AsyncIterator[httpx.AsyncClient]:  # noqa: F811
    wer = _Wer()
    wer.user = leute["admin"]
    async with _client(db, wer) as client:
        yield client


# --- Who may do what ---------------------------------------------------------------------------


async def test_rechte_je_person_und_weg(db, leute, kurs, learning) -> None:  # noqa: F811
    personen = {
        **leute, "abgemeldet": None, "schluessel": APITokenUser(org_id=1, created_by_user_id=22),
        "root_schluessel": SuperadminAPITokenUser(id=21, created_by_user_id=21),
    }
    erwartet = {
        "root": ERLAUBT, "admin": ERLAUBT, "leitung": _ueberall(403), "abgemeldet": _ueberall(401),
        "schluessel": _ueberall(403), "root_schluessel": _ueberall(403),
    }
    wer = _Wer()
    async with _client(db, wer) as client:
        for name, person in personen.items():
            wer.user = person
            learning.anfragen.clear()
            assert await _alle(client) == erwartet.get(name, _ueberall(404)), name
            assert len(learning.anfragen) == (len(WEGE) if name in ("root", "admin") else 0), name
            if name not in erwartet:  # not even a bad body tells her that there is such a course
                for weg in WEGE:
                    antwort = await _ruf(client, weg, koerper={"x": 1})
                    assert (antwort.status_code, antwort.json()) == (404, {"detail": "Not Found"}), (name, weg)
        wer.user = leute["leitung"]
        for weg in WEGE:
            assert (await _ruf(client, weg)).json() == {"detail": NICHT_ERLAUBT}, weg
        wer.user = leute["root"]
        learning.anfragen.clear()
        assert await _alle(client, f"course_{uuid4()}") == _ueberall(404)
        assert learning.anfragen == []
    assert set(await _kennungen(db)) == {leute["admin"].id}


async def test_in_der_demo_gibt_nur_root_frei(db, leute, kurs, learning) -> None:  # noqa: F811
    (await db.get(Organization, 1)).is_demo = True
    await db.commit()
    wer = _Wer()
    async with _client(db, wer) as client:
        for name in ("admin", "leitung"):
            wer.user = leute[name]
            assert await _alle(client) == _ueberall(403), name
        assert learning.anfragen == []
        wer.user = leute["root"]
        assert await _alle(client) == ERLAUBT


@pytest.mark.parametrize("regel, code", [
    ({}, "MFA_REQUIRED_BY_ORG"), ({"security": NUR_SSO}, "AUTH_METHOD_NOT_ALLOWED")])
async def test_anmelderegeln_des_anbieters_gelten(db, als_admin, learning, regel, code) -> None:
    await _regel(db, 1, **regel)
    set_session_provenance(SessionProvenance(amr="password", org_id=1))
    for weg in WEGE:
        antwort = await _ruf(als_admin, weg)
        assert (antwort.status_code, antwort.json()["detail"]["code"]) == (403, code), weg
    assert learning.anfragen == []


async def test_wege_gibt_es_nur_im_lernmodus(als_admin, learning, monkeypatch) -> None:
    monkeypatch.delenv("LEARNHOUSE_LOCAL_LEARNING_MODE")
    assert await _alle(als_admin) == _ueberall(404)
    assert learning.anfragen == []


# --- What goes to Learning -----------------------------------------------------------------------


async def test_jeder_weg_trifft_seinen_weg_in_learning(als_admin, learning) -> None:
    als_admin.headers.update({SERVICE_HEADER: "x" * 40, "X-Learning-Actor": "jemand-anderes", "Cookie": "s=geheim"})
    await _alle(als_admin)
    basis = f"http://learning-api:8090/api/v1/kursseite/{KURS_ID}/freigabe"
    assert [(a.method, str(a.url)) for a in learning.anfragen] == [
        ("POST", basis + pfad) for pfad, *_ in WEGE.values()]
    for (_, warten, *_), anfrage in zip(WEGE.values(), learning.anfragen, strict=True):
        assert json.loads(anfrage.content) == {}  # the person is in the header only
        assert anfrage.headers[SERVICE_HEADER] == SERVICE_KEY
        assert anfrage.headers["X-Learning-Actor"] == "lh-1-user_admin-a"
        assert "cookie" not in anfrage.headers
        assert set(anfrage.extensions["timeout"].values()) == {warten}


async def test_unklares_erreicht_learning_nicht(als_admin, learning) -> None:
    basis = f"{BASIS}/{KURS}/werkstatt/freigabe"
    for weg in WEGE:
        for koerper in ({"person_ref": "jemand"}, {"freigabe_id": FREIGABE}, {"course_id": KURS_ID}, [], "x"):
            assert (await _ruf(als_admin, weg, koerper=koerper)).status_code == 422, (weg, koerper)
        assert (await als_admin.post(basis + WEGE[weg][0])).status_code == 422, weg  # no body at all
    assert (await als_admin.post(f"{basis}/x/freigeben", json={})).status_code == 422
    assert (await als_admin.post(f"{basis}/..%2Fuebungen/freigeben", json={})).status_code == 404
    assert learning.anfragen == []
    # Another spelling of the same uuid goes on in the one Learning knows.
    assert (await als_admin.post(f"{basis}/{UUID(FREIGABE).hex}/freigeben", json={})).status_code == 200
    assert learning.anfragen[0].url.path.endswith(f"/freigabe/{FREIGABE}/freigeben")


async def test_keine_verbindung_waehrend_learning_gefragt_wird(
    db, engine, leute, kurs, learning, monkeypatch  # noqa: F811
) -> None:
    """Learning calls this API itself while it releases."""
    belegt: list[int] = []
    wer = _Wer()
    with _belegte_verbindungen(engine) as offen:
        def antworten(request: httpx.Request) -> httpx.Response:
            belegt.append(len(offen))
            return learning(request)

        _ersetzen(monkeypatch, antworten)
        async with _client(db, wer) as client:
            for name in ("root", "admin"):
                await db.close()
                await db.execute(select(Course.id))
                assert offen  # the count does see one that is held
                wer.user = leute[name]
                assert await _alle(client) == ERLAUBT, name
    assert belegt == [0] * 2 * len(WEGE)


# --- Who sees the course ---------------------------------------------------------------------------


@pytest.mark.parametrize("sicht, kunden, public, published", [
    (None, (), False, True),
    (None, (), True, True),
    (SICHT_ALLE, (), False, True),
    (SICHT_BESTIMMTE, (), False, False),
    (SICHT_BESTIMMTE, ("Musterkunde", "Beispielkunde"), False, True),
    (SICHT_BESTIMMTE, ("Musterkunde",), True, False),
])
async def test_sichtbar_wie_in_der_kursverwaltung(
    db, kurs, als_admin, learning, sicht, kunden, public, published  # noqa: F811
) -> None:
    for name in kunden:
        await _gruppe(db, name, KURS)
    for name in ("Montag", "Dienstag"):  # no customers, but they read the course all the same
        await _gruppe(db, name, KURS, kunde=False)
    if sicht is not None:
        await sicht_setzen(db, kurs.id, sicht, None)
    kurs.public, kurs.published = public, published
    await db.commit()
    learning.antwort = httpx.Response(201, json={**VERGLEICH, "sichtbar": {
        "sichtbarkeit": "von Learning", "kundengruppen": ["von Learning"], "weitere_gruppen": ["von Learning"],
        "ohne_anmeldung": not public, "veroeffentlicht": not published}})

    antwort = (await _ruf(als_admin, "vergleichen")).json()
    assert antwort["sichtbar"] == {
        "sichtbarkeit": sicht, "kundengruppen": sorted(kunden), "weitere_gruppen": ["Dienstag", "Montag"],
        "ohne_anmeldung": public, "veroeffentlicht": published}
    learning.antwort = httpx.ConnectError("x")
    zeile = next(z for z in (await als_admin.get(BASIS, params=A)).json() if z["course_uuid"] == KURS)
    assert antwort["sichtbar"] == {
        **{feld: zeile[feld] for feld in ("sichtbarkeit", "kundengruppen", "veroeffentlicht")},
        "weitere_gruppen": ["Dienstag", "Montag"],
        "ohne_anmeldung": zeile["ohne_anmeldung"] or zeile["spaeter_ohne_anmeldung"]}
    assert "weitere_gruppen" not in zeile


async def test_wer_sieht_nennt_nur_die_gruppen_dieses_kurses(db, leute, kurs) -> None:  # noqa: F811
    await _gruppe(db, "Musterkunde", KURS_B)
    await _gruppe(db, "Montag", KURS_B, kunde=False)
    sichtbar = await wer_sieht(db, KURS)
    assert (sichtbar.kundengruppen, sichtbar.weitere_gruppen) == ([], [])


async def test_inzwischen_geloeschter_kurs_ist_404(als_admin, learning, monkeypatch) -> None:
    async def geloescht(*_: Any) -> None:
        raise Verweigert()

    monkeypatch.setattr("src.routers.learning.freigabe.wer_sieht", geloescht)
    antwort = await _ruf(als_admin, "vergleichen")
    assert (antwort.status_code, antwort.json()) == (404, {"detail": "Not Found"})
    assert learning.anfragen == []


# --- What comes back -----------------------------------------------------------------------------


async def test_antworten_kommen_unveraendert_durch(als_admin, learning) -> None:
    for weg, (_, _, status, _, erwartet) in WEGE.items():
        antwort = await _ruf(als_admin, weg)
        assert (antwort.status_code, antwort.json()) == (status, erwartet), weg


async def test_vergleich_ohne_aenderungen(als_admin, learning) -> None:
    leer = {**VERGLEICH, "letzte": None, "titel": None, "fach": None, "reihenfolge": None, "aufgaben": [],
            "lektionen_weg": [], "code_regeln": [], "befunde": [], "freigebbar": False, "nichts_geaendert": True}
    learning.antwort = httpx.Response(201, json=leer)
    antwort = await _ruf(als_admin, "vergleichen")
    assert (antwort.status_code, antwort.json()) == (201, {**leer, "sichtbar": SICHTBAR})


async def test_unbekannte_felder_kommen_nicht_durch(als_admin, learning) -> None:
    for weg, (_, _, status, vorlage, erwartet) in WEGE.items():
        antwort = copy.deepcopy(vorlage)
        for objekt in list(_objekte(antwort)):
            objekt.update(approval_ref="lh-1-user_admin-a", manifest=["intern"])
        learning.antwort = httpx.Response(status, json=antwort)
        gelesen = await _ruf(als_admin, weg)
        assert (gelesen.status_code, gelesen.json()) == (status, erwartet), weg


def _darf_null_sein(objekt: dict[str, Any], feld: str) -> bool:
    if "art" in objekt:
        return (objekt["art"], feld) in {("geloescht", "nummer"), ("geloescht", "fassung_neu"), ("neu", "fassung_alt")}
    return feld in ({"letzte", "titel", "fach", "reihenfolge"} if "freigabe_id" in objekt else
                    {"task_id"} if "blockiert" in objekt else set())


async def test_fehlende_leere_und_falsche_felder(als_admin, learning, caplog) -> None:
    """Every field must be there, null only where the contract says so, and nothing is converted."""
    ungueltig = (502, {"detail": {"code": "werkstatt_antwort_ungueltig"}})
    faelle = 0
    for weg, (_, _, status, vorlage, _) in WEGE.items():
        for stelle, objekt in enumerate(_objekte(vorlage)):
            for feld in objekt:
                for fall in ("fehlt", "null", "falsch"):
                    antwort = copy.deepcopy(vorlage)
                    ziel = list(_objekte(antwort))[stelle]
                    if fall == "fehlt":
                        del ziel[feld]
                    else:
                        ziel[feld] = None if fall == "null" else {"x": "Geheimtext"}
                    learning.antwort = httpx.Response(status, json=antwort)
                    gelesen = await _ruf(als_admin, weg)
                    if fall == "null" and _darf_null_sein(objekt, feld):
                        assert gelesen.status_code == status, (weg, stelle, feld)
                    else:
                        assert (gelesen.status_code, gelesen.json()) == ungueltig, (weg, stelle, feld, fall)
                    faelle += 1
    assert faelle > 150
    for aenderung in ({"nummer": "7"}, {"gueltig_s": True}, {"freigebbar": 1}, {"blockiert": "false"}):
        learning.antwort = httpx.Response(201, json={**VERGLEICH, **aenderung})
        gelesen = await _ruf(als_admin, "vergleichen")
        assert (gelesen.status_code, gelesen.json()) == ungueltig, aenderung
    for text in ("Geheimtext", "Ein Hinweis", SERVICE_KEY, "user_admin-a"):  # the log names fields only
        assert text not in caplog.text


@pytest.mark.parametrize("status, code", [
    (404, "kurs_unbekannt"), (404, "freigabe_unbekannt"), (409, "freigabe_ueberholt"),
    (409, "freigabe_abgelaufen"), (409, "freigabe_gleichzeitig"), (503, "pruefung_nicht_moeglich"),
    (422, "learnhouse_abgelehnt"),
])
async def test_bekannte_fehler_kommen_mit_ihrem_code(als_admin, learning, status, code) -> None:
    learning.fehler(status, code, approval_ref="lh-1-user_admin-a")
    for weg in WEGE:
        antwort = await _ruf(als_admin, weg)
        assert (antwort.status_code, antwort.json()) == (status, {"detail": {"code": code}}), weg


@pytest.mark.parametrize("antwort", [
    httpx.Response(404, json={"detail": "Not Found"}),
    httpx.Response(404, json={"code": "learnhouse_kurs_unbekannt"}),
    httpx.Response(409, json={"code": "freigabe_unbekannt"}),  # a known code under another status
    httpx.Response(422, json={"code": "freigabe_blockiert"}),
    httpx.Response(500, json={"code": "pruefung_nicht_moeglich"}),
    httpx.Response(502, json={"code": "learnhouse_fehler"}),
    httpx.Response(502, json={"code": "learnhouse_abgelehnt"}),
    httpx.Response(502, json={"code": "pruefung_nicht_moeglich"}),
    httpx.Response(503, json={"code": "dependency_unavailable"}),
    httpx.Response(503, text="<html>"),
    httpx.Response(504, text="<html>"),
    httpx.Response(200, text="<html>"),
    httpx.ConnectError("x"),
    httpx.ReadTimeout("x"),
], ids=str)
async def test_alles_andere_ist_nicht_erreichbar(als_admin, learning, antwort) -> None:
    learning.antwort = antwort
    for weg in WEGE:
        gelesen = await _ruf(als_admin, weg)
        assert (gelesen.status_code, gelesen.json()) == NICHT_ERREICHBAR, weg
    assert len(learning.anfragen) == len(WEGE)  # asked once each, never again by itself
