"""One course list: „Kurse“, „Lernen“, the hand-over and the Lern-Hülle give the same answer."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from io import BytesIO
from itertools import product
from pathlib import Path
from typing import get_args
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from fastapi import UploadFile
from sqlalchemy import event, select

from src.db.courses.activities import Activity, ActivitySubTypeEnum, ActivityTypeEnum
from src.db.courses.courses import Course
from src.db.courses.learning_state import LearningCourseState
from src.db.learning.teil_b import LearningPerson
from src.db.resource_authors import ResourceAuthor, ResourceAuthorshipEnum, ResourceAuthorshipStatusEnum
from src.db.roles import Role
from src.db.trail_runs import TrailRun
from src.db.trails import Trail
from src.db.usergroup_resources import UserGroupResource
from src.db.usergroup_user import UserGroupUser
from src.db.usergroups import UserGroup
from src.db.users import AnonymousUser, APITokenUser, PublicUser
from src.security.rbac import AccessAction, AccessContext, check_resource_access
from src.services.courses.courses import (
    clone_course,
    get_courses_count_orgslug,
    get_courses_orgslug,
    search_courses,
)
from src.services.courses.transfer import import_service
from src.services.courses.transfer.export_service import export_course
from src.services.courses.transfer.models import ImportOptions
from src.services.learning.besuch import besuch_beginnen, besuche_von
from src.services.learning.factory_draft import ActivityDraft
from src.services.learning.kurs_kennung import _course_id
from src.services.learning.personen import actor_von
from src.services.learning.sichtbarkeit import SICHT_ALLE, SICHT_BESTIMMTE, sicht_setzen
from src.services.learning.uebungen import UEBUNGSARTEN
from src.services.learning.verwaltung import gruppe_anlegen, kurse_der_person, link_einloesen
from src.services.learning.werkstatt_stand import WerkstattStandWrite, apply_werkstatt_stand
from src.services.search.search import search_across_org
from src.tests.conftest import ADMIN_RIGHTS
from src.tests.learning.test_alle_nur_lesen import ANGEBOT
from src.tests.learning.test_bootstrap import SERVICE_HEADER, SERVICE_KEY
from src.tests.learning.test_verwaltung import (  # noqa: F401  (fixtures)
    _konto,
    _kurs,
    _mitglied,
    _request,
    _rolle_anlegen,
    _titel,
    kurs_a,
    kurs_b,
    kurs_gruppe,
    kurs_intern,
    leute,
    org2,
    rollen,
)
from src.tests.learning.test_verwaltung_routen import _Wer, _client, lernmodus  # noqa: F401

pytestmark = pytest.mark.asyncio

UEBERSICHT = "/api/v1/learning/verwaltung/kursuebersicht"
UEBERGABE = "/api/v1/learning/uebergabe"
KEY = {SERVICE_HEADER: SERVICE_KEY}
BEGINN = datetime(2026, 11, 3, 9, 30, tzinfo=timezone.utc)


async def _autor(db, kurs: Course, person: PublicUser, art=ResourceAuthorshipEnum.CREATOR,
                 status=ResourceAuthorshipStatusEnum.ACTIVE) -> None:
    now = str(datetime.now())
    db.add(ResourceAuthor(resource_uuid=kurs.course_uuid, user_id=person.id, authorship=art,
                          authorship_status=status, creation_date=now, update_date=now))
    await db.commit()


async def _sicht(db, kurs: Course, sicht: str | None) -> None:
    if sicht is not None:
        await sicht_setzen(db, kurs.id, sicht, None)
        await db.commit()


async def _ohne_kennung(db, org_id: int, course_id: int = 190, published: bool = True) -> Course:
    kurs = Course(id=course_id, name="Kurs ohne Kennung", public=False, published=published, open_to_contributors=False,
                  org_id=org_id, course_uuid=f"course_alt{course_id}", creation_date="", update_date="")
    db.add(kurs)
    await db.commit()
    return kurs


@contextmanager
def _abfragen(engine):
    gezaehlt: list[str] = []

    def merken(_conn, _cursor, statement, *_rest) -> None:
        gezaehlt.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", merken)
    try:
        yield gezaehlt
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", merken)


# The learning area ----------------------------------------------------------


BEARBEITEN = {"root", "admin", "betreuer", "autor", "leitung"}
MITGLIED_A = BEARBEITEN | {"kursleiter", "gruppenmitglied", "teilnehmend"}


async def test_tabelle_rolle_sicht_veroeffentlicht(db, org, org2, leute, lernmodus) -> None:  # noqa: F811
    """Role x visibility x published (x group): list, course check, hand-over and Hülle agree in every row."""
    await _rolle_anlegen(db, org, 2, "Maintainer")
    personen = {
        "root": leute["root"], "admin": leute["admin_a"], "kursleiter": leute["leiter_a"],
        "betreuer": await _konto(db, 40, "betreuer-a", org_id=org.id, role_id=2),
        "autor": await _konto(db, 41, "autor-a", org_id=org.id, role_id=4),
        "leitung": await _konto(db, 42, "leitung-a", org_id=org.id, role_id=4),
        "gruppenmitglied": leute["person_a"],
        "teilnehmend": await _konto(db, 43, "teilnehmend-a", org_id=org.id, role_id=4),
        "fremd": leute["leiter_b"], "ohne_mitgliedschaft": leute["neu"],
    }
    await _mitglied(db, leute["root"].id, org.id)
    db.add(LearningPerson(user_id=leute["neu"].id, actor_id="lh-ohne-mitgliedschaft"))  # had one once
    await db.commit()
    zeilen = {}
    for nummer, (sicht, veroeffentlicht, gruppe) in enumerate(
        product((None, SICHT_BESTIMMTE, SICHT_ALLE), (True, False), (False, True)), start=1
    ):
        kurs = await _kurs(db, 300 + nummer, org.id, f"Kurs {nummer:02d}", 300 + nummer, published=veroeffentlicht)
        await _sicht(db, kurs, sicht)
        await _autor(db, kurs, personen["autor"])
        await _autor(db, kurs, personen["leitung"], ResourceAuthorshipEnum.MAINTAINER)
        if gruppe:
            _, token = await gruppe_anlegen(db, leute["admin_a"], org.id, kurs.course_uuid, "Montag")
            await link_einloesen(db, token, personen["gruppenmitglied"])
        zeilen[kurs.course_uuid] = (sicht, veroeffentlicht, gruppe)

    def darf_lesen(wer: str, sicht: str | None, gruppe: bool) -> bool:
        if wer in BEARBEITEN or (sicht == SICHT_ALLE and wer != "ohne_mitgliedschaft"):
            return True
        return wer == "gruppenmitglied" if gruppe else wer in MITGLIED_A

    wer_fragt = _Wer()
    abweichungen, erlaubte = [], 0
    async with _client(db, wer_fragt) as client:
        for wer, person in personen.items():
            wer_fragt.user = person
            liste = {k["course_uuid"] for k in (await client.get(UEBERSICHT)).json()["kurse"]}
            huelle = await client.get(f"/api/v1/learning/personen/{await actor_von(db, person)}/kurse", headers=KEY)
            assert huelle.status_code == (404 if wer == "ohne_mitgliedschaft" else 200)
            in_huelle = {k["course_id"] for k in huelle.json().get("kurse", [])}
            for course_uuid, (sicht, veroeffentlicht, gruppe) in zeilen.items():
                kennung = course_uuid.removeprefix("course_")
                pruefung = await check_resource_access(
                    _request(), db, person, course_uuid, AccessAction.READ, context=AccessContext.DASHBOARD,
                    raise_on_deny=False)
                uebergabe = await client.post(UEBERGABE, json={"course_id": kennung})
                antworten = (course_uuid in liste, uebergabe.status_code == 200, kennung in in_huelle,
                             pruefung.allowed)
                # Drafts are for editing: whoever may do that opens them on the course page, never to learn.
                erwartet = darf_lesen(wer, sicht, gruppe) if veroeffentlicht else False
                seite = erwartet if veroeffentlicht else wer in BEARBEITEN
                erlaubte += erwartet
                if antworten != (erwartet,) * 3 + (seite,):
                    abweichungen.append((wer, sicht, veroeffentlicht, gruppe, antworten))

    assert abweichungen == []
    assert 0 < erlaubte < len(personen) * 6  # both answers occur among the published ones


async def test_kurs_eines_fremden_anbieters_mit_alle_erscheint(
    db, org, org2, leute, kurs_a, kurs_b, mock_request  # noqa: F811
) -> None:
    person = leute["person_a"]
    assert _titel(await kurse_der_person(mock_request, db, person)) == ["Kurs A"]

    await _sicht(db, kurs_b, SICHT_BESTIMMTE)
    assert _titel(await kurse_der_person(mock_request, db, person)) == ["Kurs A"]
    await _sicht(db, kurs_b, SICHT_ALLE)  # the very next look shows it
    eigener, fremder = await kurse_der_person(mock_request, db, person)
    assert (eigener.org_id, eigener.org_uuid, eigener.sichtbarkeit) == (org.id, org.org_uuid, None)
    assert (fremder.titel, fremder.org_id, fremder.org_uuid, fremder.sichtbarkeit) == (
        "Kurs B", org2.id, org2.org_uuid, SICHT_ALLE)
    assert _titel(await kurse_der_person(mock_request, db, person, org_id=org2.id)) == ["Kurs B"]
    await _sicht(db, kurs_b, SICHT_BESTIMMTE)
    assert _titel(await kurse_der_person(mock_request, db, person)) == ["Kurs A"]


async def test_ohne_mitgliedschaft_leer(db, leute, kurs_a, kurs_b, mock_request) -> None:  # noqa: F811
    await _sicht(db, kurs_a, SICHT_ALLE)
    assert await kurse_der_person(mock_request, db, leute["neu"]) == []


async def test_kurs_ohne_kennung_nur_in_der_liste(db, org, leute, kurs_a, lernmodus) -> None:  # noqa: F811
    await _ohne_kennung(db, org.id)
    person = leute["person_a"]
    wer = _Wer()
    wer.user = person
    async with _client(db, wer) as client:
        liste = (await client.get(UEBERSICHT)).json()["kurse"]
        uebergabe = [await client.post(UEBERGABE, json={"course_id": c}) for c in ("alt190", "course_alt190", "None")]
        huelle = await client.get(f"/api/v1/learning/personen/{await actor_von(db, person)}/kurse", headers=KEY)

    assert [(k["titel"], k["course_id"]) for k in liste] == [
        ("Kurs A", _course_id(kurs_a)), ("Kurs ohne Kennung", None)]
    assert [a.status_code for a in uebergabe] == [403] * 3
    assert huelle.json() == {"kurse": [{"course_id": _course_id(kurs_a), "titel": "Kurs A"}]}


async def test_unveroeffentlichte_fehlen(db, org, leute, kurs_a, kurs_intern, mock_request) -> None:  # noqa: F811
    """Also for whoever may open them: the course's author, its lead, an Admin, Root, all in its group."""
    autor, leitung, admin, root = (leute[n] for n in ("person_a", "leiter_a", "admin_a", "root"))
    await _mitglied(db, root.id, org.id)
    await _sicht(db, kurs_intern, SICHT_ALLE)
    await _autor(db, kurs_intern, autor)
    await _autor(db, kurs_intern, leitung, ResourceAuthorshipEnum.MAINTAINER)
    _, token = await gruppe_anlegen(db, admin, org.id, kurs_intern.course_uuid, "Montag")
    for person in (autor, leitung, admin, root):
        await link_einloesen(db, token, person)
        assert _titel(await kurse_der_person(mock_request, db, person)) == ["Kurs A"], person.username


async def test_besucht_und_leitet(db, org, org2, leute, kurs_a, kurs_gruppe, mock_request) -> None:  # noqa: F811
    person = leute["person_a"]
    await _autor(db, kurs_gruppe, person, ResourceAuthorshipEnum.MAINTAINER)
    kurs_a.description, kurs_a.thumbnail_image = "Worum es geht", "bild.webp"
    await besuch_beginnen(db, person.id, kurs_a, BEGINN)
    await besuch_beginnen(db, leute["admin_a"].id, kurs_gruppe, BEGINN)  # somebody else's visit
    lauf = (await db.execute(select(TrailRun).where(TrailRun.user_id == person.id))).scalars().one()
    lauf.update_date = str((BEGINN + timedelta(days=2)).astimezone().replace(tzinfo=None))
    await db.commit()

    besucht, geleitet = await kurse_der_person(mock_request, db, person)
    assert (besucht.beschreibung, besucht.bild) == ("Worum es geht", "bild.webp")
    assert (besucht.leitet, besucht.besucht_am, besucht.zuletzt) == (False, BEGINN, BEGINN + timedelta(days=2))
    assert (geleitet.beschreibung, geleitet.bild) == ("", None)
    assert (geleitet.leitet, geleitet.besucht_am, geleitet.zuletzt) == (True, None, None)

    # A second run of the same course, in the trail of another provider: first begin, latest change.
    db.add(Trail(id=77, user_id=person.id, org_id=org2.id, trail_uuid="trail_77", creation_date="", update_date=""))
    await db.commit()
    frueher = str((BEGINN - timedelta(days=5)).astimezone().replace(tzinfo=None))
    db.add(TrailRun(trail_id=77, course_id=kurs_a.id, org_id=org2.id, user_id=person.id,
                    creation_date=frueher, update_date=frueher))
    await db.commit()
    besucht = (await kurse_der_person(mock_request, db, person))[0]
    assert (besucht.besucht_am, besucht.zuletzt) == (BEGINN - timedelta(days=5), BEGINN + timedelta(days=2))
    assert await besuche_von(db, person.id) == {kurs_a.id: BEGINN - timedelta(days=5)}


async def _seite(db, kurs: Course, art: str | None, published: bool = True) -> Activity:
    """A page as Learning writes it, or LearnHouse's own (no ``art``)."""
    seite = Activity(
        name="Seite", activity_type=ActivityTypeEnum.TYPE_DYNAMIC,
        activity_sub_type=ActivitySubTypeEnum.SUBTYPE_DYNAMIC_PAGE, content={}, details={}, published=published,
        org_id=kurs.org_id, course_id=kurs.id, activity_uuid=f"activity_{uuid4()}", creation_date="", update_date="",
        extra_metadata={"learning_kind": art} if art else None)
    db.add(seite)
    await db.commit()
    return seite


async def _stand(db, kurs: Course, **source_metadata) -> LearningCourseState:
    """The course's own Learning state; empty unless something is given."""
    stand = LearningCourseState(course_id=kurs.id, source_metadata=source_metadata)
    db.add(stand)
    await db.commit()
    return stand


FABRIK = {"factory_draft": {"factory_job_id": "j"}}
WERKSTATT = {"werkstatt_freigaben": {"f1": {"hash": "h", "result": {}}}}


async def _freigeben(db, kurs: Course, stand: LearningCourseState, art: str = "task") -> None:
    """A release of the Werkstatt as it is really written."""
    await apply_werkstatt_stand(db_session=db, course=kurs, state=stand, payload=WerkstattStandWrite.model_validate({
        "expected_revision": stand.revision, "freigabe_id": "f1",
        "kapitel": [{"titel": "Kapitel", "eintraege": [
            {"key": "e1", "art": art, "titel": "Seite", "markdown": "Text", "prompt": "Frage"}]}]}))
    await db.commit()


async def _mit_uebungen(db, person) -> list[str]:
    return [k.titel for k in await kurse_der_person(_request(), db, person) if k.hat_uebungen]


@pytest.mark.parametrize("seiten, erwartet", [
    ([], False),
    ([(None, True)], False),
    ([("lesson", True), ("bewertung", True)], False),
    ([("task", False), ("quiz", False), ("lesson", True)], False),
    ([("lesson", True), ("task", True)], True),
    *(([(art, True)], True) for art in ("quiz", "open", "case", "code", "penecho_canvas")),
])
async def test_hat_uebungen(db, org, leute, kurs_a, seiten, erwartet) -> None:  # noqa: F811
    ohne_kennung = await _ohne_kennung(db, org.id)
    for kurs in (kurs_a, ohne_kennung):
        await _stand(db, kurs, **FABRIK)
        for art, veroeffentlicht in seiten:
            await _seite(db, kurs, art, veroeffentlicht)
    assert await _mit_uebungen(db, leute["person_a"]) == (["Kurs A"] if erwartet else [])


def test_jede_aufgabenart_der_kursfabrik_ist_eine_uebung() -> None:
    assert set(UEBUNGSARTEN) == {"task", *get_args(ActivityDraft.model_fields["type"].annotation)}


async def test_hat_uebungen_bleibt_beim_zuruecksetzen_der_pruefung(db, leute, kurs_a) -> None:  # noqa: F811
    """Changes requested after the publication: what is online can still be practised."""
    await _seite(db, kurs_a, "quiz")
    stand = await _stand(db, kurs_a, **FABRIK)
    stand.review_status = "approved"
    await db.commit()
    assert await _mit_uebungen(db, leute["person_a"]) == ["Kurs A"]
    stand.review_status = "changes_requested"
    await db.commit()
    assert await _mit_uebungen(db, leute["person_a"]) == ["Kurs A"]


@pytest.mark.parametrize("art, erwartet", [("lesson", []), ("bewertung", []), ("task", ["Kurs A"])])
async def test_hat_uebungen_nach_werkstatt_freigabe(db, leute, kurs_a, art, erwartet) -> None:  # noqa: F811
    """By the release as it is really written; one with a lesson only brings nothing to practise."""
    await _freigeben(db, kurs_a, await _stand(db, kurs_a), art)
    assert await _mit_uebungen(db, leute["person_a"]) == erwartet


@pytest.mark.parametrize("stand, erwartet", [
    (None, []),
    ({}, []),
    ({"factory_draft": None}, []),
    ({"werkstatt_freigaben": {}}, []),
    ({"anderes": {"a": 1}}, []),
    (FABRIK, ["Kurs A"]),
    (WERKSTATT, ["Kurs A"]),
    ({**FABRIK, **WERKSTATT}, ["Kurs A"]),
])
async def test_hat_uebungen_verlangt_eigenen_learning_stand(db, leute, kurs_a, stand, erwartet) -> None:  # noqa: F811
    """An empty state says nothing: looking at any course creates one."""
    await _seite(db, kurs_a, "task")
    if stand is not None:
        await _stand(db, kurs_a, **stand)
    assert await _mit_uebungen(db, leute["person_a"]) == erwartet


async def _kopieren(db, kurs: Course, person) -> Course:
    kopie = await clone_course(_request(), kurs.course_uuid, person, db)
    return await db.get(Course, kopie.id)


async def _ein_und_ausfuehren(db, kurs: Course, person) -> Course:
    """The course's own export package, uploaded and imported again."""
    paket = Path(await export_course(_request(), kurs.course_uuid, person, db)).read_bytes()
    analyse = await import_service.analyze_import_package(
        _request(), UploadFile(BytesIO(paket), filename="kurs.zip"), kurs.org_id, person, db)
    ergebnis = await import_service.import_courses(
        _request(), analyse.temp_id, kurs.org_id,
        ImportOptions(course_uuids=[kurs.course_uuid], name_prefix="Import", set_private=True, set_unpublished=True),
        person, db)
    [eintrag] = ergebnis.courses
    assert eintrag.success, eintrag.error
    return (await db.execute(select(Course).where(Course.course_uuid == eintrag.new_uuid))).scalars().one()


@pytest.mark.parametrize("weg", [_kopieren, _ein_und_ausfuehren])
async def test_kopierter_kurs_hat_keine_uebungen(
    db, leute, kurs_a, monkeypatch, tmp_path, weg  # noqa: F811
) -> None:
    """Its pages stay marked as exercises for the embedding, but the engine knows only the original."""
    monkeypatch.chdir(tmp_path)  # both write below content/
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))  # for the package
    for modul in ("src.services.courses.courses", "src.services.courses.transfer.import_service"):
        for grenze in ("check_limits_with_usage", "increase_feature_usage"):
            monkeypatch.setattr(f"{modul}.{grenze}", AsyncMock())
    (await db.get(Role, 1)).rights = ADMIN_RIGHTS.model_dump()
    stand = await _stand(db, kurs_a)
    await _freigeben(db, kurs_a, stand)

    neu = await weg(db, kurs_a, leute["admin_a"])
    neu.name, neu.published = "Neu", True
    await db.commit()

    [seite] = (await db.execute(select(Activity).where(Activity.course_id == neu.id))).scalars().all()
    assert (seite.published, seite.extra_metadata["learning_kind"]) == (True, "task")
    assert {"Kurs A", "Neu"} <= set(_titel(await kurse_der_person(_request(), db, leute["person_a"])))
    assert await _mit_uebungen(db, leute["person_a"]) == ["Kurs A"]
    stand.review_status = "changes_requested"
    await _stand(db, neu)
    assert await _mit_uebungen(db, leute["person_a"]) == ["Kurs A"]


async def test_bestand_ohne_eintrag_unveraendert(
    db, org, org2, leute, kurs_a, kurs_gruppe, kurs_intern, kurs_b, mock_request  # noqa: F811
) -> None:
    """Without any entry everybody has the list from before, plus the courses without a Learning id."""
    await _ohne_kennung(db, org.id)
    gruppe, token = await gruppe_anlegen(db, leute["leiter_a"], org.id, kurs_gruppe.course_uuid, "Montag")
    await link_einloesen(db, token, leute["person_a"])
    erwartet = {
        "person_a": ["Kurs A", "Kurs Gruppe", "Kurs ohne Kennung"],
        "admin_a": ["Kurs A", "Kurs Gruppe", "Kurs ohne Kennung"],
        "leiter_a": ["Kurs A", "Kurs ohne Kennung"],
        "leiter_b": ["Kurs B"],
        "neu": [],
    }
    for wer, titel in erwartet.items():
        kurse = await kurse_der_person(mock_request, db, leute[wer])
        assert _titel(kurse) == titel, wer
        assert {k.sichtbarkeit for k in kurse} <= {None}
    kurse = await kurse_der_person(mock_request, db, leute["person_a"])
    assert [[(g.id, g.name) for g in k.gruppen] for k in kurse] == [[], [(gruppe.id, "Montag")], []]


async def test_uebersicht_liefert_alle_felder(db, org, leute, kurs_a, lernmodus) -> None:  # noqa: F811
    wer = _Wer()
    wer.user = leute["person_a"]
    await _sicht(db, kurs_a, SICHT_ALLE)
    await besuch_beginnen(db, leute["person_a"].id, kurs_a, BEGINN)
    await db.commit()
    async with _client(db, wer) as client:
        antwort = (await client.get(UEBERSICHT)).json()
    assert antwort["kurse"] == [{
        "course_id": _course_id(kurs_a), "course_uuid": kurs_a.course_uuid, "titel": "Kurs A", "beschreibung": "",
        "bild": None, "org_id": org.id, "org_uuid": org.org_uuid, "sichtbarkeit": SICHT_ALLE, "leitet": False,
        "besucht_am": "2026-11-03T09:30:00Z", "zuletzt": "2026-11-03T09:30:00Z", "hat_uebungen": False, "gruppen": [],
    }]
    assert set(antwort) == {"kurse", "rollen", "verwaltbare_kurse", "darf_verwalten"}


async def _viele_kurse(db, org, org2, ab: int, bis: int) -> None:  # noqa: F811
    """Every kind in turn: own and another provider, with and without group and entry."""
    now = str(datetime.now())
    for n in range(ab, bis):
        kurs = Course(id=1000 + n, name=f"Kurs {n:03d}", public=False, published=True, open_to_contributors=False,
                      org_id=org2.id if n % 5 == 0 else org.id,
                      course_uuid=f"course_00000000-0000-4000-8000-{1000 + n:012d}", creation_date=now, update_date=now)
        db.add(kurs)
        await db.commit()
        if n % 5 in (0, 1):
            await sicht_setzen(db, kurs.id, SICHT_ALLE, None)
        if n % 5 in (1, 2):
            db.add(UserGroupResource(usergroup_id=1, resource_uuid=kurs.course_uuid, org_id=org.id))
        await _seite(db, kurs, "task")
        await _stand(db, kurs, **FABRIK)
    await db.commit()


async def test_zahl_der_abfragen_haengt_nicht_an_der_zahl_der_kurse(
    db, engine, org, org2, leute, mock_request  # noqa: F811
) -> None:
    person = leute["person_a"]
    db.add(UserGroup(id=1, name="Gruppe", description="", org_id=org.id, usergroup_uuid="usergroup_1",
                     creation_date="", update_date=""))
    await db.commit()
    db.add(UserGroupUser(usergroup_id=1, user_id=person.id, org_id=org.id))
    await db.commit()

    async def messen() -> dict[str, tuple[int, int]]:
        ergebnis = {}
        for name, aufruf in {
            "lernen": lambda: kurse_der_person(_request(), db, person),
            "anbieter": lambda: get_courses_orgslug(_request(), person, org.slug, db, limit=100),
            "suche": lambda: search_courses(_request(), person, org.slug, "Kurs", db, limit=100),
        }.items():
            for merker in ("_superadmin_cache", "_user_org_cache", "_mfa_policy_cache", "_auth_policy_cache"):
                getattr(db, merker, {}).clear()  # as in a fresh request
            with _abfragen(engine) as gezaehlt:
                kurse = await aufruf()
            ergebnis[name] = (len(kurse), len(gezaehlt))
        return ergebnis

    await _viele_kurse(db, org, org2, 0, 5)
    wenige = await messen()
    await _viele_kurse(db, org, org2, 5, 50)
    viele = await messen()
    assert {n: k for n, (k, _) in wenige.items()} == {"lernen": 5, "anbieter": 4, "suche": 4}
    assert {n: k for n, (k, _) in viele.items()} == {"lernen": 50, "anbieter": 40, "suche": 40}
    assert {n: a for n, (_, a) in viele.items()} == {n: a for n, (_, a) in wenige.items()}


# LearnHouse's own lists and search ------------------------------------------


async def _learnhouse(db, person, slug: str = "test-org") -> list[str]:
    """What the three queries show; they must agree."""
    liste = [k.name for k in await get_courses_orgslug(_request(), person, slug, db, limit=100)]
    suche = [k.name for k in await search_courses(_request(), person, slug, "Kurs", db, limit=100)]
    ueberall = [k.name for k in (await search_across_org(_request(), person, slug, "Kurs", db, limit=50)).courses]
    assert sorted(liste) == sorted(suche) == sorted(ueberall)
    assert await get_courses_count_orgslug(_request(), person, slug, db) == len(liste)
    return sorted(liste)


async def test_learnhouse_abfragen_zeigen_alle_kurse_mit_lerngruppe(
    db, org, leute, kurs_a, kurs_gruppe  # noqa: F811
) -> None:
    aussen = leute["leiter_a"]
    for name in ("Montag", "Dienstag"):
        _, token = await gruppe_anlegen(db, leute["admin_a"], org.id, kurs_gruppe.course_uuid, name)
        await link_einloesen(db, token, leute["person_a"])
    for sicht, erwartet in ((None, ["Kurs A"]), (SICHT_BESTIMMTE, ["Kurs A"]), (SICHT_ALLE, ["Kurs A", "Kurs Gruppe"])):
        await _sicht(db, kurs_gruppe, sicht)
        assert await _learnhouse(db, aussen) == erwartet, sicht
        assert await _learnhouse(db, leute["person_a"]) == ["Kurs A", "Kurs Gruppe"]  # once, despite two groups


async def test_private_kurse_nur_fuer_mitglieder_des_anbieters(
    db, org, org2, leute, kurs_a, kurs_gruppe, kurs_intern  # noqa: F811
) -> None:
    """R7: an account of provider B does not see A's private courses, nor who wrote them."""
    offen = await _kurs(db, 120, org.id, "Kurs Offen", 20, published=True, public=True)
    for kurs in (kurs_a, kurs_gruppe, kurs_intern, offen):
        await _autor(db, kurs, leute["admin_a2"])
    await _sicht(db, kurs_gruppe, SICHT_BESTIMMTE)
    fremd, ohne = leute["leiter_b"], leute["neu"]
    assert await _learnhouse(db, fremd) == await _learnhouse(db, ohne) == ["Kurs Offen"]
    assert await _learnhouse(db, leute["person_a"]) == ["Kurs A", "Kurs Gruppe", "Kurs Offen"]
    assert await _learnhouse(db, leute["admin_a2"]) == ["Kurs A", "Kurs Gruppe", "Kurs Intern", "Kurs Offen"]

    await _sicht(db, kurs_a, SICHT_ALLE)
    assert await _learnhouse(db, fremd) == ["Kurs A", "Kurs Offen"]
    assert await _learnhouse(db, ohne) == ["Kurs Offen"]
    for kurse in (await get_courses_orgslug(_request(), fremd, org.slug, db),
                  await search_courses(_request(), fremd, org.slug, "Kurs A", db)):
        gezeigt = next(k for k in kurse if k.name == "Kurs A")
        assert "email" not in gezeigt.authors[0].user.model_dump()


async def _wie_kursseite(db, person, *kurse: Course) -> list[str]:
    """What the lists show, which has to be what the course page opens."""
    offen = [
        kurs.name for kurs in kurse
        if (await check_resource_access(_request(), db, person, kurs.course_uuid, AccessAction.READ,
                                        context=AccessContext.DASHBOARD, raise_on_deny=False)).allowed
    ]
    assert await _learnhouse(db, person) == sorted(offen), person.username
    return sorted(offen)


async def test_entwurf_in_eigener_gruppe_nicht_gelistet(db, org, leute, kurs_a, kurs_intern) -> None:  # noqa: F811
    """The group waits for the publication; the author keeps seeing her draft."""
    _, token = await gruppe_anlegen(db, leute["admin_a"], org.id, kurs_intern.course_uuid, "Montag")
    await link_einloesen(db, token, leute["person_a"])
    await _autor(db, kurs_intern, leute["leiter_a"])
    assert await _wie_kursseite(db, leute["person_a"], kurs_a, kurs_intern) == ["Kurs A"]
    assert await _wie_kursseite(db, leute["leiter_a"], kurs_a, kurs_intern) == ["Kurs A", "Kurs Intern"]
    kurs_intern.published = True
    await db.commit()
    assert await _wie_kursseite(db, leute["person_a"], kurs_a, kurs_intern) == ["Kurs A", "Kurs Intern"]


@pytest.mark.parametrize("art", list(ResourceAuthorshipEnum))
async def test_beteiligte_sehen_was_die_kursseite_oeffnet(
    db, org, org2, leute, kurs_a, kurs_gruppe, kurs_intern, art  # noqa: F811
) -> None:
    """Within the provider and outside of it. A REPORTER is no author for the course page."""
    kurse = (kurs_a, kurs_gruppe, kurs_intern)
    await gruppe_anlegen(db, leute["admin_a"], org.id, kurs_gruppe.course_uuid, "Montag")
    for person in (leute["person_a"], leute["leiter_b"]):
        for kurs in kurse:
            await _autor(db, kurs, person, art)
    if art == ResourceAuthorshipEnum.REPORTER:
        innen, aussen = ["Kurs A"], []
    else:
        innen = aussen = ["Kurs A", "Kurs Gruppe", "Kurs Intern"]
    assert await _wie_kursseite(db, leute["person_a"], *kurse) == innen
    assert await _wie_kursseite(db, leute["leiter_b"], *kurse) == aussen


@pytest.mark.parametrize("erste, zweite, gelistet", [
    (("CREATOR", "ACTIVE"), ("REPORTER", "ACTIVE"), True),
    (("REPORTER", "ACTIVE"), ("CREATOR", "ACTIVE"), False),
    (("CREATOR", "INACTIVE"), ("CREATOR", "ACTIVE"), False),
])
async def test_doppelte_beteiligung_zaehlt_die_aelteste_zeile(
    db, org, leute, kurs_intern, erste, zweite, gelistet  # noqa: F811
) -> None:
    person = leute["person_a"]
    for art, status in (erste, zweite):
        await _autor(db, kurs_intern, person, ResourceAuthorshipEnum[art], ResourceAuthorshipStatusEnum[status])
    assert await _wie_kursseite(db, person, kurs_intern) == (["Kurs Intern"] if gelistet else [])


async def test_kurs_einer_bezahlgruppe_nur_fuer_die_gruppe(db, org, leute, kurs_a, kurs_gruppe) -> None:  # noqa: F811
    """A course that is sold stays with its buyers, „alle“ or not."""
    _, token = await gruppe_anlegen(db, leute["admin_a"], org.id, kurs_gruppe.course_uuid, "Montag")
    await link_einloesen(db, token, leute["person_a"])
    await _sicht(db, kurs_gruppe, SICHT_ALLE)
    with patch(ANGEBOT, new=AsyncMock(return_value={"id": 1})):
        assert await _wie_kursseite(db, leute["person_a"], kurs_a, kurs_gruppe) == ["Kurs A", "Kurs Gruppe"]
        assert await _wie_kursseite(db, leute["leiter_a"], kurs_a, kurs_gruppe) == ["Kurs A"]
        assert await _wie_kursseite(db, leute["leiter_b"], kurs_a, kurs_gruppe) == []


@pytest.mark.parametrize("ersteller", ["neu", "person_a", "admin_a", "root"])
async def test_api_schluessel_ohne_kursrecht_sieht_nur_oeffentliche(
    db, org, leute, kurs_a, kurs_intern, ersteller  # noqa: F811
) -> None:
    """Whoever created the key, and also if she wrote the courses herself."""
    await _kurs(db, 120, org.id, "Kurs Offen", 20, published=True, public=True)
    for kurs in (kurs_a, kurs_intern):
        await _autor(db, kurs, leute[ersteller])

    def schluessel(**rechte) -> APITokenUser:
        return APITokenUser(id=0, user_uuid="apitoken_1", username="api_token", org_id=org.id, token_name="Test",
                            rights={"search": {"action_read": True}, **rechte},
                            created_by_user_id=leute[ersteller].id)

    for ohne in (schluessel(), schluessel(courses={"action_read": False, "action_update": True})):
        assert await _learnhouse(db, ohne) == ["Kurs Offen"]
        entwuerfe = await get_courses_orgslug(_request(), ohne, org.slug, db, include_unpublished=True)
        assert [k.name for k in entwuerfe] == ["Kurs Offen"]
    assert await _learnhouse(db, schluessel(courses={"action_read": True})) == ["Kurs A", "Kurs Intern", "Kurs Offen"]


async def test_root_und_api_schluessel_sehen_private_kurse_weiter(
    db, org, leute, kurs_a, kurs_b  # noqa: F811
) -> None:
    """Both may open the provider's private courses without being members there."""
    assert [k.name for k in await get_courses_orgslug(_request(), leute["root"], org.slug, db)] == ["Kurs A"]
    schluessel = APITokenUser(id=0, user_uuid="apitoken_1", username="api_token", org_id=org.id,
                              rights={"courses": {"action_read": True}, "search": {"action_read": True}},
                              token_name="Test", created_by_user_id=leute["neu"].id)
    assert await _learnhouse(db, schluessel) == ["Kurs A"]
    assert await get_courses_orgslug(_request(), schluessel, "other-org", db) == []


async def test_ohne_anmeldung_aendert_alle_nichts(db, org, leute, kurs_a, monkeypatch) -> None:  # noqa: F811
    """The one shared list cache holds what everybody may see; „alle“ must never get into it."""
    offen = await _kurs(db, 120, org.id, "Kurs Offen", 20, published=True, public=True)
    abgelegt: dict[tuple, list] = {}
    monkeypatch.setattr("src.services.courses.cache.get_cached_courses_list", lambda *k: abgelegt.get(k))
    monkeypatch.setattr("src.services.courses.cache.set_cached_courses_list",
                        lambda slug, page, limit, daten: abgelegt.update({(slug, page, limit): daten}))
    for sicht in (None, SICHT_ALLE, SICHT_BESTIMMTE):
        await _sicht(db, kurs_a, sicht)
        for _ in range(2):  # filled, then read
            kurse = await get_courses_orgslug(_request(), AnonymousUser(), org.slug, db)
            assert [k.course_uuid for k in kurse] == [offen.course_uuid]
        assert await get_courses_count_orgslug(_request(), AnonymousUser(), org.slug, db) == 1
    assert len(abgelegt) == 1
