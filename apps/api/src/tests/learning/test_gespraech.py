"""The conversation about a course: who gets through to it, and what passes between browser and Learning."""

from __future__ import annotations

import copy
import json
from collections.abc import AsyncIterator, Iterator
from typing import Any
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import delete
from starlette.requests import ClientDisconnect

# Imported at collection, see test_verwaltung_routen.
import src.routers.learning.gespraech  # noqa: F401
from src.db.organizations import Organization
from src.db.user_organizations import UserOrganization
from src.db.users import APITokenUser, SuperadminAPITokenUser
from src.services.learning.verwaltung import NICHT_ERLAUBT
from src.tests.learning.test_bootstrap import SERVICE_HEADER, SERVICE_KEY
from src.tests.learning.test_kursleitung import _ohne_nebenwirkungen, leute  # noqa: F401  (fixtures)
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
from src.tests.learning.test_sichtbarkeit import (  # noqa: F401  (fixtures)
    KURS,
    _ohne_sitzungsherkunft,
    _regel,
    kurs,
)
from src.tests.learning.test_verwaltung_routen import _client, _Wer, lernmodus  # noqa: F401  (fixture)

RUNDE = "22222222-2222-4222-8222-222222222222"
NACHRICHT = "33333333-3333-4333-8333-333333333333"
AUSWAHL = "44444444-4444-4444-8444-444444444444"
ZEIT = "2026-12-29T12:00:00+00:00"
MB = 1024 * 1024
PNG = b"\x89PNG\r\n\x1a\nbild"

LAUF = {
    "agent": {"zustand": "bereit", "weiter_ab": None},
    "runde": {"id": RUNDE, "state": "laeuft", "text": "Ich sehe mir den Kurs an", "schritt": "Liest den Kurs",
              "stopp": False, "wartende": 1},
    "version": "7-3",
}
# The example of the contract, with all four kinds of message.
VERLAUF = {
    **LAUF,
    "aeltere": False,
    "nachrichten": [
        {"id": NACHRICHT, "art": "mensch", "text": "Bitte kürzer", "created_at": ZEIT, "task_id": AUFGABE,
         "bilder": [{"url": "https://medien.test/lernsequenz-medien/bild-0123456789abcdef.png", "titel": "Skizze"}],
         "runde": {"id": RUNDE, "state": "fertig", "fehler": None, "weiter_ab": None,
                   "aenderungen": [{"art": "fassung", "task_id": AUFGABE, "fassung": 4}]}},
        {"id": str(uuid4()), "art": "agent", "text": "Erledigt.", "created_at": ZEIT},
        {"id": str(uuid4()), "art": "ausformuliert", "created_at": ZEIT, "task_id": AUFGABE, "fassung": 1,
         "fehler": None},
        {"id": AUSWAHL, "art": "bildauswahl", "created_at": ZEIT, "task_id": AUFGABE, "gewaehlt": None,
         "treffer": [{"nummer": 1, "titel": "Ein Bild", "urheber": "Jemand", "lizenz": "CC BY 4.0",
                      "seite": "https://commons.wikimedia.org/wiki/File:X.png",
                      "vorschau_url": "https://upload.wikimedia.org/x.png"}]},
    ],
}
BILD = {"url": "https://medien.test/lernsequenz-medien/bild-0123456789abcdef.png", "width": 800, "height": 600,
        "beleg": "beleg.signiert"}
SENDEN = {"id": NACHRICHT, "text": "Bitte kürzer", "task_id": AUFGABE,
          "bilder": [{"beleg": "beleg.signiert", "titel": "Skizze"}], "rechte": True}
WAHL = {"id": NACHRICHT, "auswahl_id": AUSWAHL, "nummer": 1}

# way: method, path, what the browser sends, Learning's status and answer
WEGE: dict[str, tuple[str, str, dict[str, Any], int, dict[str, Any]]] = {
    "verlauf": ("GET", "", {}, 200, VERLAUF),
    "lauf": ("GET", "/lauf", {}, 200, LAUF),
    "bilder": ("POST", "/bilder", {"content": PNG, "headers": {"content-type": "image/png"}}, 201, BILD),
    "nachrichten": ("POST", "/nachrichten", {"json": SENDEN}, 201, {"runde_id": RUNDE}),
    "bildwahl": ("POST", "/bildwahl", {"json": WAHL}, 201, {"runde_id": RUNDE}),
    "nochmal": ("POST", f"/runden/{RUNDE}/nochmal", {"json": {}}, 201, {"runde_id": RUNDE}),
    "stopp": ("POST", f"/runden/{RUNDE}/stopp", {"json": {}}, 200, {}),
    "leeren": ("DELETE", "", {}, 200, {}),
}
MIT_INHALT = [weg for weg, (*_, antwort) in WEGE.items() if antwort]


class _Gespraech(_Learning):
    """Answers each way as the contract says, unless ``antwort`` is set."""

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.antwort is not None:
            return super().__call__(request)
        self.anfragen.append(request)
        pfad = request.url.path.removeprefix(f"/api/v1/kursseite/{KURS_ID}/gespraech")
        for method, ende, _, status, antwort in WEGE.values():
            if (method, ende) == (request.method, pfad):
                return httpx.Response(status, json=antwort)
        return httpx.Response(404, json={"detail": "Not Found"})


@pytest.fixture
def learning(lernmodus, monkeypatch) -> _Gespraech:  # noqa: F811
    monkeypatch.setenv("LEARNING_RETRIEVAL_SERVICE_URL", "http://learning-api:8090/")
    learning = _Gespraech()
    _ersetzen(monkeypatch, learning)
    return learning


async def _ruf(client, weg: str, uuid: str = KURS, **kwargs) -> httpx.Response:
    method, pfad, senden, *_ = WEGE[weg]
    return await client.request(method, f"{BASIS}/{uuid}/werkstatt/gespraech{pfad}", **(kwargs or senden))


async def _alle(client, uuid: str = KURS) -> dict[str, int]:
    return {weg: (await _ruf(client, weg, uuid)).status_code for weg in WEGE}


ERLAUBT = {weg: status for weg, (*_, status, _antwort) in WEGE.items()}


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
                antwort = await _ruf(client, "nachrichten", json={"id": "x"})
                assert (antwort.status_code, antwort.json()) == (404, {"detail": "Not Found"}), name
        wer.user = leute["leitung"]
        assert (await _ruf(client, "lauf")).json() == {"detail": NICHT_ERLAUBT}
        wer.user = leute["root"]
        assert await _alle(client, f"course_{uuid4()}") == _ueberall(404)
    assert set(await _kennungen(db)) == {leute["admin"].id}


async def test_in_der_demo_arbeitet_nur_root(db, leute, kurs, learning) -> None:  # noqa: F811
    (await db.get(Organization, 1)).is_demo = True
    await db.commit()
    wer = _Wer()
    async with _client(db, wer) as client:
        for name, erwartet in (("admin", _ueberall(403)), ("leitung", _ueberall(403)), ("root", ERLAUBT)):
            wer.user = leute[name]
            assert await _alle(client) == erwartet, name


async def test_zwei_faktor_regel_gilt(db, als_admin, learning) -> None:
    await _regel(db, 1)
    for weg in WEGE:
        antwort = await _ruf(als_admin, weg)
        assert (antwort.status_code, antwort.json()["detail"]["code"]) == (403, "MFA_REQUIRED_BY_ORG"), weg
    assert learning.anfragen == []


async def test_entzogenes_recht_gilt_ab_der_naechsten_abfrage(db, leute, als_admin, learning) -> None:  # noqa: F811
    assert (await _ruf(als_admin, "lauf")).status_code == 200
    await db.execute(delete(UserOrganization).where(UserOrganization.user_id == leute["admin"].id))
    await db.commit()
    assert await _alle(als_admin) == _ueberall(404)
    assert len(learning.anfragen) == 1


async def test_wege_gibt_es_nur_im_lernmodus(als_admin, learning, monkeypatch) -> None:
    monkeypatch.delenv("LEARNHOUSE_LOCAL_LEARNING_MODE")
    assert await _alle(als_admin) == _ueberall(404)
    assert learning.anfragen == []


# --- What goes to Learning -----------------------------------------------------------------------


async def test_jeder_weg_trifft_seinen_weg_in_learning(als_admin, learning) -> None:
    fremd = {SERVICE_HEADER: "x" * 40, "X-Learning-Actor": "jemand-anderes", "Cookie": "sitzung=geheim"}
    als_admin.headers.update(fremd)
    await _alle(als_admin)
    basis = f"http://learning-api:8090/api/v1/kursseite/{KURS_ID}/gespraech"
    assert [(a.method, str(a.url)) for a in learning.anfragen] == [
        (method, basis + pfad) for method, pfad, *_ in WEGE.values()]
    for weg, anfrage in zip(WEGE, learning.anfragen, strict=True):
        gesendet = WEGE[weg][2]
        if weg == "bilder":
            assert (anfrage.content, anfrage.headers["content-type"]) == (PNG, "image/png")
        else:
            assert json.loads(anfrage.content or "null") == gesendet.get("json"), weg
        assert anfrage.headers[SERVICE_HEADER] == SERVICE_KEY
        assert anfrage.headers["X-Learning-Actor"] == "lh-1-user_admin-a"
        assert "cookie" not in anfrage.headers
        assert set(anfrage.extensions["timeout"].values()) == {5.0 if weg == "lauf" else 60.0}, weg


async def test_keine_verbindung_waehrend_learning_gefragt_wird(
    db, engine, als_admin, learning, monkeypatch  # noqa: F811
) -> None:
    belegt: list[int] = []
    with _belegte_verbindungen(engine) as offen:
        def antworten(request: httpx.Request) -> httpx.Response:
            belegt.append(len(offen))
            return learning(request)

        _ersetzen(monkeypatch, antworten)
        await db.close()
        assert await _alle(als_admin) == ERLAUBT
    assert belegt == [0] * len(WEGE)


@pytest.mark.parametrize("aenderung", [
    {"id": "x"}, {"id": None}, {"text": "x" * 4001}, {"text": None}, {"task_id": "x"}, {"rechte": "true"},
    {"rechte": None}, {"bilder": None}, {"bilder": SENDEN["bilder"] * 4}, {"bilder": [{"beleg": "b"}]},
    {"bilder": [{"beleg": "b", "titel": "x" * 301}]}, {"bilder": [{"beleg": "b", "titel": "t", "url": "u"}]},
    {"bilder": [{"beleg": "x" * 1001, "titel": "t"}]}, {"text": "", "bilder": []}, {"text": " \n\t ", "bilder": []},
    {"course_id": KURS_ID}, {"person_ref": "jemand"},
], ids=lambda aenderung: str(aenderung)[:60])
async def test_unklare_nachricht_erreicht_learning_nicht(als_admin, learning, aenderung) -> None:
    assert (await _ruf(als_admin, "nachrichten", json={**SENDEN, **aenderung})).status_code == 422
    assert learning.anfragen == []


async def test_nachricht_an_den_grenzen(als_admin, learning) -> None:
    ohne = {**SENDEN, "task_id": None, "bilder": [], "rechte": False}
    lang = {**SENDEN, "text": "x" * 4000, "bilder": [{"beleg": "b" * 1000, "titel": "x" * 300}] * 3}
    nur_bild = {**SENDEN, "text": ""}
    for koerper in (ohne, lang, nur_bild):
        assert (await _ruf(als_admin, "nachrichten", json=koerper)).status_code == 201
    assert [json.loads(a.content) for a in learning.anfragen] == [ohne, lang, nur_bild]


async def test_unklare_wahl_und_runde_erreichen_learning_nicht(als_admin, learning) -> None:
    for aenderung in ({"nummer": 0}, {"nummer": "1"}, {"nummer": True}, {"auswahl_id": "x"}, {"datei": "x.png"}):
        assert (await _ruf(als_admin, "bildwahl", json={**WAHL, **aenderung})).status_code == 422, aenderung
    for ende in ("stopp", "nochmal"):
        pfad = f"{BASIS}/{KURS}/werkstatt/gespraech/runden/x/{ende}"
        assert (await als_admin.post(pfad, json={})).status_code == 422
    assert learning.anfragen == []


# --- Uploading ------------------------------------------------------------------------------------


class _Stuecke:
    """A body in pieces of 1 MB and without a length; counts what was taken from it."""

    def __init__(self, bytes_gesamt: int) -> None:
        self.gesamt = bytes_gesamt
        self.genommen = 0

    async def __aiter__(self) -> AsyncIterator[bytes]:
        while self.genommen < self.gesamt:
            stueck = min(MB, self.gesamt - self.genommen)
            self.genommen += stueck
            yield b"x" * stueck


async def _hochladen(client, koerper: _Stuecke | bytes, typ: str | None = "image/png") -> httpx.Response:
    return await _ruf(client, "bilder", content=koerper, headers={} if typ is None else {"content-type": typ})


async def test_zu_grosses_bild_wird_nicht_zu_ende_gelesen(als_admin, learning) -> None:
    for gesamt, gelesen in ((10 * MB + 1, 10 * MB + 1), (100 * MB, 11 * MB)):
        bild = _Stuecke(gesamt)
        antwort = await _hochladen(als_admin, bild)
        assert (antwort.status_code, antwort.json()) == (413, {"detail": {"code": "zu_gross"}})
        assert bild.genommen <= gelesen
    assert learning.anfragen == []
    assert (await _hochladen(als_admin, _Stuecke(10 * MB))).status_code == 201
    assert len(learning.anfragen[0].content) == 10 * MB


async def test_abgebrochenes_hochladen_ist_kein_serverfehler(als_admin, learning, caplog) -> None:
    async def abbruch() -> AsyncIterator[bytes]:
        yield PNG
        raise ClientDisconnect

    antwort = await _ruf(als_admin, "bilder", content=abbruch(), headers={"content-type": "image/png"})
    assert (antwort.status_code, antwort.json()) == (400, {"detail": {"code": "abgebrochen"}})
    assert learning.anfragen == []
    assert [r for r in caplog.records if r.levelname in ("ERROR", "CRITICAL")] == []


async def test_rechte_kommen_vor_dem_lesen(db, leute, kurs, learning) -> None:  # noqa: F811
    wer = _Wer()
    async with _client(db, wer) as client:
        for name, status in (("leitung", 403), ("mitglied", 404)):
            wer.user = leute[name]
            bild = _Stuecke(MB)
            assert (await _hochladen(client, bild)).status_code == status
            assert bild.genommen == 0, name


async def test_nur_drei_bildarten(als_admin, learning) -> None:
    for typ in (None, "", "image/gif", "image/svg+xml", "text/html", "application/octet-stream", "image/pngx"):
        antwort = await _hochladen(als_admin, PNG, typ)
        assert (antwort.status_code, antwort.json()) == (422, {"detail": {"code": "kein_bild"}}), typ
    assert learning.anfragen == []
    for typ in ("image/png", "image/jpeg", "image/webp", "IMAGE/PNG; name=x"):
        assert (await _hochladen(als_admin, PNG, typ)).status_code == 201, typ
    assert [a.headers["content-type"] for a in learning.anfragen] == [
        "image/png", "image/jpeg", "image/webp", "image/png"]


# --- What comes back -----------------------------------------------------------------------------


async def test_antworten_kommen_unveraendert_durch(als_admin, learning) -> None:
    for weg, (*_, status, erwartet) in WEGE.items():
        antwort = await _ruf(als_admin, weg)
        assert (antwort.status_code, antwort.json()) == (status, erwartet), weg


def _objekte(wert: Any) -> Iterator[dict[str, Any]]:
    """Every JSON object in it, the outermost first."""
    if isinstance(wert, dict):
        yield wert
    for teil in wert.values() if isinstance(wert, dict) else wert if isinstance(wert, list) else ():
        yield from _objekte(teil)


async def test_leere_angaben_des_vertrags(als_admin, learning) -> None:
    """Whatever the contract lets be null, and a course nobody has written about."""
    antwort = copy.deepcopy(VERLAUF)
    for objekt in _objekte(antwort):
        for feld in {"schritt", "weiter_ab", "fehler", "task_id", "fassung", "gewaehlt"} & set(objekt):
            objekt[feld] = None
    leer = {**VERLAUF, "agent": {"zustand": "pc_aus", "weiter_ab": ZEIT}, "runde": None, "nachrichten": []}
    for inhalt in (antwort, leer):
        learning.antwort = httpx.Response(200, json=inhalt)
        gelesen = await _ruf(als_admin, "verlauf")
        assert (gelesen.status_code, gelesen.json()) == (200, inhalt)


async def test_unbekannte_felder_kommen_nicht_durch(als_admin, learning) -> None:
    for weg, (*_, status, erwartet) in WEGE.items():
        antwort = copy.deepcopy(erwartet)
        for objekt in list(_objekte(antwort)):
            objekt.update(marke="geheime-marke", person_ref="lh-1-user_admin-a", datei="intern.png")
        learning.antwort = httpx.Response(status, json=antwort)
        gelesen = await _ruf(als_admin, weg)
        assert (gelesen.status_code, gelesen.json()) == (status, erwartet), weg


async def test_fehlendes_feld_ist_eine_ungueltige_antwort(als_admin, learning, caplog) -> None:
    faelle = 0
    for weg in MIT_INHALT:
        status, vorlage = WEGE[weg][3:]
        for stelle, objekt in enumerate(_objekte(vorlage)):
            for feld in objekt:
                antwort = copy.deepcopy(vorlage)
                del list(_objekte(antwort))[stelle][feld]
                learning.antwort = httpx.Response(status, json=antwort)
                gelesen = await _ruf(als_admin, weg)
                assert (gelesen.status_code, gelesen.json()) == (
                    502, {"detail": {"code": "werkstatt_antwort_ungueltig"}}), (weg, stelle, feld)
                faelle += 1
    assert faelle > 50
    for text in ("Bitte kürzer", "beleg.signiert", SERVICE_KEY, "user_admin-a"):  # the log names fields only
        assert text not in caplog.text


@pytest.mark.parametrize("status, code, weg", [
    (404, "kurs_unbekannt", "verlauf"), (404, "aufgabe_unbekannt", "nachrichten"),
    (404, "runde_unbekannt", "stopp"), (404, "auswahl_unbekannt", "bildwahl"),
    (409, "zu_viele_wartend", "nachrichten"), (409, "runde_offen", "leeren"),
    (409, "runde_nicht_wiederholbar", "nochmal"), (409, "schon_gewaehlt", "bildwahl"),
    (413, "zu_gross", "bilder"), (422, "rechte_fehlen", "nachrichten"), (422, "bild_unbekannt", "nachrichten"),
    (422, "kein_bild", "bilder"), (422, "zu_viele_punkte", "bilder"),
])
async def test_bekannte_fehler_kommen_mit_ihrem_code(als_admin, learning, status, code, weg) -> None:
    learning.fehler(status, code, person_ref="lh-1-user_admin-a")
    antwort = await _ruf(als_admin, weg)
    assert (antwort.status_code, antwort.json()) == (status, {"detail": {"code": code}})


async def test_learning_nicht_erreichbar(als_admin, learning) -> None:
    for grund in (
        httpx.ConnectError("x"), httpx.ReadTimeout("x"), httpx.Response(404, json={"detail": "Not Found"}),
        httpx.Response(422, json={"detail": [{"input": "Bitte kürzer"}]}), httpx.Response(500, text="boom"),
    ):
        learning.antwort = grund
        for weg in WEGE:
            antwort = await _ruf(als_admin, weg)
            assert (antwort.status_code, antwort.json()) == NICHT_ERREICHBAR, (grund, weg)
