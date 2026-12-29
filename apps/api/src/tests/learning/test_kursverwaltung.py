"""The administration of courses and people: who sees what, who changes visibility and course lead.

The people hold LearnHouse's own roles with their real rights (``leute`` of ``test_kursleitung``); every
call goes through the routes."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from fnmatch import fnmatch
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import delete, event, select, text
from sqlmodel import Session

from src.core.learning_mode import LOCAL_LEARNING_OWNER_EMAIL, LOCAL_LEARNING_OWNER_USERNAME
from src.db.courses.courses import Course
from src.db.courses.learning_state import LearningCourseState
from src.db.learning.kurse import LearningKursProtokoll
from src.db.learning.teil_b import LearningPerson
from src.db.organizations import Organization
from src.db.trail_runs import TrailRun
from src.db.trails import Trail
from src.db.user_organizations import UserOrganization
from src.db.usergroup_resources import UserGroupResource
from src.db.usergroup_user import UserGroupUser
from src.db.usergroups import UserGroup
from src.db.users import AnonymousUser, User
from src.routers.learning import practice
from src.security.rbac.types import AccessAction
from src.services.courses.courses import get_courses_orgslug
from src.services.demo.flags import DEMO_SIGNUP_METHOD
from src.services.learning.besuch import besuch_beginnen
from src.services.learning.kunden import DESCRIPTION_PREFIX
from src.services.learning.kursleitung import leitet
from src.services.learning.kursseite import KursFehlt, kurszugang
from src.services.learning.kursverwaltung import Konflikt, sichtbarkeit_aendern
from src.services.learning.sichtbarkeit import NICHT_IN_DER_DEMO, SICHT_ALLE, SICHT_BESTIMMTE, sicht_setzen, sicht_von
from src.services.learning.verwaltung import (
    LEITET_KURSE,
    NICHT_ERLAUBT,
    Rolle,
    gruppe_anlegen,
    link_einloesen,
    link_erzeugen,
    rolle_von,
)
from src.services.setup.setup import install_default_elements
from src.services.users.usergroups import add_resources_to_usergroup
from src.tests.core.test_events_database import _capture_hooks
from src.tests.learning.test_anbieter_sperre import _an_der_sperre
from src.tests.learning.test_eine_kursliste import _abfragen
from src.tests.learning.test_einloesen_und_entfernen import _sitzungen
from src.tests.learning.test_kursleitung import (  # noqa: F401  (fixtures)
    ACTIVE,
    CONTRIBUTOR,
    CREATOR,
    INACTIVE,
    KURS_B,
    MAINTAINER,
    _beteiligt,
    _konto,
    _ohne_nebenwirkungen,
    leute,
)
from src.tests.learning.test_kursseite import _ersetzen, _kennungen, _Learning, learning  # noqa: F401  (fixture)
from src.tests.learning.test_sichtbarkeit import (  # noqa: F401  (fixtures)
    KURS,
    ZWEI_FAKTOR,
    _ohne_sitzungsherkunft,
    _pruefen,
    _regel,
    _request,
    kurs,
)
from src.tests.learning.test_verwaltung_routen import _client, _Wer, lernmodus  # noqa: F401  (fixture)

BASIS = "/api/v1/learning/verwaltung"
KURSE = f"{BASIS}/kurse"
A = {"org_id": 1}
BEGINN = datetime(2026, 12, 12, 9, 30, tzinfo=timezone.utc)
VERWALTENDE = ("root", "admin", "maintainer", "kursleiter")


def _uuid(nummer: int) -> str:
    return f"course_00000000-0000-4000-8000-{nummer:012d}"


async def _kurs(db, nummer: int, name: str, *, published: bool = True, org_id: int = 1) -> Course:
    kurs = Course(id=nummer, name=name, public=False, published=published, open_to_contributors=False,  # noqa: F811
                  org_id=org_id, course_uuid=_uuid(nummer), creation_date="", update_date="")
    db.add(kurs)
    await db.commit()
    return kurs


async def _gruppe(db, name: str, uuid: str, *mitglieder: int, kunde: bool = True) -> int:
    """A LearnHouse group with the course linked to it; ``kunde``: as ``create_customer`` marks it."""
    gruppe = UserGroup(name=name, description=(DESCRIPTION_PREFIX if kunde else "") + name, org_id=1,
                       usergroup_uuid=f"usergroup_{uuid4()}", creation_date="", update_date="")
    db.add(gruppe)
    await db.flush()
    db.add(UserGroupResource(usergroup_id=gruppe.id, resource_uuid=uuid, org_id=1))
    for user_id in mitglieder:
        db.add(UserGroupUser(usergroup_id=gruppe.id, user_id=user_id, org_id=1))
    await db.commit()
    return gruppe.id


async def _besucht(db, person, kurs: Course, begonnen: datetime = BEGINN) -> None:  # noqa: F811
    await besuch_beginnen(db, person.id, kurs, begonnen)
    await db.commit()


async def _protokoll(db) -> list[tuple]:
    zeilen = (await db.execute(select(LearningKursProtokoll).order_by(LearningKursProtokoll.id))).scalars().all()
    return [(z.course_id, z.art, z.alt, z.neu, z.akteur_id) for z in zeilen]


@pytest.fixture(autouse=True)
def _werkstatt_schweigt(monkeypatch) -> None:
    """The course list asks Learning; here nobody answers, unless a test takes ``learning``."""
    schweigt = _Learning()
    schweigt.antwort = httpx.ConnectError("x")
    _ersetzen(monkeypatch, schweigt)


@pytest.fixture
def ohne_learning(monkeypatch):
    """learning-mcp answers at once that it does not know how many a canvas holds."""
    monkeypatch.setattr(practice, "_call", AsyncMock(return_value={"state": "failed"}))


# --- Who may do what ---------------------------------------------------------------------------


async def test_jeder_endpunkt_und_jede_rolle(db, leute, kurs, lernmodus, ohne_learning) -> None:  # noqa: F811
    """Members without a role or a lead, contributors and another provider's Admin get the same 403 everywhere."""
    await _beteiligt(db, leute["fremd"].id, MAINTAINER)  # a lead's entry left over without a membership
    weg = {name: await _konto(db, 60 + n, f"weg-{n}", (1, 4)) for n, name in enumerate(VERWALTENDE)}
    offen = {}
    for name in leute:
        gruppe, _ = await gruppe_anlegen(db, leute["admin"], 1, KURS, f"Gruppe {name}")
        offen[name] = gruppe.id
    ziel = leute["mitglied"].id

    def aktionen(name: str) -> dict:
        entfernt = weg[name].id if name in weg else ziel
        return {
            "kurse": lambda c: c.get(KURSE, params=A),
            "personen": lambda c: c.get(f"{BASIS}/personen", params=A),
            "links": lambda c: c.get(f"{BASIS}/links", params=A),
            "gruppe anlegen": lambda c: c.post(f"{BASIS}/gruppen", json={**A, "course_uuid": KURS, "name": "G"}),
            "gruppe schliessen": lambda c: c.post(f"{BASIS}/gruppen/{offen[name]}/schliessen"),
            "sichtbarkeit": lambda c: c.put(f"{KURSE}/{KURS}/sichtbarkeit", json={"sichtbarkeit": "alle"}),
            "leitung geben": lambda c: c.put(f"{KURSE}/{KURS}/leitung/{ziel}"),
            "leitung nehmen": lambda c: c.delete(f"{KURSE}/{KURS}/leitung/{ziel}"),
            "kursleiter einladen": lambda c: c.post(f"{BASIS}/links", json={**A, "art": "kursleiter"}),
            "entfernen": lambda c: c.delete(f"{BASIS}/personen/{entfernt}", params=A),
        }

    alles = set(aktionen("root"))
    nur_admins = {"leitung geben", "leitung nehmen"}
    nur_rollen = {"kursleiter einladen", "entfernen"}
    erlaubt = {
        "root": alles, "admin": alles,
        "maintainer": alles - nur_admins - {"sichtbarkeit"}, "kursleiter": alles - nur_admins - {"sichtbarkeit"},
        "leitung": alles - nur_admins - nur_rollen,
    }
    wer = _Wer()
    async with _client(db, wer) as client:
        for name, person in leute.items():
            wer.user = person
            geglueckt = set()
            for aktion, aufruf in aktionen(name).items():
                antwort = await aufruf(client)
                if antwort.status_code in (200, 204):
                    geglueckt.add(aktion)
                else:
                    assert (antwort.status_code, antwort.json()) == (403, {"detail": NICHT_ERLAUBT}), (name, aktion)
            assert geglueckt == erlaubt.get(name, set()), name
        wer.user = None
        assert {(await aufruf(client)).status_code for aufruf in aktionen("root").values()} == {401}


async def test_darf_felder_stimmen_mit_den_schreibenden_wegen(db, leute, kurs, lernmodus) -> None:  # noqa: F811
    """Every flag of every row against what the server then does, and nothing missing from the list."""
    frei, entwurf, doppelt, verborgen = [
        await _kurs(db, 110 + n, f"Kurs {n}", published=n in (0, 2)) for n in range(4)]
    kursleiter, leitung = leute["kursleiter"].id, leute["leitung"].id
    await _beteiligt(db, kursleiter, CONTRIBUTOR, uuid=KURS)
    await _beteiligt(db, kursleiter, CREATOR, uuid=entwurf.course_uuid)
    await _beteiligt(db, leitung, MAINTAINER, uuid=entwurf.course_uuid)
    # Nothing in the database rules out two entries; the course page goes by the first.
    await _beteiligt(db, leitung, CONTRIBUTOR, INACTIVE, uuid=doppelt.course_uuid)
    await _beteiligt(db, leitung, MAINTAINER, uuid=doppelt.course_uuid)
    await _beteiligt(db, kursleiter, CREATOR, INACTIVE, uuid=frei.course_uuid)
    alle = [kurs, frei, entwurf, doppelt, verborgen]
    ziel = await _konto(db, 60, "ziel", (1, 4))

    gesehen = {}
    wer = _Wer()
    async with _client(db, wer) as client:
        for name in (*VERWALTENDE, "leitung"):
            wer.user = person = leute[name]
            zeilen = {z["course_uuid"]: z for z in (await client.get(KURSE, params=A)).json()}
            for k in alle:
                bearbeiten = (await _pruefen(db, person, k.course_uuid, AccessAction.UPDATE)).allowed
                einstellen = await client.put(
                    f"{KURSE}/{k.course_uuid}/sichtbarkeit", json={"sichtbarkeit": SICHT_BESTIMMTE})
                vergeben = await client.put(f"{KURSE}/{k.course_uuid}/leitung/{ziel.id}")
                nehmen = await client.delete(f"{KURSE}/{k.course_uuid}/leitung/{ziel.id}")
                assert vergeben.status_code == nehmen.status_code
                wirklich = (bearbeiten, einstellen.status_code == 204, vergeben.status_code == 204)
                zeile = zeilen.get(k.course_uuid)
                if zeile is None:
                    assert not any(wirklich), (name, k.name)
                    assert name == "leitung" or not k.published, (name, k.name)
                    continue
                assert (zeile["darf_bearbeiten"], zeile["darf_einstellen"], zeile["darf_leitung"]) == wirklich, (
                    name, k.name)
                gesehen[(name, k.name)] = wirklich

    ja, nein = True, False
    namen = [k.name for k in alle]
    assert gesehen == {
        **{(n, k): (ja, ja, ja) for n in ("root", "admin") for k in namen},
        **{("maintainer", k): (ja, nein, nein) for k in namen},
        ("kursleiter", kurs.name): (ja, nein, nein), ("kursleiter", frei.name): (nein, nein, nein),
        ("kursleiter", entwurf.name): (ja, ja, nein), ("kursleiter", doppelt.name): (nein, nein, nein),
        ("leitung", kurs.name): (ja, ja, nein), ("leitung", entwurf.name): (ja, ja, nein),
        ("leitung", doppelt.name): (nein, ja, nein),
    }


@pytest.mark.parametrize("weitere", [False, True])
async def test_doppelter_eintrag_gibt_keine_rechte(db, leute, kurs, lernmodus, weitere) -> None:  # noqa: F811
    """A Kursleiter's oldest entry is inactive, the newer one active: the oldest counts, everywhere.

    Without ``weitere`` she has an entry at every course of the provider."""
    kursleiter = leute["kursleiter"]
    doppelt = await _kurs(db, 110, "Doppelt")
    alle = [kurs, doppelt]
    if weitere:
        alle += [await _kurs(db, 90, "Ohne Eintrag")]
    for k in (kurs, doppelt):
        await _beteiligt(db, kursleiter.id, CREATOR, INACTIVE, uuid=k.course_uuid)
        await _beteiligt(db, kursleiter.id, CONTRIBUTOR, uuid=k.course_uuid)
    # SQLite then returns rows backwards wherever a query does not say in which order it wants them.
    await db.execute(text("PRAGMA reverse_unordered_selects = ON"))
    wer = _Wer()
    wer.user = kursleiter
    async with _client(db, wer) as client:
        zeilen = {z["course_uuid"]: z["darf_bearbeiten"] for z in (await client.get(KURSE, params=A)).json()}
    einzeln = {k.course_uuid: (await _pruefen(db, kursleiter, k.course_uuid, AccessAction.UPDATE)).allowed
               for k in alle}
    assert zeilen == einzeln == {k.course_uuid: False for k in alle}


async def test_anmelderegel_des_anbieters_gilt(db, leute, kurs, lernmodus) -> None:  # noqa: F811
    await _regel(db, 1, ZWEI_FAKTOR)
    wer = _Wer()
    async with _client(db, wer) as client:
        for name in ("admin", "leitung"):
            wer.user = leute[name]
            antworten = [
                await client.get(KURSE, params=A),
                await client.get(f"{BASIS}/personen", params=A),
                await client.get(f"{BASIS}/links", params=A),
                await client.post(f"{BASIS}/gruppen", json={**A, "course_uuid": KURS, "name": "G"}),
                await client.put(f"{KURSE}/{KURS}/sichtbarkeit", json={"sichtbarkeit": SICHT_ALLE}),
            ]
            if name == "admin":
                antworten += [await client.put(f"{KURSE}/{KURS}/leitung/27"),
                              await client.delete(f"{KURSE}/{KURS}/leitung/25")]
            assert [(a.status_code, a.json()["detail"]["code"]) for a in antworten] == [
                (403, "MFA_REQUIRED_BY_ORG")] * len(antworten), name
            uebersicht = (await client.get(f"{BASIS}/kursuebersicht")).json()
            assert uebersicht["darf_verwalten"] is True and uebersicht["verwaltbare_kurse"] == []
    assert await _protokoll(db) == []


async def test_kurs_eines_anderen_anbieters(db, leute, kurs, lernmodus) -> None:  # noqa: F811
    """403 like for a course that does not exist, also for an Admin and for the lead of a course next door."""
    wer = _Wer()
    async with _client(db, wer) as client:
        for name in ("admin", "leitung"):
            wer.user = leute[name]
            for uuid in (KURS_B, _uuid(999)):
                antworten = [
                    await client.put(f"{KURSE}/{uuid}/sichtbarkeit", json={"sichtbarkeit": SICHT_ALLE}),
                    await client.put(f"{KURSE}/{uuid}/leitung/{leute['mitglied'].id}"),
                    await client.delete(f"{KURSE}/{uuid}/leitung/{leute['leitung'].id}"),
                    await client.post(f"{BASIS}/gruppen", json={**A, "course_uuid": uuid, "name": "G"}),
                ]
                assert [(a.status_code, a.json()) for a in antworten] == [(403, {"detail": NICHT_ERLAUBT})] * 4
            for pfad in ("kurse", "personen", "links"):
                assert (await client.get(f"{BASIS}/{pfad}", params={"org_id": 2})).status_code == 403
    assert await _protokoll(db) == []


async def test_teilnehmende_haben_keine_verwaltung(db, leute, kurs, lernmodus) -> None:  # noqa: F811
    """The overview says who gets the menu entry, and at which provider."""
    db.add(UserOrganization(user_id=leute["leitung"].id, org_id=2, role_id=4, creation_date="", update_date=""))
    await db.commit()
    verwaltet = {}
    wer = _Wer()
    async with _client(db, wer) as client:
        for name, person in leute.items():
            wer.user = person
            uebersicht = (await client.get(f"{BASIS}/kursuebersicht")).json()
            dort = {r["org_id"] for r in uebersicht["rollen"] if r["darf_verwalten"]}
            assert uebersicht["darf_verwalten"] is bool(dort), name
            verwaltet[name] = dort
    assert verwaltet == {
        "root": {1, 2}, "admin": {1}, "maintainer": {1}, "kursleiter": {1}, "leitung": {1},
        "mitwirkend": set(), "mitglied": set(), "fremd": set(), "admin_b": {2},
    }


# --- What is shown -----------------------------------------------------------------------------


async def test_kursliste_der_verwaltung(db, leute, kurs, lernmodus) -> None:  # noqa: F811
    dienst = await _konto(db, 40, LOCAL_LEARNING_OWNER_USERNAME, (1, 1), email=LOCAL_LEARNING_OWNER_EMAIL,
                          superadmin=True)
    entwurf = await _kurs(db, 110, "Anfang", published=False)
    alt = Course(id=111, name="Zuletzt", public=False, published=True, open_to_contributors=False, org_id=1,
                 course_uuid="course_alt", creation_date="", update_date="")
    db.add(alt)
    await _beteiligt(db, dienst.id, CREATOR, uuid=entwurf.course_uuid)
    await _beteiligt(db, leute["admin"].id, CREATOR)
    await _gruppe(db, "Musterkunde", KURS)
    await _gruppe(db, "Beispielkunde", KURS)
    await _gruppe(db, "Freigabe", KURS, kunde=False)
    await gruppe_anlegen(db, leute["admin"], 1, KURS, "Montag")
    await sicht_setzen(db, kurs.id, SICHT_BESTIMMTE, None)
    entwurf.public = alt.public = True  # a draft is not readable without signing in, whatever ``public`` says
    db.add(LearningCourseState(course_id=entwurf.id, source_metadata={"werkstatt_freigaben": {"f1": {"hash": "h"}}}))
    db.add(LearningCourseState(course_id=kurs.id, source_metadata={"werkstatt_freigaben": {}}))
    db.add(LearningCourseState(course_id=alt.id, source_metadata={"factory_draft": {"factory_job_id": "j"}}))
    await db.commit()

    wer = _Wer()
    wer.user = leute["admin"]
    async with _client(db, wer) as client:
        antwort = await client.get(KURSE, params=A)

    darf = {"darf_bearbeiten": True, "darf_einstellen": True, "darf_leitung": True}
    assert antwort.json() == [
        {"course_uuid": entwurf.course_uuid, "course_id": entwurf.course_uuid.removeprefix("course_"),
         "titel": "Anfang", "veroeffentlicht": False, "ohne_anmeldung": False, "spaeter_ohne_anmeldung": True,
         "sichtbarkeit": None, "leitung": [], "kundengruppen": [],
         "aus_werkstatt": True, "weitere_besuche": 0, "werkstatt": "aendern", "uebernehmbar": False, **darf},
        {"course_uuid": KURS, "course_id": KURS.removeprefix("course_"), "titel": "Kurs A", "veroeffentlicht": True,
         "ohne_anmeldung": False, "spaeter_ohne_anmeldung": False,
         "sichtbarkeit": "bestimmte",
         "leitung": [{"user_id": 22, "anzeigename": "admin-a Test"}, {"user_id": 25, "anzeigename": "leitung-a Test"}],
         "kundengruppen": ["Beispielkunde", "Musterkunde"], "aus_werkstatt": False, "weitere_besuche": 0,
         "werkstatt": None, "uebernehmbar": False, **darf},
        {"course_uuid": "course_alt", "course_id": None, "titel": "Zuletzt", "veroeffentlicht": True,
         "ohne_anmeldung": True, "spaeter_ohne_anmeldung": False, "sichtbarkeit": None, "leitung": [], "kundengruppen": [], "aus_werkstatt": False, "weitere_besuche": 0,
         "werkstatt": None, "uebernehmbar": False, **darf},
    ]


async def test_personen_mit_geleiteten_und_besuchten_kursen(db, leute, kurs, lernmodus) -> None:  # noqa: F811
    """A Kursleiter learns nothing of drafts she may not edit, neither as a course nor through a person."""
    entwurf, zweiter = await _kurs(db, 110, "Entwurf", published=False), await _kurs(db, 111, "Zweiter")
    mitglied, leitung = leute["mitglied"], leute["leitung"]
    await _beteiligt(db, leitung.id, MAINTAINER, uuid=entwurf.course_uuid)
    await _besucht(db, mitglied, kurs)
    await _besucht(db, mitglied, zweiter, BEGINN + timedelta(days=1))
    await _besucht(db, mitglied, entwurf, BEGINN - timedelta(days=1))
    wer = _Wer()
    async with _client(db, wer) as client:
        listen = {}
        for name in ("admin", "kursleiter"):
            wer.user = leute[name]
            antwort = await client.get(f"{BASIS}/personen", params=A)
            assert "@" not in antwort.text and "email" not in antwort.text
            assert "@" not in (await client.get(KURSE, params=A)).text
            listen[name] = {p["user_id"]: p for p in antwort.json()}

    def besuch(k: Course, am: str) -> dict:
        return {"course_uuid": k.course_uuid, "titel": k.name, "begonnen_am": am}

    zuletzt, zuerst = besuch(zweiter, "2026-12-13T09:30:00Z"), besuch(kurs, "2026-12-12T09:30:00Z")
    assert set(listen["admin"]) == set(listen["kursleiter"]) == {22, 23, 24, 25, 26, 27}
    assert listen["kursleiter"][27] == {
        "user_id": 27, "anzeigename": "mitglied-a Test", "rolle": "teilnehmend", "gruppen": [], "leitet": [],
        "besucht": [zuletzt, zuerst],
    }
    assert listen["admin"][27]["besucht"] == [zuletzt, zuerst, besuch(entwurf, "2026-12-11T09:30:00Z")]
    assert listen["kursleiter"][25]["leitet"] == [{"course_uuid": KURS, "titel": "Kurs A"}]
    assert [k["titel"] for k in listen["admin"][25]["leitet"]] == ["Entwurf", "Kurs A"]
    assert listen["admin"][26]["leitet"] == []  # a contributor does not lead


async def test_leitung_sieht_nur_ihren_kurs(db, leute, kurs, lernmodus, ohne_learning) -> None:  # noqa: F811
    """role_id 4 with a lead: her course, who visits it or learns in one of its groups, and its groups."""
    anderer = await _kurs(db, 110, "Anderer")
    admin, leitung = leute["admin"], leute["leitung"]
    eigene, token = await gruppe_anlegen(db, admin, 1, KURS, "Montag")
    fremde, token_fremd = await gruppe_anlegen(db, admin, 1, anderer.course_uuid, "Dienstag")
    in_gruppe, im_anderen = await _konto(db, 60, "in-gruppe", (1, 4)), await _konto(db, 61, "im-anderen", (1, 4))
    await link_einloesen(db, token, in_gruppe)
    await link_einloesen(db, token_fremd, in_gruppe)
    await link_einloesen(db, token_fremd, im_anderen)
    await link_erzeugen(db, admin, "kursleiter", 1)
    await _besucht(db, leute["mitglied"], kurs)
    await _besucht(db, leute["mitglied"], anderer)
    await _besucht(db, im_anderen, anderer)
    await _besucht(db, leute["fremd"], kurs)

    wer = _Wer()
    wer.user = leitung
    async with _client(db, wer) as client:
        kurse = (await client.get(KURSE, params=A)).json()
        personen = (await client.get(f"{BASIS}/personen", params=A)).json()
        links = (await client.get(f"{BASIS}/links", params=A)).json()
        uebersicht = (await client.get(f"{BASIS}/kursuebersicht")).json()
        neu = await client.post(f"{BASIS}/gruppen", json={**A, "course_uuid": KURS, "name": "Mittwoch"})
        zu = await client.post(f"{BASIS}/gruppen/{eigene.id}/schliessen")
        abgelehnt = [
            await client.post(f"{BASIS}/gruppen", json={**A, "course_uuid": anderer.course_uuid, "name": "G"}),
            await client.post(f"{BASIS}/gruppen/{fremde.id}/schliessen"),
            await client.put(f"{KURSE}/{anderer.course_uuid}/sichtbarkeit", json={"sichtbarkeit": SICHT_ALLE}),
        ]

    assert [(k["titel"], k["weitere_besuche"]) for k in kurse] == [("Kurs A", 1)]
    assert personen == [
        {"user_id": 60, "anzeigename": "in-gruppe Test", "rolle": "teilnehmend", "gruppen": ["Montag"], "leitet": [],
         "besucht": []},
        {"user_id": 27, "anzeigename": "mitglied-a Test", "rolle": "teilnehmend", "gruppen": [], "leitet": [],
         "besucht": [{"course_uuid": KURS, "titel": "Kurs A", "begonnen_am": "2026-12-12T09:30:00Z"}]},
    ]
    assert [(link["art"], link["gruppe"], link["mitglieder"]) for link in links] == [("gruppe", "Montag", 1)]
    assert uebersicht["verwaltbare_kurse"] == [{"course_uuid": KURS, "titel": "Kurs A", "org_id": 1}]
    assert (neu.status_code, zu.status_code) == (200, 204)
    assert [a.status_code for a in abgelehnt] == [403] * 3
    await db.refresh(eigene)
    await db.refresh(fremde)
    assert (eigene.offen, fremde.offen) == (False, True)


async def test_besuche_ohne_mitgliedschaft(db, leute, kurs, lernmodus) -> None:  # noqa: F811
    """Only Root sees who they are; everybody else gets their number, whatever trail the visit sits in."""
    ohne = await _konto(db, 60, "ohne-mitgliedschaft")
    await _besucht(db, leute["mitglied"], kurs)
    await _besucht(db, ohne, kurs)
    # An old run in the trail of the visitor's own provider, and a second one here.
    db.add(Trail(id=77, user_id=leute["fremd"].id, org_id=2, trail_uuid="trail_77", creation_date="", update_date=""))
    await db.commit()
    db.add(TrailRun(trail_id=77, course_id=kurs.id, org_id=2, user_id=leute["fremd"].id,
                    creation_date="2026-11-03 10:00:00", update_date="2026-11-03 10:00:00"))
    await _besucht(db, leute["mitglied"], kurs)
    db.add(Trail(id=78, user_id=leute["fremd"].id, org_id=1, trail_uuid="trail_78", creation_date="", update_date=""))
    await db.commit()
    db.add(TrailRun(trail_id=78, course_id=kurs.id, org_id=1, user_id=leute["fremd"].id,
                    creation_date="2026-12-01 10:00:00", update_date="2026-12-01 10:00:00"))
    await db.commit()

    wer = _Wer()
    async with _client(db, wer) as client:
        gesehen = {}
        for name in (*VERWALTENDE, "leitung"):
            wer.user = leute[name]
            [zeile] = (await client.get(KURSE, params=A)).json()
            personen = {p["user_id"]: p for p in (await client.get(f"{BASIS}/personen", params=A)).json()}
            gesehen[name] = zeile["weitere_besuche"], {28, 60} & set(personen)
            if name == "root":
                fremd = personen[28]
    assert gesehen == {"root": (0, {28, 60}), **{n: (2, set()) for n in (*VERWALTENDE[1:], "leitung")}}
    assert (fremd["rolle"], fremd["gruppen"], fremd["leitet"]) == (None, [], [])
    assert [b["begonnen_am"][:10] for b in fremd["besucht"]] == ["2026-11-03"]


async def test_besucher_der_demo_sehen_einander_nicht(db, leute, kurs, lernmodus) -> None:  # noqa: F811
    """Everybody is Admin there; the list shows the sample students and oneself, as LearnHouse's own does."""
    (await db.get(Organization, 1)).is_demo = True
    (await db.get(User, leute["mitglied"].id)).signup_method = DEMO_SIGNUP_METHOD
    await db.commit()
    zeigbar = {leute["admin"].id, leute["mitglied"].id}
    for user_id in zeigbar:
        await _beteiligt(db, user_id, MAINTAINER)  # next to ``leitung``, another visitor
    wer = _Wer()
    async with _client(db, wer) as client:
        gesehen = {}
        for name in ("admin", "root"):
            wer.user = leute[name]
            personen = (await client.get(f"{BASIS}/personen", params=A)).json()
            [zeile] = (await client.get(KURSE, params=A)).json()
            gesehen[name] = {p["user_id"] for p in personen}, {p["user_id"] for p in zeile["leitung"]}
    assert gesehen["admin"] == (zeigbar, zeigbar)
    assert gesehen["root"] == ({22, 23, 24, 25, 26, 27}, zeigbar | {leute["leitung"].id})


async def test_abfragen_haengen_nicht_an_der_zahl_der_kurse(
    db, engine, leute, kurs, lernmodus, ohne_learning  # noqa: F811
) -> None:
    async def anlegen(ab: int, bis: int) -> None:
        for n in range(ab, bis):
            neu = await _kurs(db, 200 + n, f"Kurs {n:02d}")
            person = await _konto(db, 200 + n, f"person-{n}", (1, 4))
            aussen = await _konto(db, 300 + n, f"aussen-{n}", (2, 4))
            _, token = await gruppe_anlegen(db, leute["admin"], 1, neu.course_uuid, f"Gruppe {n}")
            await link_einloesen(db, token, person)
            await _gruppe(db, f"Kunde {n}", neu.course_uuid)
            for wer_leitet in (leute["leitung"], person):
                await _beteiligt(db, wer_leitet.id, MAINTAINER, uuid=neu.course_uuid)
            for wer_besucht in (person, aussen):
                await _besucht(db, wer_besucht, neu)

    wer = _Wer()

    async def messen(client) -> dict[tuple[str, str], tuple[int, int]]:
        ergebnis = {}
        for name in ("root", "admin", "kursleiter", "leitung"):
            wer.user = leute[name]
            for pfad in ("kurse", "personen", "links"):
                for merker in ("_superadmin_cache", "_user_org_cache", "_mfa_policy_cache", "_auth_policy_cache"):
                    getattr(db, merker, {}).clear()  # as in a fresh request
                db.expunge_all()
                with _abfragen(engine) as gezaehlt:
                    antwort = await client.get(f"{BASIS}/{pfad}", params=A)
                ergebnis[name, pfad] = len(antwort.json()), len(gezaehlt)
        return ergebnis

    async with _client(db, wer) as client:
        await anlegen(0, 2)
        await messen(client)  # the first list gives a person her learner id
        wenige = await messen(client)
        await anlegen(2, 20)
        viele = await messen(client)
    assert {n: k for n, (k, _) in viele.items() if n[1] == "kurse"} == {
        (name, "kurse"): 21 for name in ("root", "admin", "kursleiter", "leitung")}
    assert viele["leitung", "personen"][0] == viele["leitung", "links"][0] == 20
    assert {n: a for n, (_, a) in viele.items()} == {n: a for n, (_, a) in wenige.items()}


# --- The way to the course page ----------------------------------------------------------------


def _bestand(werkstatt: list[Course] = (), uebernehmbar: list[Course] = ()) -> httpx.Response:
    return httpx.Response(200, json={
        "werkstatt": [k.course_uuid.removeprefix("course_") for k in werkstatt],
        "uebernehmbar": [k.course_uuid.removeprefix("course_") for k in uebernehmbar]})


async def _knoepfe(client) -> dict[str, tuple[str | None, bool]]:
    """``werkstatt`` and ``uebernehmbar`` by title; empty for whoever gets no list."""
    antwort = await client.get(KURSE, params=A)
    if antwort.status_code == 403:
        return {}
    return {z["titel"]: (z["werkstatt"], z["uebernehmbar"]) for z in antwort.json()}


async def _freigegeben(db, kurs: Course) -> None:  # noqa: F811
    db.add(LearningCourseState(course_id=kurs.id, source_metadata={"werkstatt_freigaben": {"f1": {"hash": "h"}}}))
    await db.commit()


async def _alter_kurs(db) -> Course:
    alt = Course(id=111, name="Alt", public=False, published=True, open_to_contributors=False, org_id=1,
                 course_uuid="course_alt", creation_date="", update_date="")
    db.add(alt)
    await db.commit()
    return alt


@pytest.mark.parametrize("demo", [False, True])
async def test_liste_und_kursseite_sagen_dasselbe(db, leute, kurs, learning, demo) -> None:  # noqa: F811
    """What a row offers is what ``kurszugang`` then gives her, for everybody and every course."""
    (await db.get(Organization, 1)).is_demo = demo
    entwurf, alt = await _kurs(db, 110, "Entwurf", published=False), await _alter_kurs(db)
    for name in ("maintainer", "kursleiter"):
        await _beteiligt(db, leute[name].id, MAINTAINER, uuid=entwurf.course_uuid)
    await _beteiligt(db, leute["fremd"].id, MAINTAINER)  # a lead's entry left over without a membership
    await _beteiligt(db, leute["leitung"].id, MAINTAINER, uuid=alt.course_uuid)
    alle = [kurs, entwurf, alt]

    async def zugang(person, k: Course) -> str | None:
        try:
            return "aendern" if (await kurszugang(db, person, k.course_uuid)).darf_aendern else "ansehen"
        except KursFehlt:
            return None

    gesehen = {}
    wer = _Wer()
    async with _client(db, wer) as client:
        for name, person in leute.items():
            wer.user = person
            learning.antwort = _bestand(werkstatt=alle)
            in_werkstatt = await _knoepfe(client)
            learning.antwort = _bestand(uebernehmbar=alle)
            ausserhalb = await _knoepfe(client)
            for k in alle:
                darf = await zugang(person, k)
                assert in_werkstatt.get(k.name, (None, False)) == (darf, False), (name, k.name)
                assert ausserhalb.get(k.name, (None, False)) == (None, darf == "aendern"), (name, k.name)
                if darf:
                    gesehen[name, k.name] = darf
    admin = "ansehen" if demo else "aendern"
    assert gesehen == {
        **{("root", k): "aendern" for k in ("Kurs A", "Entwurf")}, **{("admin", k): admin for k in ("Kurs A", "Entwurf")},
        ("maintainer", "Entwurf"): "ansehen", ("kursleiter", "Entwurf"): "ansehen", ("leitung", "Kurs A"): "ansehen",
    }


async def test_werkstatt_weiss_learning_nicht_die_freigabe(db, leute, kurs, learning) -> None:  # noqa: F811
    """A course counts before its first release, and no longer once it has left the Werkstatt."""
    entwurf, dritter = await _kurs(db, 110, "Entwurf", published=False), await _kurs(db, 112, "Dritter")
    await _freigegeben(db, kurs)
    learning.antwort = _bestand(werkstatt=[entwurf], uebernehmbar=[dritter])
    wer = _Wer()
    wer.user = leute["admin"]
    async with _client(db, wer) as client:
        assert await _knoepfe(client) == {
            "Kurs A": (None, False), "Entwurf": ("aendern", False), "Dritter": (None, True)}


async def test_eine_frage_an_learning_je_liste(db, leute, kurs, learning) -> None:  # noqa: F811
    """About the courses whose page she may open; without any there is no question and no learner id."""
    dritter = await _kurs(db, 112, "Dritter")
    await _alter_kurs(db)
    learning.antwort = _bestand()
    wer = _Wer()
    gefragt = {}
    async with _client(db, wer) as client:
        for name in ("root", "admin", "leitung", "kursleiter"):
            wer.user = leute[name]
            learning.anfragen.clear()
            await _knoepfe(client)
            gefragt[name] = [
                (a.url.path, a.headers["X-Learning-Actor"], set(json.loads(a.content)["course_ids"]))
                for a in learning.anfragen]
        wer.user = leute["admin_b"]
        await db.execute(delete(Course).where(Course.org_id == 2))
        await db.commit()
        learning.anfragen.clear()
        assert (await client.get(KURSE, params={"org_id": 2})).json() == [] and learning.anfragen == []
    pfad, eins, drei = "/api/v1/kursseite/bestand", KURS.removeprefix("course_"), dritter.course_uuid.removeprefix("course_")
    assert gefragt == {
        "root": [(pfad, "lh-0-user_root-konto", {eins, drei})], "admin": [(pfad, "lh-1-user_admin-a", {eins, drei})],
        "leitung": [(pfad, "lh-1-user_leitung-a", {eins})], "kursleiter": [],
    }
    assert set(await _kennungen(db)) == {leute["admin"].id, leute["leitung"].id}


@pytest.mark.parametrize("grund", ["kein anschluss", "fehler", "kennung vergeben"])
async def test_ohne_antwort_gilt_die_freigabe(db, leute, kurs, learning, grund) -> None:  # noqa: F811
    """The list appears all the same; nothing can be taken over then."""
    await _kurs(db, 110, "Entwurf", published=False)
    alt = await _alter_kurs(db)
    for k in (kurs, alt):
        await _freigegeben(db, k)
    learning.antwort = httpx.ConnectError("x") if grund == "kein anschluss" else httpx.Response(500)
    if grund == "kennung vergeben":
        for user_id, name in ((leute["mitglied"].id, "admin-a"), (leute["mitwirkend"].id, "leitung-a")):
            db.add(LearningPerson(user_id=user_id, actor_id=f"lh-1-user_{name}"))
        await db.commit()
    wer = _Wer()
    async with _client(db, wer) as client:
        wer.user = leute["admin"]
        # „Alt“ has no page: without a Learning id nobody can open one.
        assert await _knoepfe(client) == {
            "Kurs A": ("aendern", False), "Entwurf": (None, False), "Alt": (None, False)}
        wer.user = leute["leitung"]
        assert await _knoepfe(client) == {"Kurs A": ("ansehen", False)}
        wer.user = leute["kursleiter"]
        assert (await _knoepfe(client))["Kurs A"] == (None, False)
    assert len(learning.anfragen) == (0 if grund == "kennung vergeben" else 2)


# --- Changing the visibility -------------------------------------------------------------------


async def test_sichtbarkeit_aendern_steht_im_protokoll(db, leute, kurs, lernmodus) -> None:  # noqa: F811
    wer = _Wer()
    wer.user = leute["leitung"]
    async with _client(db, wer) as client:
        for sicht in (SICHT_ALLE, SICHT_ALLE, SICHT_BESTIMMTE):
            antwort = await client.put(f"{KURSE}/{KURS}/sichtbarkeit", json={"sichtbarkeit": sicht})
            assert (antwort.status_code, antwort.content) == (204, b"")
            assert (await client.get(KURSE, params=A)).json()[0]["sichtbarkeit"] == sicht
    assert await _protokoll(db) == [
        (kurs.id, "sicht", None, SICHT_ALLE, 25), (kurs.id, "sicht", SICHT_ALLE, SICHT_BESTIMMTE, 25)]
    await db.refresh(kurs)
    assert kurs.public is False


@pytest.fixture
async def oeffentlich(db, kurs) -> Course:  # noqa: F811
    """``kurs``, readable without signing in."""
    kurs.public = True
    await db.commit()
    return kurs


@pytest.mark.parametrize("vorher", [None, SICHT_ALLE, SICHT_BESTIMMTE])
async def test_bestimmte_verlangt_die_anmeldung(db, leute, oeffentlich, lernmodus, vorher) -> None:  # noqa: F811
    """Also if „bestimmte“ was chosen before: the course was readable by anybody all the same."""
    if vorher is not None:
        await sicht_setzen(db, oeffentlich.id, vorher, None)
        await db.commit()
    protokoll = len(await _protokoll(db))
    assert (await _pruefen(db, AnonymousUser(), KURS)).allowed
    wer = _Wer()
    wer.user = leute["leitung"]
    async with _client(db, wer) as client:
        assert (await client.get(KURSE, params=A)).json()[0]["ohne_anmeldung"] is True
        for _ in range(2):  # the second time there is nothing left to change
            antwort = await client.put(f"{KURSE}/{KURS}/sichtbarkeit", json={"sichtbarkeit": SICHT_BESTIMMTE})
            assert antwort.status_code == 204
        [zeile] = (await client.get(KURSE, params=A)).json()
    assert (zeile["ohne_anmeldung"], zeile["sichtbarkeit"]) == (False, SICHT_BESTIMMTE)
    assert not (await _pruefen(db, AnonymousUser(), KURS)).allowed
    sicht = [] if vorher == SICHT_BESTIMMTE else [(oeffentlich.id, "sicht", vorher, SICHT_BESTIMMTE, 25)]
    assert (await _protokoll(db))[protokoll:] == [
        *sicht, (oeffentlich.id, "sicht", "ohne_anmeldung", SICHT_BESTIMMTE, 25)]


async def test_bestimmte_leert_den_zwischenspeicher(db, leute, oeffentlich) -> None:  # noqa: F811
    """What anybody may read is cached; the hooks that clear it (``core/events``) hear ORM updates only."""
    gehoert: list[tuple[str, bool]] = []

    def hoeren(_mapper, _verbindung, ziel) -> None:
        gehoert.append((ziel.course_uuid, ziel.public))

    event.listen(Course, "after_update", hoeren)
    try:
        await sichtbarkeit_aendern(db, leute["admin"], KURS, SICHT_BESTIMMTE, False)
    finally:
        event.remove(Course, "after_update", hoeren)
    assert gehoert == [(KURS, False)]


async def test_bestimmte_gilt_in_der_oeffentlichen_liste_sofort(db, org, leute, oeffentlich, monkeypatch) -> None:  # noqa: F811
    """Saved without the provider ever being loaded, as a request of its own does it."""
    abgelegt: dict[str, str] = {}
    redis = SimpleNamespace(
        get=abgelegt.get, setex=lambda name, _dauer, wert: abgelegt.update({name: wert}),
        keys=lambda muster: [name for name in abgelegt if fnmatch(name, muster)],
        delete=lambda *namen: [abgelegt.pop(name, None) for name in namen],
    )
    monkeypatch.setattr("src.services.courses.cache.get_redis_client", lambda: redis)
    with monkeypatch.context() as nur_hier:  # under TESTING they are not registered
        haken = _capture_hooks(nur_hier)
    slug, org_id = org.slug, org.id

    async def liste() -> list[str]:
        return [k.course_uuid for k in await get_courses_orgslug(_request(), AnonymousUser(), slug, db)]

    assert KURS in await liste()
    assert abgelegt
    akteur = await db.get(User, leute["admin"].id)
    db.expunge(await db.get(Organization, org_id))
    an_der_sitzung = (Course, "after_update"), (Session, "after_commit")
    for ziel, name in an_der_sitzung:
        event.listen(ziel, name, haken[(ziel, name)])
    try:
        await sichtbarkeit_aendern(db, akteur, KURS, SICHT_BESTIMMTE, False)
    finally:
        for ziel, name in an_der_sitzung:
            event.remove(ziel, name, haken[(ziel, name)])
    assert KURS not in await liste()


async def test_sperren_in_der_vereinbarten_reihenfolge(db, leute, oeffentlich) -> None:  # noqa: F811
    """Provider, visibility, course: anything else could deadlock with whoever links a customer."""
    gesperrt: list[str] = []

    def merken(ausfuehrung) -> None:
        if getattr(ausfuehrung.statement, "_for_update_arg", None) is not None:
            gesperrt.append(ausfuehrung.statement.get_final_froms()[0].name)

    event.listen(db.sync_session, "do_orm_execute", merken)
    try:
        await sichtbarkeit_aendern(db, leute["admin"], KURS, SICHT_BESTIMMTE, False)
    finally:
        event.remove(db.sync_session, "do_orm_execute", merken)
    assert gesperrt == ["organization", "learning_kurs_sicht", "course"]


async def test_nur_das_ausdrueckliche_bestimmte_verlangt_die_anmeldung(
    db, leute, oeffentlich, lernmodus  # noqa: F811
) -> None:
    """Neither „alle“, nor a refused request, nor linking a customer changes who reads without signing in."""
    gruppe = UserGroup(name="Musterkunde", description=f"{DESCRIPTION_PREFIX}Musterkunde", org_id=1,
                       usergroup_uuid="usergroup_muster", creation_date="", update_date="")
    db.add(gruppe)
    await db.commit()
    gruppe_id, course_id = gruppe.id, oeffentlich.id

    async def lesbar() -> bool:
        await db.refresh(await db.get(Course, course_id))
        return (await _pruefen(db, AnonymousUser(), KURS)).allowed

    wer = _Wer()
    async with _client(db, wer) as client:
        async def stellen(sicht: str) -> int:
            antwort = await client.put(f"{KURSE}/{KURS}/sichtbarkeit", json={"sichtbarkeit": sicht})
            return antwort.status_code

        wer.user = leute["admin"]
        assert (await stellen(SICHT_ALLE), await lesbar()) == (204, True)
        protokoll = await _protokoll(db)
        for name in ("maintainer", "kursleiter", "mitwirkend", "mitglied", "fremd", "admin_b"):
            wer.user = leute[name]
            assert (await stellen(SICHT_BESTIMMTE), await lesbar()) == (403, True), name
        assert (await sicht_von(db, course_id), await _protokoll(db)) == (SICHT_ALLE, protokoll)

        with patch("src.services.users.usergroups.dispatch_webhooks", new_callable=AsyncMock):
            await add_resources_to_usergroup(_request(), db, leute["admin"], gruppe_id, KURS)
        assert (await sicht_von(db, course_id), await lesbar()) == (SICHT_BESTIMMTE, True)


async def test_null_laesst_sich_nicht_setzen(db, leute, kurs, lernmodus) -> None:  # noqa: F811
    wer = _Wer()
    wer.user = leute["admin"]
    async with _client(db, wer) as client:
        for body in ({"sichtbarkeit": None}, {}, {"sichtbarkeit": "public"}, {"sichtbarkeit": "alle", "public": True}):
            assert (await client.put(f"{KURSE}/{KURS}/sichtbarkeit", json=body)).status_code == 422, body
    assert await sicht_von(db, kurs.id) is None


async def test_kursleiter_oeffnet_fremden_beschraenkten_kurs_nicht(db, leute, kurs, lernmodus) -> None:  # noqa: F811
    """She could not even open it herself; role_id 2 may edit it, but not decide who sees it."""
    await _gruppe(db, "Musterkunde", KURS)
    await sicht_setzen(db, kurs.id, SICHT_BESTIMMTE, None)
    await db.commit()
    assert not (await _pruefen(db, leute["kursleiter"], KURS)).allowed
    wer = _Wer()
    async with _client(db, wer) as client:
        for name in ("kursleiter", "maintainer"):
            wer.user = leute[name]
            antwort = await client.put(f"{KURSE}/{KURS}/sichtbarkeit",
                                       json={"sichtbarkeit": SICHT_ALLE, "bestaetigt": True})
            assert (antwort.status_code, antwort.json()) == (403, {"detail": NICHT_ERLAUBT}), name
    assert await sicht_von(db, kurs.id) == SICHT_BESTIMMTE


@pytest.mark.parametrize("vorher", [SICHT_BESTIMMTE, None])
async def test_kundengruppe_verlangt_bestaetigung(db, leute, kurs, lernmodus, vorher) -> None:  # noqa: F811
    await _gruppe(db, "Musterkunde", KURS)
    await _gruppe(db, "Freigabe", KURS, kunde=False)
    await gruppe_anlegen(db, leute["admin"], 1, KURS, "Montag")
    if vorher is not None:
        await sicht_setzen(db, kurs.id, vorher, None)
        await db.commit()
    protokoll, course_id = await _protokoll(db), kurs.id
    wer = _Wer()
    wer.user = leute["leitung"]
    async with _client(db, wer) as client:
        async def stellen(**body):
            return await client.put(f"{KURSE}/{KURS}/sichtbarkeit", json=body)

        frage = await stellen(sichtbarkeit=SICHT_ALLE)
        assert frage.status_code == 409
        assert frage.json()["gruppen"] == ["Musterkunde"] and "Musterkunde" in frage.json()["detail"]
        assert await sicht_von(db, course_id) == vorher and await _protokoll(db) == protokoll
        assert (await stellen(sichtbarkeit=SICHT_ALLE, bestaetigt=True)).status_code == 204
        assert await sicht_von(db, course_id) == SICHT_ALLE
        assert (await stellen(sichtbarkeit=SICHT_ALLE)).status_code == 204  # nothing changes, nothing to ask
        assert (await stellen(sichtbarkeit=SICHT_BESTIMMTE)).status_code == 204


async def test_kurse_der_demo_nie_fuer_alle(db, leute, kurs, lernmodus) -> None:  # noqa: F811
    (await db.get(Organization, 1)).is_demo = True
    await db.commit()
    wer = _Wer()
    wer.user = leute["admin"]
    async with _client(db, wer) as client:
        alle = await client.put(f"{KURSE}/{KURS}/sichtbarkeit", json={"sichtbarkeit": SICHT_ALLE, "bestaetigt": True})
        bestimmte = await client.put(f"{KURSE}/{KURS}/sichtbarkeit", json={"sichtbarkeit": SICHT_BESTIMMTE})
    assert (alle.status_code, alle.json()) == (409, {"detail": NICHT_IN_DER_DEMO, "gruppen": []})
    assert bestimmte.status_code == 204


@pytest.mark.parametrize("ereignis", ["entzogen", "kunde"])
async def test_was_waehrend_des_wartens_geschieht_zaehlt(
    db, engine, leute, kurs, lernmodus, monkeypatch, ereignis  # noqa: F811
) -> None:
    """At the lock somebody else is first: the lead's membership ends, or a customer gets the course."""
    async def entzogen(andere) -> None:
        await andere.execute(delete(UserOrganization).where(UserOrganization.user_id == leute["leitung"].id))
        await andere.commit()

    async def kunde(andere) -> None:
        await _gruppe(andere, "Musterkunde", KURS)

    _an_der_sperre(monkeypatch, engine, entzogen if ereignis == "entzogen" else kunde)
    course_id = kurs.id
    wer = _Wer()
    wer.user = leute["leitung"]
    async with _client(db, wer) as client:
        antwort = await client.put(f"{KURSE}/{KURS}/sichtbarkeit", json={"sichtbarkeit": SICHT_ALLE})
    assert antwort.status_code == (403 if ereignis == "entzogen" else 409)
    async with _sitzungen(engine)() as frisch:
        assert await sicht_von(frisch, course_id) is None


# --- Giving and taking the lead ----------------------------------------------------------------


async def test_leitung_geben_und_nehmen(db, leute, kurs, lernmodus) -> None:  # noqa: F811
    ziel = leute["mitglied"].id
    wer = _Wer()
    wer.user = leute["admin"]
    async with _client(db, wer) as client:
        async def leitende() -> list[int]:
            return [p["user_id"] for p in (await client.get(KURSE, params=A)).json()[0]["leitung"]]

        assert (await client.put(f"{KURSE}/{KURS}/leitung/{ziel}")).status_code == 204
        assert await leitende() == [25, ziel]
        fremd = await client.put(f"{KURSE}/{KURS}/leitung/{leute['fremd'].id}")
        assert (await client.delete(f"{KURSE}/{KURS}/leitung/{ziel}")).status_code == 204
        assert (await client.delete(f"{KURSE}/{KURS}/leitung/{ziel}")).status_code == 204  # already done
        assert await leitende() == [25]
    assert (fremd.status_code, fremd.json()) == (
        403, {"detail": "Die Kursleitung kann nur ein Mitglied dieses Anbieters übernehmen."})
    assert not await leitet(db, ziel, KURS)
    assert [z[1:4] for z in await _protokoll(db)] == [
        ("leitung", None, "MAINTAINER"), ("leitung", "MAINTAINER", None)]


async def test_kursleiter_erfaehrt_warum_leitende_bleiben(db, leute, kurs, lernmodus) -> None:  # noqa: F811
    wer = _Wer()
    wer.user = leute["kursleiter"]
    async with _client(db, wer) as client:
        antwort = await client.delete(f"{BASIS}/personen/{leute['leitung'].id}", params=A)
    assert (antwort.status_code, antwort.json()) == (403, {"detail": LEITET_KURSE})
    assert LEITET_KURSE == "Diese Person leitet Kurse. Entfernen kann sie nur ein Admin."
    assert await rolle_von(db, leute["leitung"], 1) is Rolle.TEILNEHMEND


# --- At the same moment, on PostgreSQL ---------------------------------------------------------


@pytest.mark.parametrize("vorher", [None, SICHT_BESTIMMTE])
@pytest.mark.parametrize("zuerst", ["oeffnen", "verknuepfen"])
async def test_alle_und_kundengruppe_zugleich_postgres(pg, vorher, zuerst) -> None:
    """Whichever comes second waits and sees the other: a customer's course is never open to all unasked."""
    sitzung = _sitzungen(pg)
    gehalten, weiter = asyncio.Event(), asyncio.Event()

    def anhalten(db) -> None:
        """Stop the first one just before its commit."""
        echt = db.commit

        async def commit() -> None:
            gehalten.set()
            await weiter.wait()
            await echt()

        db.commit = commit

    async def oeffnen(db, admin, _gruppe_id: int) -> str:
        try:
            await sichtbarkeit_aendern(db, admin, KURS, SICHT_ALLE, False)
        except Konflikt:
            return "gefragt"
        return "offen"

    async def verknuepfen(db, admin, gruppe_id: int) -> str:
        await add_resources_to_usergroup(_request(), db, admin, gruppe_id, KURS)
        return "verknuepft"

    async with sitzung() as db:
        db.add(Organization(id=1, name="A", slug="a", email="a@example.com", org_uuid="org_a"))
        await db.flush()
        await install_default_elements(db)
        db.add(Course(id=1, name="Kurs", public=False, open_to_contributors=False, org_id=1, course_uuid=KURS))
        admin = await _konto(db, 1, "admin-a", (1, 1))
        gruppe = UserGroup(name="Musterkunde", description=f"{DESCRIPTION_PREFIX}Musterkunde", org_id=1,
                           usergroup_uuid="usergroup_1")
        db.add(gruppe)
        if vorher is not None:
            await sicht_setzen(db, 1, vorher, None)
        await db.commit()
        gruppe_id = gruppe.id

    erster, zweiter = (oeffnen, verknuepfen) if zuerst == "oeffnen" else (verknuepfen, oeffnen)
    with patch("src.services.users.usergroups.dispatch_webhooks", new_callable=AsyncMock):
        async with sitzung() as eine, sitzung() as andere:
            anhalten(eine)
            vorn = asyncio.create_task(erster(eine, admin, gruppe_id))
            await gehalten.wait()
            hinten = asyncio.create_task(zweiter(andere, admin, gruppe_id))
            await asyncio.sleep(0.5)
            assert not hinten.done()
            weiter.set()
            ergebnisse = [await vorn, await hinten]

    assert ergebnisse == (["offen", "verknuepft"] if zuerst == "oeffnen" else ["verknuepft", "gefragt"])
    async with sitzung() as db:
        assert await sicht_von(db, 1) == SICHT_BESTIMMTE
