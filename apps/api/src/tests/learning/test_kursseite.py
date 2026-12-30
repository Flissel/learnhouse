"""The course page's ways into the Werkstatt: who gets through, and what passes between browser and Learning."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import event, select

# Imported at collection, see test_verwaltung_routen.
import src.routers.learning.kursseite  # noqa: F401
from src.db.courses.courses import Course
from src.db.learning.teil_b import LearningPerson
from src.db.organizations import Organization
from src.db.users import APITokenUser, SuperadminAPITokenUser
from src.security.session_context import SessionProvenance, set_session_provenance
from src.services.learning import werkstatt_client
from src.services.learning.kursseite import KursFehlt, kurszugang, person_fuer_learning
from src.services.learning.personen import KennungVergeben
from src.services.learning.verwaltung import NICHT_ERLAUBT
from src.services.learning.werkstatt_client import Bestand, WerkstattFehler, bestand, werkstatt
from src.tests.learning.test_bootstrap import SERVICE_HEADER, SERVICE_KEY
from src.tests.learning.test_kursleitung import (  # noqa: F401  (fixtures)
    KURS_B,
    MAINTAINER,
    _beteiligt,
    _ohne_nebenwirkungen,
    leute,
)
from src.tests.learning.test_sichtbarkeit import (  # noqa: F401  (fixtures)
    KURS,
    NUR_SSO,
    _ohne_sitzungsherkunft,
    _regel,
    kurs,
)
from src.tests.learning.test_verwaltung_routen import _client, _Wer, lernmodus  # noqa: F401  (fixture)

BASIS = "/api/v1/learning/verwaltung/kurse"
KURS_ID = KURS.removeprefix("course_")
AUFGABE = "11111111-1111-4111-8111-111111111111"
STAND = {"course_id": KURS_ID, "titel": "Kurs A", "fach": "terminal", "kapitel": []}
NICHT_ERREICHBAR = (503, {"detail": {"code": "werkstatt_nicht_erreichbar"}})
LESEN = {
    "kurs": ("GET", "", None),
    "aufgabe": ("GET", f"/aufgaben/{AUFGABE}", None),
}
AENDERN = {
    "zurueckholen": ("POST", f"/aufgaben/{AUFGABE}/zurueckholen", {"number": 1, "based_on": 2}),
    "fach": ("PUT", "/fach", {"fach": "mathe"}),
    "uebernahme ansehen": ("GET", "/uebernahme", None),
    "uebernehmen": ("POST", "/uebernahme", {"fach": "mathe"}),
}
WEGE = {**LESEN, **AENDERN}
_ASYNC_CLIENT = httpx.AsyncClient


class _Learning:
    """Stands in for learning-api: keeps the requests and gives ``antwort`` (an exception is raised)."""

    def __init__(self) -> None:
        self.anfragen: list[httpx.Request] = []
        self.antwort: httpx.Response | Exception | None = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.anfragen.append(request)
        if isinstance(self.antwort, Exception):
            raise self.antwort
        return self.antwort or httpx.Response(200, json=STAND)

    def fehler(self, status: int, code: str, **daten) -> None:
        self.antwort = httpx.Response(status, json={
            "code": code, "message": "Text aus Learning", "retryable": False, "correlation_id": None, **daten})


def _ersetzen(monkeypatch, handler) -> None:
    monkeypatch.setattr(werkstatt_client.httpx, "AsyncClient",
                        lambda **kw: _ASYNC_CLIENT(transport=httpx.MockTransport(handler), **kw))


@pytest.fixture
def learning(lernmodus, monkeypatch) -> _Learning:  # noqa: F811
    monkeypatch.setenv("LEARNING_RETRIEVAL_SERVICE_URL", "http://learning-api:8090/")
    learning = _Learning()
    _ersetzen(monkeypatch, learning)
    return learning


async def _ruf(client, weg: str, uuid: str = KURS, **kwargs) -> httpx.Response:
    method, pfad, koerper = WEGE[weg]
    if koerper is not None:
        kwargs.setdefault("json", koerper)
    return await client.request(method, f"{BASIS}/{uuid}/werkstatt{pfad}", **kwargs)


@contextmanager
def _belegte_verbindungen(engine) -> Iterator[set[int]]:
    """The connections taken from the pool and not given back, kept up to date while it is open."""
    offen: set[int] = set()

    def geholt(_dbapi, record, _proxy) -> None:
        offen.add(id(record))

    def zurueck(_dbapi, record) -> None:
        offen.discard(id(record))

    event.listen(engine.sync_engine, "checkout", geholt)
    event.listen(engine.sync_engine, "checkin", zurueck)
    try:
        yield offen
    finally:
        event.remove(engine.sync_engine, "checkout", geholt)
        event.remove(engine.sync_engine, "checkin", zurueck)


async def _kennungen(db) -> dict[int, str]:
    return {p.user_id: p.actor_id for p in (await db.execute(select(LearningPerson))).scalars().all()}


# --- Who may do what ---------------------------------------------------------------------------


async def test_rechte_je_person_und_weg(db, leute, kurs, learning) -> None:  # noqa: F811
    await _beteiligt(db, leute["fremd"].id, MAINTAINER)  # a lead's entry left over without a membership
    personen = {
        **leute, "abgemeldet": None, "schluessel": APITokenUser(org_id=1, created_by_user_id=22),
        "root_schluessel": SuperadminAPITokenUser(id=21, created_by_user_id=21),
    }
    alles = {(weg, 200) for weg in WEGE if weg != "uebernehmen"} | {("uebernehmen", 201)}
    erwartet = {
        "root": alles, "admin": alles,
        "leitung": {(weg, 200) for weg in LESEN} | {(weg, 403) for weg in AENDERN},
        "abgemeldet": {(weg, 401) for weg in WEGE},
        "schluessel": {(weg, 403) for weg in WEGE}, "root_schluessel": {(weg, 403) for weg in WEGE},
    }
    wer = _Wer()
    async with _client(db, wer) as client:
        for name, person in personen.items():
            wer.user = person
            learning.anfragen.clear()
            antworten = {weg: await _ruf(client, weg) for weg in WEGE}
            gesehen = {(weg, a.status_code) for weg, a in antworten.items()}
            assert gesehen == erwartet.get(name, {(weg, 404) for weg in WEGE}), name
            assert len(learning.anfragen) == sum(a.is_success for a in antworten.values()), name
            for antwort in antworten.values():
                if antwort.status_code == 403:
                    assert antwort.json() == {"detail": NICHT_ERLAUBT}, name
            if name not in erwartet:  # nothing tells her that there is such a course, not even a bad body
                for uuid in (KURS, KURS_B if name != "admin_b" else KURS, f"course_{uuid4()}"):
                    for koerper in (None, {"number": "x"}):
                        fremd = await _ruf(client, "zurueckholen", uuid, json=koerper)
                        assert (fremd.status_code, fremd.json()) == (404, {"detail": "Not Found"}), (name, uuid)
    # Whoever was turned away got no learner id, and Root's is not stored.
    assert set(await _kennungen(db)) == {leute["admin"].id, leute["leitung"].id}


async def test_darf_aendern_steht_in_der_antwort(db, leute, kurs, learning) -> None:  # noqa: F811
    wer = _Wer()
    async with _client(db, wer) as client:
        for name, darf in (("root", True), ("admin", True), ("leitung", False)):
            wer.user = leute[name]
            assert (await _ruf(client, "kurs")).json() == {
                "kurs": {"course_uuid": KURS, "titel": kurs.name, "darf_aendern": darf}, "stand": STAND}


async def _nur_ansehen(client, name: str) -> None:
    assert (await _ruf(client, "kurs")).json()["kurs"]["darf_aendern"] is False, name
    for weg in WEGE:
        antwort = await _ruf(client, weg)
        if weg in LESEN:
            assert antwort.status_code == 200, (name, weg)
        else:
            assert (antwort.status_code, antwort.json()) == (403, {"detail": NICHT_ERLAUBT}), (name, weg)


async def test_leitung_mit_hoeherer_rolle_sieht_nur_an(db, leute, kurs, learning) -> None:  # noqa: F811
    """role_id 2 and 3 get in as leads of the course; the role adds nothing to that."""
    wer = _Wer()
    async with _client(db, wer) as client:
        for name in ("maintainer", "kursleiter"):
            await _beteiligt(db, leute[name].id, MAINTAINER)
            wer.user = leute[name]
            await _nur_ansehen(client, name)


async def test_demo_laesst_sich_nur_ansehen(db, leute, kurs, learning) -> None:  # noqa: F811
    """Every visitor is Admin there; Root changes things as everywhere."""
    (await db.get(Organization, 1)).is_demo = True
    await db.commit()
    wer = _Wer()
    async with _client(db, wer) as client:
        for name in ("admin", "leitung"):
            wer.user = leute[name]
            await _nur_ansehen(client, name)
        wer.user = leute["root"]
        assert {(await _ruf(client, weg)).status_code for weg in WEGE} == {200, 201}
        for name in ("maintainer", "kursleiter", "mitglied", "admin_b"):
            wer.user = leute[name]
            assert {(await _ruf(client, weg)).status_code for weg in WEGE} == {404}, name


@pytest.mark.parametrize("anmeldung", ["password", "sso"])
async def test_anmeldearten_des_anbieters_gelten(db, leute, kurs, learning, anmeldung) -> None:  # noqa: F811
    await _regel(db, 1, NUR_SSO)
    set_session_provenance(SessionProvenance(amr=anmeldung, org_id=1))
    wer = _Wer()
    async with _client(db, wer) as client:
        for name, weg in (("admin", "kurs"), ("admin", "fach"), ("leitung", "aufgabe")):
            wer.user = leute[name]
            antwort = await _ruf(client, weg)
            if anmeldung == "sso":
                assert antwort.status_code == 200, (name, weg)
            else:
                assert (antwort.status_code, antwort.json()["detail"]["code"]) == (
                    403, "AUTH_METHOD_NOT_ALLOWED"), (name, weg)
    assert len(learning.anfragen) == (3 if anmeldung == "sso" else 0)


async def test_zwei_faktor_regel_gilt(db, leute, kurs, learning) -> None:  # noqa: F811
    await _regel(db, 1)
    wer = _Wer()
    async with _client(db, wer) as client:
        for name in ("admin", "leitung"):
            wer.user = leute[name]
            for weg in WEGE:
                antwort = await _ruf(client, weg)
                assert (antwort.status_code, antwort.json()["detail"]["code"]) == (403, "MFA_REQUIRED_BY_ORG"), weg
        wer.user = leute["mitglied"]
        assert (await _ruf(client, "kurs")).status_code == 404
    assert learning.anfragen == [] and await _kennungen(db) == {}


async def test_kurs_ohne_kennung_ist_404(db, leute, kurs, learning) -> None:  # noqa: F811
    db.add(Course(id=111, name="Alt", public=False, published=True, open_to_contributors=False, org_id=1,
                  course_uuid="course_alt", creation_date="", update_date=""))
    await db.commit()
    with pytest.raises(KursFehlt):
        await kurszugang(db, leute["root"], "course_alt")
    wer = _Wer()
    wer.user = leute["root"]
    async with _client(db, wer) as client:
        assert {(await _ruf(client, weg, "course_alt")).status_code for weg in WEGE} == {404}
    assert learning.anfragen == []


async def test_wege_gibt_es_nur_im_lernmodus(db, leute, kurs, learning, monkeypatch) -> None:  # noqa: F811
    wer = _Wer()
    wer.user = leute["root"]
    async with _client(db, wer) as client:
        monkeypatch.delenv("LEARNHOUSE_LOCAL_LEARNING_MODE")
        assert {(await _ruf(client, weg)).status_code for weg in WEGE} == {404}
    assert learning.anfragen == []


# --- What goes to Learning -----------------------------------------------------------------------


async def test_jeder_weg_trifft_seinen_weg_in_learning(db, leute, kurs, learning) -> None:  # noqa: F811
    wer = _Wer()
    wer.user = leute["admin"]
    async with _client(db, wer) as client:
        for weg in WEGE:
            await _ruf(client, weg)
        await _ruf(client, "aufgabe", params={"fassung": 3})
        await _ruf(client, "zurueckholen", json={"number": None, "based_on": None})
    basis = f"http://learning-api:8090/api/v1/kursseite/{KURS_ID}"
    assert [(a.method, str(a.url), json.loads(a.content or "null")) for a in learning.anfragen] == [
        *((method, basis + pfad, koerper) for method, pfad, koerper in WEGE.values()),
        ("GET", f"{basis}/aufgaben/{AUFGABE}?fassung=3", None),
        ("POST", f"{basis}/aufgaben/{AUFGABE}/zurueckholen", {"number": None, "based_on": None}),
    ]


async def test_keine_verbindung_waehrend_learning_gefragt_wird(
    db, engine, leute, kurs, learning, monkeypatch  # noqa: F811
) -> None:
    belegt: list[int] = []
    wer = _Wer()
    with _belegte_verbindungen(engine) as offen:
        def antworten(request: httpx.Request) -> httpx.Response:
            belegt.append(len(offen))
            return learning(request)

        _ersetzen(monkeypatch, antworten)
        async with _client(db, wer) as client:
            for name in ("root", "admin"):  # hers is stored on the first request, Root's never
                await db.close()
                assert not offen
                await db.execute(select(Course.id))
                assert offen  # the count does see one that is held
                wer.user = leute[name]
                for weg in WEGE:
                    assert (await _ruf(client, weg)).is_success, (name, weg)
    assert belegt == [0] * 2 * len(WEGE)


async def test_geloescht_geht_nur_mit_wenn_es_gesagt_ist(db, leute, kurs, learning) -> None:  # noqa: F811
    wer = _Wer()
    wer.user = leute["admin"]
    ohne = {"number": None, "based_on": None}
    async with _client(db, wer) as client:
        for angabe in ({}, {"geloescht": None}, {"geloescht": True}, {"geloescht": False}):
            assert (await _ruf(client, "zurueckholen", json={**ohne, **angabe})).status_code == 200
    assert [json.loads(a.content) for a in learning.anfragen] == [
        ohne, ohne, {**ohne, "geloescht": True}, {**ohne, "geloescht": False}]


async def test_kurs_kommt_aus_dem_pfad_nicht_aus_dem_koerper(db, leute, kurs, learning) -> None:  # noqa: F811
    fremd = KURS_B.removeprefix("course_")
    wer = _Wer()
    wer.user = leute["admin"]
    async with _client(db, wer) as client:
        for weg in ("zurueckholen", "fach", "uebernehmen"):
            for feld in ("course_id", "course_uuid", "actor", "rolle"):
                antwort = await _ruf(client, weg, json={**WEGE[weg][2], feld: fremd})
                assert antwort.status_code == 422, (weg, feld)
        assert learning.anfragen == []
        await _ruf(client, "aufgabe", params={"course_id": fremd, "course_uuid": KURS_B})
    assert fremd not in str(learning.anfragen[0].url) and KURS_ID in learning.anfragen[0].url.path


@pytest.mark.parametrize("koerper", [
    {}, {"number": 1}, {"based_on": 1}, {"number": "1", "based_on": 1}, {"number": True, "based_on": 1},
    {"number": 0, "based_on": 1}, {"number": 1, "based_on": 1, "geloescht": "true"},
])
async def test_zurueckholen_nimmt_nur_klare_nummern(db, leute, kurs, learning, koerper) -> None:  # noqa: F811
    wer = _Wer()
    wer.user = leute["admin"]
    async with _client(db, wer) as client:
        assert (await _ruf(client, "zurueckholen", json=koerper)).status_code == 422
    assert learning.anfragen == []


async def test_unpassende_angaben_erreichen_learning_nicht(db, leute, kurs, learning) -> None:  # noqa: F811
    wer = _Wer()
    wer.user = leute["admin"]
    async with _client(db, wer) as client:
        basis = f"{BASIS}/{KURS}/werkstatt"
        antworten = {
            "keine uuid": await client.get(f"{basis}/aufgaben/bestand"),
            "anderer pfad": await client.get(f"{basis}/aufgaben/..%2F..%2Fbestand"),
            "keine uuid, zurueckholen": await client.post(
                f"{basis}/aufgaben/x/zurueckholen", json={"number": 1, "based_on": 1}),
            "fassung 0": await _ruf(client, "aufgabe", params={"fassung": "0"}),
            "unbekanntes fach": await _ruf(client, "fach", json={"fach": "kochen"}),
            "ohne fach": await _ruf(client, "uebernehmen", json={}),
        }
        assert {fall: a.status_code for fall, a in antworten.items()} == {
            "keine uuid": 422, "anderer pfad": 404, "keine uuid, zurueckholen": 422, "fassung 0": 422,
            "unbekanntes fach": 422, "ohne fach": 422,
        }
        assert learning.anfragen == []
        # Another spelling of the same uuid goes on in the one Learning knows.
        await client.get(f"{basis}/aufgaben/{UUID(AUFGABE).hex}")
    assert learning.anfragen[0].url.path.endswith(f"/aufgaben/{AUFGABE}")


async def test_browser_koepfe_werden_nicht_weitergereicht(db, leute, kurs, learning) -> None:  # noqa: F811
    wer = _Wer()
    wer.user = leute["admin"]
    fremd = {SERVICE_HEADER: "x" * 40, "X-Learning-Actor": "jemand-anderes", "Authorization": "Bearer geheim",
             "Cookie": "sitzung=geheim", "X-Werkstatt-Author": "jemand-anderes"}
    async with _client(db, wer) as client:
        for weg in WEGE:
            await _ruf(client, weg, headers=fremd)
    for anfrage in learning.anfragen:
        assert anfrage.headers[SERVICE_HEADER] == SERVICE_KEY
        assert anfrage.headers["X-Learning-Actor"] == "lh-1-user_admin-a"
        assert not {"authorization", "cookie", "x-werkstatt-author"} & set(anfrage.headers)
        assert "geheim" not in str(anfrage.headers) and "jemand-anderes" not in str(anfrage.headers)


# --- What comes back -----------------------------------------------------------------------------


async def test_antworten_enthalten_keinen_schluessel_und_keine_kennung(
    db, leute, kurs, learning, caplog  # noqa: F811
) -> None:
    wer = _Wer()
    wer.user = leute["admin"]
    antworten = []
    async with _client(db, wer) as client:
        for weg in WEGE:
            learning.antwort = None
            antworten.append(await _ruf(client, weg))
            learning.fehler(409, "konflikt", neueste=2, message=f"lh-1-user_admin-a {SERVICE_KEY}")
            antworten.append(await _ruf(client, weg))
            learning.fehler(500, "boom", message=f"lh-1-user_admin-a {SERVICE_KEY}")
            antworten.append(await _ruf(client, weg))
            learning.antwort = httpx.ConnectError(f"no way to {SERVICE_KEY}")
            antworten.append(await _ruf(client, weg))
    assert len(antworten) == 24
    for text in (*(a.text + str(a.headers) for a in antworten), caplog.text):
        assert SERVICE_KEY not in text and "user_admin-a" not in text


async def test_kurs_nicht_in_der_werkstatt(db, leute, kurs, learning) -> None:  # noqa: F811
    """The page opens and can offer to take the course over; changing it is another matter."""
    learning.fehler(404, "kurs_unbekannt")
    wer = _Wer()
    wer.user = leute["admin"]
    async with _client(db, wer) as client:
        ansehen, fach = await _ruf(client, "kurs"), await _ruf(client, "fach")
    assert (ansehen.status_code, ansehen.json()["stand"]) == (200, None)
    assert (fach.status_code, fach.json()) == (404, {"detail": {"code": "kurs_unbekannt"}})


@pytest.mark.parametrize("status, code", [
    (404, "kurs_unbekannt"), (404, "aufgabe_unbekannt"), (404, "fassung_unbekannt"), (404, "nicht_veroeffentlicht"),
    (409, "schon_uebernommen"), (409, "wird_gebaut"), (502, "entwurf_nicht_lesbar"),
])
async def test_bekannte_fehler_kommen_mit_ihrem_code(db, leute, kurs, learning, status, code) -> None:  # noqa: F811
    learning.fehler(status, code, neueste=7)  # only a conflict names a version
    wer = _Wer()
    wer.user = leute["admin"]
    async with _client(db, wer) as client:
        antwort = await _ruf(client, "zurueckholen")
    assert (antwort.status_code, antwort.json()) == (status, {"detail": {"code": code}})


@pytest.mark.parametrize("neueste, erwartet", [(4, 4), (None, None), ("4", None), (True, None)])
async def test_konflikt_nennt_neueste(db, leute, kurs, learning, neueste, erwartet) -> None:  # noqa: F811
    learning.fehler(409, "konflikt", neueste=neueste)
    wer = _Wer()
    wer.user = leute["admin"]
    async with _client(db, wer) as client:
        antwort = await _ruf(client, "zurueckholen")
    assert (antwort.status_code, antwort.json()) == (409, {"detail": {"code": "konflikt", "neueste": erwartet}})


async def test_alter_stand_von_learning_ist_503(db, leute, kurs, learning) -> None:  # noqa: F811
    """Without these ways Learning answers 404 as well, which must not read as „nicht in der Werkstatt“."""
    learning.antwort = httpx.Response(404, json={"detail": "Not Found"})
    wer = _Wer()
    wer.user = leute["admin"]
    async with _client(db, wer) as client:
        for weg in WEGE:
            antwort = await _ruf(client, weg)
            assert (antwort.status_code, antwort.json()) == NICHT_ERREICHBAR, weg


@pytest.mark.parametrize("antwort", [
    httpx.Response(400, json={"code": "invalid_request"}),
    httpx.Response(403, json={"code": "forbidden"}),
    httpx.Response(404, json={"code": "etwas_neues"}),
    httpx.Response(404, json={"code": ["kurs_unbekannt"]}),
    httpx.Response(404, json=["kurs_unbekannt"]),
    httpx.Response(409, json={"code": "kurs_unbekannt"}),  # a known code under another status
    httpx.Response(502, text="<html>Bad Gateway</html>"),
    httpx.Response(503, json={"code": "dependency_unavailable"}),
    httpx.Response(200, text="<html>"),
    httpx.Response(200, json=[]),
    httpx.Response(302, headers={"location": "http://anderswo.test/"}),
    httpx.ConnectError("x"),
    httpx.ReadTimeout("x"),
], ids=str)
async def test_alles_andere_ist_nicht_erreichbar(db, leute, kurs, learning, antwort) -> None:  # noqa: F811
    learning.antwort = antwort
    wer = _Wer()
    wer.user = leute["admin"]
    async with _client(db, wer) as client:
        gelesen = await _ruf(client, "kurs")
    assert (gelesen.status_code, gelesen.json()) == NICHT_ERREICHBAR
    assert len(learning.anfragen) == 1


@pytest.mark.parametrize("name, wert", [
    ("LEARNHOUSE_LEARNING_SERVICE_KEY", ""), ("LEARNHOUSE_LEARNING_SERVICE_KEY", "zu-kurz"),
    ("LEARNING_RETRIEVAL_SERVICE_URL", "http://learning-api:port"),
])
async def test_fehlende_einrichtung_ist_503(learning, monkeypatch, name, wert) -> None:
    monkeypatch.setenv(name, wert)
    with pytest.raises(WerkstattFehler) as fehler:
        await werkstatt("GET", f"/{KURS_ID}", actor="lh-1-x")
    assert (fehler.value.status, fehler.value.code, fehler.value.daten) == (503, "werkstatt_nicht_erreichbar", {})
    assert learning.anfragen == []


# --- The person ---------------------------------------------------------------------------------


async def test_person_fuer_learning(db, leute) -> None:  # noqa: F811
    db.add(LearningPerson(user_id=leute["leitung"].id, actor_id="lh-1-alt"))
    await db.commit()
    assert await person_fuer_learning(db, leute["leitung"]) == "lh-1-alt"
    assert await person_fuer_learning(db, leute["admin"]) == "lh-1-user_admin-a"
    assert await person_fuer_learning(db, leute["root"]) == "lh-0-user_root-konto"
    gespeichert = {leute["leitung"].id: "lh-1-alt", leute["admin"].id: "lh-1-user_admin-a"}
    assert await _kennungen(db) == gespeichert

    db.add(LearningPerson(user_id=leute["root"].id, actor_id="lh-1-root"))
    await db.commit()
    assert await person_fuer_learning(db, leute["root"]) == "lh-1-root"


@pytest.mark.parametrize("name, kennung", [("admin", "lh-1-user_admin-a"), ("root", "lh-0-user_root-konto")])
async def test_kennung_eines_anderen_kontos(db, leute, kurs, learning, name, kennung) -> None:  # noqa: F811
    db.add(LearningPerson(user_id=leute["mitglied"].id, actor_id=kennung))
    await db.commit()
    with pytest.raises(KennungVergeben):
        await person_fuer_learning(db, leute[name])
    wer = _Wer()
    wer.user = leute[name]
    async with _client(db, wer) as client:
        for weg in WEGE:
            antwort = await _ruf(client, weg)
            assert (antwort.status_code, antwort.json()) == (
                409, {"detail": "learner id belongs to another account"}), weg
    assert learning.anfragen == []


async def test_nur_die_kennung_wird_geschrieben(db, engine, leute, kurs, learning) -> None:  # noqa: F811
    geschrieben: list[str] = []

    def merken(_conn, _cursor, statement, *_rest) -> None:
        if not statement.lstrip().upper().startswith(("SELECT", "PRAGMA")):
            geschrieben.append(" ".join(statement.split()[:3]))

    wer = _Wer()
    event.listen(engine.sync_engine, "before_cursor_execute", merken)
    try:
        async with _client(db, wer) as client:
            for name in ("root", "admin", "leitung", "mitglied"):
                wer.user = leute[name]
                for weg in WEGE:
                    await _ruf(client, weg)
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", merken)
    assert geschrieben == ["INSERT INTO learning_person"] * 2  # admin and leitung, once each


# --- Which courses are in the Werkstatt ----------------------------------------------------------


async def test_bestand_fragt_in_bloecken(learning, monkeypatch) -> None:
    bloecke: list[list[str]] = []

    def antworten(request: httpx.Request) -> httpx.Response:
        ids = json.loads(request.content)["course_ids"]
        bloecke.append(ids)
        assert (request.method, request.url.path) == ("POST", "/api/v1/kursseite/bestand")
        assert request.headers["X-Learning-Actor"] == "lh-1-x"
        return httpx.Response(200, json={"werkstatt": ids[:1], "uebernehmbar": ids[1:2]})

    _ersetzen(monkeypatch, antworten)
    ids = [str(uuid4()) for _ in range(1001)]
    assert await bestand(ids, actor="lh-1-x") == Bestand(
        werkstatt=frozenset({ids[0], ids[500], ids[1000]}), uebernehmbar=frozenset({ids[1], ids[501]}))
    assert [len(b) for b in bloecke] == [500, 500, 1]


async def test_bestand_ohne_kurse_fragt_nicht(learning) -> None:
    assert await bestand([], actor="lh-1-x") == Bestand(frozenset(), frozenset())
    assert learning.anfragen == []


@pytest.mark.parametrize("antwort", [
    httpx.Response(404, json={"detail": "Not Found"}),
    httpx.Response(200, json={"werkstatt": []}),
    httpx.Response(200, json={"werkstatt": "abc", "uebernehmbar": []}),
    httpx.Response(200, json={"werkstatt": [["a"]], "uebernehmbar": []}),
    httpx.ConnectError("x"),
], ids=str)
async def test_bestand_ist_bei_fehlern_unbekannt(learning, antwort) -> None:
    learning.antwort = antwort
    assert await bestand([KURS_ID], actor="lh-1-x") is None


async def test_bestand_wartet_nicht_lange(learning, monkeypatch) -> None:
    """The limit holds for all blocks together."""
    assert werkstatt_client.BESTAND_TIMEOUT_S == 3.0
    monkeypatch.setattr(werkstatt_client, "BESTAND_TIMEOUT_S", 0.3)
    fragen = 0

    async def langsam(_request: httpx.Request) -> httpx.Response:
        nonlocal fragen
        fragen += 1
        await asyncio.sleep(0.2)
        return httpx.Response(200, json={"werkstatt": [], "uebernehmbar": []})

    _ersetzen(monkeypatch, langsam)
    assert await bestand([KURS_ID], actor="lh-1-x") is not None
    assert await bestand([str(n) for n in range(5000)], actor="lh-1-x") is None
    assert fragen < 5
