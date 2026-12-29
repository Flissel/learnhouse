"""Visits: one run per person and course, the ways that begin one, the migration, the list and the backfill."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, func, inspect, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlmodel import SQLModel
from sqlmodel.ext.asyncio.session import AsyncSession

import src.routers.learning.practice as practice
from scripts import learning_bestand, learning_besuch_nachtrag, runtime_schema
from src.core.events.database import async_sql_url
from src.db.courses.activities import Activity, ActivitySubTypeEnum, ActivityTypeEnum
from src.db.courses.courses import Course
from src.db.courses.learning_state import LearningCourseState
from src.db.learning.kurse import LearningKursSicht
from src.db.learning.teil_b import LearningPerson
from src.db.organization_config import OrganizationConfig
from src.db.organizations import Organization
from src.db.resource_authors import ResourceAuthor
from src.db.trail_runs import StatusEnum, TrailRun
from src.db.trail_steps import TrailStep
from src.db.trails import Trail, TrailCreate
from src.db.user_organizations import UserOrganization
from src.db.usergroup_resources import UserGroupResource
from src.db.usergroups import UserGroup
from src.db.users import APITokenUser, User
from src.services.admin.admin import _ensure_trail_run, reset_user_progress, unenroll_user
from src.services.courses.certifications import sync_trailrun_status
from src.services.learning import besuch as besuch_dienst
from src.services.learning.besuch import (
    besuch_beginnen,
    besuch_merken,
    besuche_im_anbieter,
    besuche_von,
    verlaeufe_von,
)
from src.services.learning.kunden import DESCRIPTION_PREFIX
from src.services.learning.kurs_kennung import _course_id
from src.services.learning.personen import actor_von, learner_id
from src.services.learning.verwaltung import gruppe_anlegen
from src.services.trail import trail as trail_dienst
from src.tests.learning.test_practice import _practice_client
from src.tests.learning.test_sichtbarkeit import KURS, _request
from src.tests.learning.test_verwaltung import (  # noqa: F401  (fixtures)
    kurs_a,
    kurs_b,
    kurs_gruppe,
    kurs_intern,
    leute,
    org2,
    rollen,
)
from src.tests.learning.test_verwaltung_routen import (  # noqa: F401  (fixtures)
    HUELLE,
    PASSWORT,
    _client,
    _ohne_nebenwirkungen,
    _Wer,
    lernmodus,
)

UEBERGABE = "/api/v1/learning/uebergabe"
BEGINN = datetime(2026, 11, 3, 9, 30, tzinfo=timezone.utc)


async def _anzahl(db, modell) -> int:
    return (await db.execute(select(func.count()).select_from(modell))).scalar_one()


async def _stand(db) -> tuple[int, int]:
    return await _anzahl(db, Trail), await _anzahl(db, TrailRun)


async def _durchlaeufe(db) -> list[tuple[int, int, int]]:
    """(person, course, provider of the trail), so a run in the wrong trail shows."""
    zeilen = await db.execute(
        select(TrailRun.user_id, TrailRun.course_id, Trail.org_id)
        .join(Trail, Trail.id == TrailRun.trail_id).order_by(TrailRun.id)
    )
    return [tuple(z) for z in zeilen.all()]


@pytest.fixture
def meldungen():
    """What a visit reports to the outside, where it does."""
    with patch.object(trail_dienst, "track", new_callable=AsyncMock) as track, \
         patch.object(trail_dienst, "record_audit_event", new_callable=AsyncMock) as audit, \
         patch.object(trail_dienst, "dispatch_webhooks", new_callable=AsyncMock) as webhooks:
        yield track, audit, webhooks


# The entry itself -----------------------------------------------------------


async def test_erstes_ueben_legt_spur_und_durchlauf_an(db, org, org2, leute, kurs_b) -> None:  # noqa: F811
    """The run belongs to the course's provider, also for a person who is no member there."""
    person = leute["person_a"]
    vorher = datetime.now(timezone.utc) - timedelta(seconds=1)

    assert await besuch_beginnen(db, person.id, kurs_b) is True
    await db.commit()

    assert await _durchlaeufe(db) == [(person.id, kurs_b.id, org2.id)]
    lauf = (await db.execute(select(TrailRun))).scalars().one()
    assert (lauf.org_id, lauf.status, lauf.data) == (org2.id, StatusEnum.STATUS_IN_PROGRESS, {})
    assert (await db.execute(select(Trail.trail_uuid))).scalars().one().startswith("trail_")
    besuche = await besuche_von(db, person.id)
    assert list(besuche) == [kurs_b.id] and vorher <= besuche[kurs_b.id] <= datetime.now(timezone.utc)
    assert await besuche_im_anbieter(db, org2.id) == [(person.id, kurs_b.id, besuche[kurs_b.id])]
    assert await besuche_im_anbieter(db, org.id) == []


async def test_zweiter_beginn_aendert_nichts(db, leute, kurs_a, kurs_gruppe) -> None:  # noqa: F811
    """What the backfill and the course page do. Practising again does more, see below."""
    person, kurs_id = leute["person_a"], kurs_a.id
    assert await besuch_beginnen(db, person.id, kurs_a, BEGINN) is True
    await db.commit()
    vorher = (await db.execute(select(TrailRun))).scalars().one().model_dump()

    assert await besuch_beginnen(db, person.id, kurs_a) is False
    assert await besuch_beginnen(db, person.id, kurs_a, BEGINN - timedelta(days=1)) is False
    # A second course joins the same trail.
    assert await besuch_beginnen(db, person.id, kurs_gruppe) is True
    await db.commit()
    assert await _stand(db) == (1, 2)

    db.expire_all()
    lauf = (await db.execute(select(TrailRun).where(TrailRun.course_id == kurs_id))).scalars().one()
    assert lauf.model_dump() == vorher
    assert (await besuche_von(db, person.id))[kurs_id] == BEGINN


async def test_unlesbarer_beginn_verliert_den_besuch_nicht(db, leute, kurs_a) -> None:  # noqa: F811
    await besuch_beginnen(db, 25, kurs_a, BEGINN)
    await db.execute(text("UPDATE trailrun SET creation_date = ''"))
    assert await besuche_von(db, 25) == {kurs_a.id: datetime.fromtimestamp(0, timezone.utc)}


@pytest.mark.parametrize("gewinner_hat_durchlauf", [True, False])
async def test_verlorener_wettlauf(engine, tmp_path, gewinner_hat_durchlauf) -> None:
    """Another connection commits its trail (and run) between our look and our write."""
    datei = tmp_path / "zwei.sqlite"
    zwei = create_async_engine(f"sqlite+aiosqlite:///{datei.as_posix()}")
    async with zwei.begin() as conn:  # ``engine`` has already mapped JSONB to JSON
        await conn.run_sync(SQLModel.metadata.create_all)
    sitzung = async_sessionmaker(zwei, class_=AsyncSession, expire_on_commit=False)
    async with sitzung() as db:
        db.add(Course(id=1, name="Kurs", public=False, open_to_contributors=False, org_id=1, course_uuid=KURS))
        await db.commit()

    zuvorgekommen = []

    @event.listens_for(zwei.sync_engine, "before_cursor_execute")
    def _zuvorkommen(_conn, _cursor, statement, *_rest) -> None:
        if statement.startswith("INSERT INTO trail") and not zuvorgekommen:
            zuvorgekommen.append(statement)
            with sqlite3.connect(datei) as andere:
                andere.execute("INSERT INTO trail (id, org_id, user_id, trail_uuid, creation_date, update_date) "
                               "VALUES (9, 1, 7, 'trail_andere', '', '')")
                if gewinner_hat_durchlauf:
                    andere.execute(
                        "INSERT INTO trailrun (data, status, trail_id, course_id, org_id, user_id, creation_date, "
                        "update_date) VALUES ('{}', 'STATUS_IN_PROGRESS', 9, 1, 1, 7, '', '')")
            andere.close()

    try:
        async with sitzung() as db:
            kurs = await db.get(Course, 1)
            assert await besuch_beginnen(db, 7, kurs) is not gewinner_hat_durchlauf
            kurs.name = "Danach geändert"  # the caller's transaction still works
            await db.commit()
        assert zuvorgekommen
        async with sitzung() as db:
            assert (await db.execute(select(Trail.id))).scalars().all() == [9]
            assert (await db.execute(select(TrailRun.trail_id))).scalars().all() == [9]
            assert (await db.get(Course, 1)).name == "Danach geändert"
    finally:
        await zwei.dispose()


# The ways that begin a visit -------------------------------------------------


async def test_uebergabe_beginnt_den_kurs_einmal(db, org, leute, kurs_a, lernmodus) -> None:  # noqa: F811
    erwartet = [(leute["person_a"].id, kurs_a.id, org.id)]
    wer = _Wer()
    wer.user = leute["person_a"]
    async with _client(db, wer) as client:
        for _ in range(2):
            assert (await client.post(UEBERGABE, json={"course_id": _course_id(kurs_a)})).status_code == 200
    await db.rollback()  # what was not committed is gone
    assert await _durchlaeufe(db) == erwartet


@pytest.mark.parametrize("fehler", ["funktion", "datenbank"])
async def test_uebergabe_gelingt_trotz_fehler_im_besuch(
    db, engine, leute, kurs_a, lernmodus, monkeypatch, fehler  # noqa: F811
) -> None:
    def _scheitern(_conn, _cursor, statement, *_rest) -> None:
        if fehler == "datenbank" and statement.startswith("INSERT INTO trailrun"):
            raise RuntimeError("Datenbank weg")

    if fehler == "funktion":
        monkeypatch.setattr(besuch_dienst, "besuch_beginnen", AsyncMock(side_effect=RuntimeError("kaputt")))
    event.listen(engine.sync_engine, "before_cursor_execute", _scheitern)
    wer = _Wer()
    wer.user = leute["person_a"]
    async with _client(db, wer) as client:
        antwort = await client.post(UEBERGABE, json={"course_id": _course_id(kurs_a)})

    assert antwort.status_code == 200
    assert antwort.json()["url"].startswith(HUELLE + "/lernen/uebergabe/")
    assert await _stand(db) == (0, 0)


async def test_uebergabe_ohne_recht_legt_nichts_an(
    db, org, leute, kurs_a, kurs_intern, kurs_b, kurs_gruppe, lernmodus  # noqa: F811
) -> None:
    gruppe, _ = await gruppe_anlegen(db, leute["leiter_a"], org.id, kurs_gruppe.course_uuid, "Montag")
    wer = _Wer()
    wer.user = leute["person_a"]
    async with _client(db, wer) as client:
        for payload in (
            {"course_id": _course_id(kurs_b)},
            {"course_id": _course_id(kurs_intern)},
            {"course_id": _course_id(kurs_a), "gruppe_id": gruppe.id},
        ):
            assert (await client.post(UEBERGABE, json=payload)).status_code == 403, payload
    assert await _stand(db) == (0, 0)


SITZUNG = {"state": "completed", "result": {"session": {"session_id": str(uuid4())}}, "evidence": None}
KEINE_SITZUNG = {"state": "completed", "result": {"session": None}, "evidence": None}


async def _ueben(db, person, pfad: str, kurs_uuid: str):
    async with _practice_client(db, person) as client:
        return await client.post(f"/api/v1/learning/practice/{pfad}", json={"course_id": kurs_uuid})


@pytest.mark.parametrize("pfad", ["sessions", "sessions/resume"])
async def test_ueben_im_browser_beginnt_den_kurs_einmal(
    db, org, leute, kurs_a, monkeypatch, pfad  # noqa: F811
) -> None:
    monkeypatch.setattr(practice, "_call", AsyncMock(return_value=SITZUNG))
    person, kurs_uuid = leute["person_a"], kurs_a.course_uuid
    erwartet = [(person.id, kurs_a.id, org.id)]
    for _ in range(2):
        antwort = await _ueben(db, person, pfad, kurs_uuid)
        assert (antwort.status_code, antwort.json()) == (200, SITZUNG)
    await db.rollback()
    assert await _durchlaeufe(db) == erwartet


async def _frueher_besucht(db, person, kurs) -> dict:
    """A completed run with one step, begun and last changed at BEGINN."""
    await besuch_beginnen(db, person.id, kurs, BEGINN)
    lauf = (await db.execute(select(TrailRun))).scalars().one()
    lauf.status = StatusEnum.STATUS_COMPLETED
    db.add(TrailStep(id=1, complete=True, teacher_verified=False, grade="", data={}, trailrun_id=lauf.id,
                     trail_id=lauf.trail_id, activity_id=1, course_id=kurs.id, org_id=kurs.org_id, user_id=person.id,
                     creation_date="", update_date=""))
    await db.commit()
    return lauf.model_dump()


@pytest.mark.parametrize("weg, zaehlt", [
    ("uebergabe", True), ("sessions", True), ("sessions/resume", True),
    ("ansehen", False), ("kursseite", False),
])
async def test_jedes_ueben_zaehlt_als_zuletzt_genutzt(
    db, leute, kurs_a, lernmodus, monkeypatch, meldungen, weg, zaehlt  # noqa: F811
) -> None:
    """Begin, status and steps stay, and nobody is told."""
    person, kurs_id, kurs_uuid = leute["person_a"], kurs_a.id, kurs_a.course_uuid
    vorher = await _frueher_besucht(db, person, kurs_a)
    los = datetime.now(timezone.utc)

    if weg == "uebergabe":
        wer = _Wer()
        wer.user = person
        async with _client(db, wer) as client:
            assert (await client.post(UEBERGABE, json={"course_id": _course_id(kurs_a)})).status_code == 200
    elif weg == "kursseite":
        await trail_dienst.get_user_trail_with_orgid(_request(), person, kurs_a.org_id, db)
        with pytest.raises(trail_dienst.HTTPException):
            await trail_dienst.add_course_to_trail(_request(), person, kurs_uuid, db)
    else:
        monkeypatch.setattr(practice, "_call", AsyncMock(return_value=KEINE_SITZUNG if weg == "ansehen" else SITZUNG))
        pfad = "sessions/resume" if weg == "ansehen" else weg
        assert (await _ueben(db, person, pfad, kurs_uuid)).status_code == 200

    await db.rollback()
    db.expire_all()
    lauf = (await db.execute(select(TrailRun))).scalars().one().model_dump()
    assert {**lauf, "update_date": None} == {**vorher, "update_date": None}
    assert await _anzahl(db, TrailStep) == 1
    begonnen, zuletzt = (await verlaeufe_von(db, person.id))[kurs_id]
    assert begonnen == BEGINN
    assert (los <= zuletzt <= datetime.now(timezone.utc)) if zaehlt else zuletzt == BEGINN
    for meldung in meldungen:
        meldung.assert_not_awaited()


@pytest.mark.parametrize("weg", ["uebergabe", "sessions", "sessions/resume"])
async def test_wiederholtes_ueben_gelingt_trotz_fehler_im_besuch(
    db, engine, leute, kurs_a, lernmodus, monkeypatch, weg  # noqa: F811
) -> None:
    monkeypatch.setattr(practice, "_call", AsyncMock(return_value=SITZUNG))
    person, kurs_id, kurs_uuid = leute["person_a"], kurs_a.id, kurs_a.course_uuid
    await _frueher_besucht(db, person, kurs_a)
    versuche = []

    def _scheitern(_conn, _cursor, statement, *_rest) -> None:
        if statement.startswith("UPDATE trailrun"):
            versuche.append(statement)
            raise RuntimeError("Datenbank weg")

    event.listen(engine.sync_engine, "before_cursor_execute", _scheitern)
    if weg == "uebergabe":
        wer = _Wer()
        wer.user = person
        async with _client(db, wer) as client:
            assert (await client.post(UEBERGABE, json={"course_id": _course_id(kurs_a)})).status_code == 200
    else:
        antwort = await _ueben(db, person, weg, kurs_uuid)
        assert (antwort.status_code, antwort.json()) == (200, SITZUNG)
    assert len(versuche) == 1
    assert (await verlaeufe_von(db, person.id))[kurs_id] == (BEGINN, BEGINN)


async def test_ansehen_ohne_sitzung_ist_kein_besuch(db, leute, kurs_a, monkeypatch) -> None:  # noqa: F811
    """The learning page asks for a running session of every course it shows, before anybody practises."""
    monkeypatch.setattr(practice, "_call", AsyncMock(return_value=KEINE_SITZUNG))
    assert (await _ueben(db, leute["person_a"], "sessions/resume", kurs_a.course_uuid)).status_code == 200
    assert await _stand(db) == (0, 0)


@pytest.mark.parametrize("pfad", ["sessions", "sessions/resume"])
async def test_ueben_im_browser_gelingt_trotz_fehler_im_besuch(
    db, leute, kurs_a, monkeypatch, pfad  # noqa: F811
) -> None:
    monkeypatch.setattr(practice, "_call", AsyncMock(return_value=SITZUNG))
    kaputt = AsyncMock(side_effect=RuntimeError("kaputt"))
    monkeypatch.setattr(besuch_dienst, "besuch_beginnen", kaputt)
    antwort = await _ueben(db, leute["person_a"], pfad, kurs_a.course_uuid)
    assert (antwort.status_code, antwort.json()) == (200, SITZUNG)
    kaputt.assert_awaited_once()
    assert await _stand(db) == (0, 0)


@pytest.mark.parametrize("pfad", ["sessions", "sessions/resume"])
async def test_ueben_im_browser_ohne_recht_legt_nichts_an(
    db, leute, kurs_intern, monkeypatch, pfad  # noqa: F811
) -> None:
    monkeypatch.setattr(practice, "_call", AsyncMock(return_value=SITZUNG))
    assert (await _ueben(db, leute["person_a"], pfad, kurs_intern.course_uuid)).status_code == 403
    assert await _stand(db) == (0, 0)


async def test_gruppenlink_beginnt_den_kurs(db, org, leute, kurs_gruppe, lernmodus, monkeypatch) -> None:  # noqa: F811
    """With an account, with a new one, and also where no Lern-Hülle is set up."""
    _, token = await gruppe_anlegen(db, leute["leiter_a"], org.id, kurs_gruppe.course_uuid, "Montag")
    wer = _Wer()
    async with _client(db, wer) as client:
        wer.user = leute["person_a"]
        for _ in range(2):
            assert (await client.post(f"/api/v1/learning/einladung/{token}/annehmen")).status_code == 200
        with _ohne_nebenwirkungen():
            konto = await client.post(
                f"/api/v1/learning/einladung/{token}/konto",
                json={"email": "person-h@example.com", "username": "person-h", "password": PASSWORT})
        monkeypatch.delenv("LEARNHOUSE_LEARNING_HUELLE_BASIS")
        wer.user = leute["neu"]
        ohne_huelle = await client.post(f"/api/v1/learning/einladung/{token}/annehmen")

    assert konto.status_code == ohne_huelle.status_code == 200
    assert ohne_huelle.json()["uebergabe_url"] is None
    neu_id = (await db.execute(select(User.id).where(User.username == "person-h"))).scalars().one()
    erwartet = [(i, kurs_gruppe.id, org.id) for i in (leute["person_a"].id, neu_id, leute["neu"].id)]
    await db.rollback()
    assert await _durchlaeufe(db) == erwartet


@pytest.mark.parametrize("huelle", [True, False])
async def test_gruppenlink_zaehlt_nur_mit_uebergabe_als_zuletzt_genutzt(
    db, org, leute, kurs_gruppe, lernmodus, monkeypatch, huelle  # noqa: F811
) -> None:
    """Without a hand-over link the person has joined, but does not practise."""
    person, kurs_id = leute["person_a"], kurs_gruppe.id
    _, token = await gruppe_anlegen(db, leute["leiter_a"], org.id, kurs_gruppe.course_uuid, "Montag")
    await _frueher_besucht(db, person, kurs_gruppe)
    if not huelle:
        monkeypatch.delenv("LEARNHOUSE_LEARNING_HUELLE_BASIS")
    los = datetime.now(timezone.utc)
    wer = _Wer()
    wer.user = person
    async with _client(db, wer) as client:
        antwort = await client.post(f"/api/v1/learning/einladung/{token}/annehmen")

    assert antwort.status_code == 200
    assert (antwort.json()["uebergabe_url"] is not None) is huelle
    db.expire_all()
    begonnen, zuletzt = (await verlaeufe_von(db, person.id))[kurs_id]
    assert begonnen == BEGINN
    assert zuletzt >= los if huelle else zuletzt == BEGINN


async def test_andere_links_und_ein_entwurf_beginnen_nichts(
    db, org, leute, kurs_intern, lernmodus  # noqa: F811
) -> None:
    _, token = await gruppe_anlegen(db, leute["leiter_a"], org.id, kurs_intern.course_uuid, "Montag")
    wer = _Wer()
    async with _client(db, wer) as client:
        wer.user = leute["admin_a"]
        link = await client.post("/api/v1/learning/verwaltung/links", json={"art": "kursleiter", "org_id": org.id})
        wer.user = leute["neu"]
        for t in (token, link.json()["url"].rsplit("/", 1)[1]):
            assert (await client.post(f"/api/v1/learning/einladung/{t}/annehmen")).status_code == 200
    assert await _stand(db) == (0, 0)


async def test_kursseite_beginnt_ohne_vorhandene_spur(db, org, leute, kurs_a, meldungen) -> None:  # noqa: F811
    person = leute["person_a"]
    ergebnis = await trail_dienst.add_course_to_trail(_request(), person, kurs_a.course_uuid, db)

    assert [lauf.course_id for lauf in ergebnis.runs] == [kurs_a.id]
    assert await _durchlaeufe(db) == [(person.id, kurs_a.id, org.id)]
    for meldung in meldungen:  # unlike "Üben", the course page reports as before
        meldung.assert_awaited_once()
    with pytest.raises(trail_dienst.HTTPException) as fehler:
        await trail_dienst.add_course_to_trail(_request(), person, kurs_a.course_uuid, db)
    assert fehler.value.status_code == 400
    for meldung in meldungen:
        meldung.assert_awaited_once()


async def test_ueben_und_kursseite_teilen_den_eintrag(db, leute, kurs_a) -> None:  # noqa: F811
    """The course page shows a course begun with „Üben“ as begun."""
    person = leute["person_a"]
    await besuch_beginnen(db, person.id, kurs_a, BEGINN)
    await db.commit()
    ergebnis = await trail_dienst.get_user_trail_with_orgid(_request(), person, kurs_a.org_id, db)
    assert [lauf.course_id for lauf in ergebnis.runs] == [kurs_a.id]
    assert await _stand(db) == (1, 1)


async def test_spur_gehoert_der_angemeldeten_person(db, org, leute) -> None:  # noqa: F811
    """The body of /trail/start names an account; it must not take another person's only trail."""
    neu = await trail_dienst.create_user_trail(
        _request(), leute["person_a"], TrailCreate(org_id=org.id, user_id=leute["leiter_a"].id), db)
    assert neu.user_id == leute["person_a"].id


# Two runs in one course ------------------------------------------------------


@pytest.fixture
async def zwei_laeufe(db, org, org2, leute, kurs_a) -> tuple[int, int]:  # noqa: F811
    """An older run in the trail at another provider, a newer one where it belongs: their ids."""
    person = leute["person_a"]
    for nr, anbieter in ((71, org2.id), (72, org.id)):
        db.add(Trail(id=nr, user_id=person.id, org_id=anbieter, trail_uuid=f"trail_{nr}",
                     creation_date="", update_date=""))
    await db.commit()
    for nr, spur in ((1, 71), (2, 72)):
        db.add(TrailRun(id=nr, trail_id=spur, course_id=kurs_a.id, org_id=org.id, user_id=person.id,
                        creation_date=str(BEGINN), update_date=str(BEGINN)))
    await db.commit()
    return 1, 2


async def test_es_gilt_der_lauf_beim_anbieter_des_kurses(db, leute, kurs_a, zwei_laeufe) -> None:  # noqa: F811
    person, (fremd, eigen) = leute["person_a"], zwei_laeufe
    assert (await besuch_dienst.durchlauf_von(db, person.id, kurs_a.id)).id == eigen
    assert (await _ensure_trail_run(person.id, kurs_a, db)).id == eigen
    # None there: the oldest.
    (await db.get(Trail, 72)).org_id = None
    await db.commit()
    assert (await besuch_dienst.durchlauf_von(db, person.id, kurs_a.id)).id == fremd
    assert await besuch_dienst.durchlauf_von(db, leute["leiter_a"].id, kurs_a.id) is None


async def test_erledigte_lektion_zaehlt_beim_anbieter_des_kurses(  # noqa: F811
    db, org, leute, kurs_a, zwei_laeufe, meldungen
) -> None:
    db.add(Activity(id=1, name="Lektion", activity_type=ActivityTypeEnum.TYPE_DYNAMIC,
                    activity_sub_type=ActivitySubTypeEnum.SUBTYPE_DYNAMIC_PAGE, content={}, published=True,
                    org_id=org.id, course_id=kurs_a.id, activity_uuid="activity_1", creation_date="", update_date=""))
    await db.commit()
    with patch.object(trail_dienst, "check_course_completion_and_create_certificate", new_callable=AsyncMock):
        await trail_dienst.add_activity_to_trail(_request(), leute["person_a"], "activity_1", db)
    assert (await db.execute(select(TrailStep.trailrun_id, TrailStep.trail_id))).all() == [(zwei_laeufe[1], 72)]


async def test_abschluss_gilt_beim_anbieter_des_kurses(db, leute, kurs_a, zwei_laeufe) -> None:  # noqa: F811
    await sync_trailrun_status(leute["person_a"].id, kurs_a.id, db, is_complete=True)
    staende = dict((await db.execute(select(TrailRun.id, TrailRun.status))).tuples().all())
    assert staende == dict(zip(zwei_laeufe, (StatusEnum.STATUS_IN_PROGRESS, StatusEnum.STATUS_COMPLETED)))


async def test_zuruecksetzen_trifft_den_lauf_beim_anbieter_des_kurses(  # noqa: F811
    db, org, leute, kurs_a, zwei_laeufe
) -> None:
    for nr in zwei_laeufe:
        (await db.get(TrailRun, nr)).status = StatusEnum.STATUS_COMPLETED
    await db.commit()
    schluessel = APITokenUser(org_id=org.id, token_name="t", created_by_user_id=leute["leiter_a"].id)
    await reset_user_progress(schluessel, leute["person_a"].id, kurs_a.course_uuid, db)
    staende = dict((await db.execute(select(TrailRun.id, TrailRun.status))).tuples().all())
    assert staende == dict(zip(zwei_laeufe, (StatusEnum.STATUS_COMPLETED, StatusEnum.STATUS_IN_PROGRESS)))


async def test_abmelden_nimmt_den_lauf_beim_anbieter_des_kurses(  # noqa: F811
    db, org, leute, kurs_a, zwei_laeufe
) -> None:
    schluessel = APITokenUser(org_id=org.id, token_name="t", created_by_user_id=leute["leiter_a"].id)
    await unenroll_user(schluessel, leute["person_a"].id, kurs_a.course_uuid, db)
    assert (await db.execute(select(TrailRun.id))).scalars().all() == [zwei_laeufe[0]]


# The migration ---------------------------------------------------------------


def _ergaenzung():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config(str(runtime_schema.APP_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(runtime_schema.APP_ROOT / "migrations"))
    skripte = ScriptDirectory.from_config(config)
    revision = skripte.get_revision(skripte.get_current_head())  # raises for more than one head
    assert revision.down_revision == "c4a81f0e6b27"
    return revision.module


def _einmalig(conn) -> dict[str, set[tuple[str, ...]]]:
    return {t: {(u["name"], *u["column_names"]) for u in inspect(conn).get_unique_constraints(t)}
            for t in ("trail", "trailrun")}


SPUR = ("uq_trail_user_org", "user_id", "org_id")
DURCHLAUF = ("uq_trailrun_trail_course_user", "trail_id", "course_id", "user_id")


def _alter_stand(conn) -> None:
    """The two tables as an older installation has them: nothing unique, one row each."""
    for befehl in (
        'CREATE TABLE "user" (id INTEGER PRIMARY KEY)',
        "CREATE TABLE trail (id INTEGER PRIMARY KEY, org_id INTEGER, user_id INTEGER, trail_uuid VARCHAR NOT NULL, "
        'FOREIGN KEY (user_id) REFERENCES "user" (id) ON DELETE CASCADE)',
        "CREATE INDEX ix_trail_user_id ON trail (user_id)",
        "CREATE TABLE trailrun (id INTEGER PRIMARY KEY, trail_id INTEGER, course_id INTEGER, user_id INTEGER, "
        "FOREIGN KEY (trail_id) REFERENCES trail (id) ON DELETE CASCADE)",
        'INSERT INTO "user" VALUES (1)',
        "INSERT INTO trail VALUES (1, 1, 1, 'a')",
        "INSERT INTO trailrun VALUES (1, 1, 1, 1)",
    ):
        conn.execute(text(befehl))


@contextmanager
def _alembic(conn):
    from alembic.operations import Operations
    from alembic.runtime.migration import MigrationContext

    with Operations.context(MigrationContext.configure(conn)):
        yield


def _ergaenzung_pruefen(conn) -> None:
    modul = _ergaenzung()
    _alter_stand(conn)
    # Two trails and three runs too many. NULL is never a duplicate for the database.
    conn.execute(text("INSERT INTO trail VALUES (2, 1, 1, 'b'), (3, 1, 1, 'c'), (4, NULL, 1, 'd'), (5, NULL, 1, 'e')"))
    conn.execute(text("INSERT INTO trailrun VALUES (2, 1, 1, 1), (3, 2, 1, 1), (4, 2, 1, 1), (5, 2, 1, 1)"))
    with _alembic(conn), pytest.raises(RuntimeError) as fehler:
        modul.upgrade()
    assert "learning_bestand.py" in str(fehler.value)
    assert "2 Lernspuren" in str(fehler.value) and "3 Durchläufe" in str(fehler.value)
    assert _einmalig(conn) == {"trail": set(), "trailrun": set()}
    assert conn.execute(text("SELECT COUNT(*) FROM trail")).scalar_one() == 5

    # Only runs twice: still nothing changes, not even the table that would be fine.
    conn.execute(text("DELETE FROM trail WHERE id = 3"))
    conn.execute(text("UPDATE trail SET org_id = 2 WHERE id = 2"))
    with _alembic(conn), pytest.raises(RuntimeError):
        modul.upgrade()
    assert _einmalig(conn) == {"trail": set(), "trailrun": set()}

    conn.execute(text("DELETE FROM trailrun WHERE id IN (2, 4, 5)"))
    with _alembic(conn):
        modul.upgrade()
        modul.upgrade()  # idempotent like the other learning migrations
    assert _einmalig(conn) == {"trail": {SPUR}, "trailrun": {DURCHLAUF}}
    assert conn.execute(text("SELECT id, org_id, trail_uuid FROM trail ORDER BY id")).all() == [
        (1, 1, "a"), (2, 2, "b"), (4, None, "d"), (5, None, "e")]
    assert conn.execute(text("SELECT id FROM trailrun ORDER BY id")).scalars().all() == [1, 3]
    assert [f["options"].get("ondelete") for f in inspect(conn).get_foreign_keys("trail")] == ["CASCADE"]
    assert "ix_trail_user_id" in {i["name"] for i in inspect(conn).get_indexes("trail")}

    # The way back leaves the runs unique: older code expects that too, only no migration ever saw to it.
    with _alembic(conn):
        modul.downgrade()
        modul.downgrade()
    assert _einmalig(conn) == {"trail": set(), "trailrun": {DURCHLAUF}}
    with _alembic(conn):
        modul.upgrade()
    assert _einmalig(conn) == {"trail": {SPUR}, "trailrun": {DURCHLAUF}}


def test_ergaenzung_sichert_einmaligkeit_und_loescht_nie() -> None:
    with create_engine("sqlite://").begin() as conn:
        _ergaenzung_pruefen(conn)


def test_ergaenzung_passt_zu_den_modellen() -> None:
    with create_engine("sqlite://").begin() as conn:
        SQLModel.metadata.create_all(conn, tables=[Trail.__table__, TrailRun.__table__])
        assert _einmalig(conn) == {"trail": {SPUR}, "trailrun": {DURCHLAUF}}
        with _alembic(conn):
            _ergaenzung().upgrade()  # a database built from the models needs nothing
        assert _einmalig(conn) == {"trail": {SPUR}, "trailrun": {DURCHLAUF}}


# The list of what is there, and the backfill ---------------------------------

TABELLEN = [m.__table__ for m in (
    Organization, User, UserOrganization, Course, UserGroup, UserGroupResource, ResourceAuthor, LearningPerson,
    Trail, TrailRun, TrailStep, Activity, LearningCourseState,
)]


def _mit_zielen(*tabellen) -> list:
    """These tables and every table their foreign keys lead to; PostgreSQL insists on those."""
    alle = {t.name: t for t in tabellen}
    offen = list(tabellen)
    while offen:
        for schluessel in offen.pop().foreign_keys:
            ziel = schluessel.column.table
            if ziel.name not in alle:
                alle[ziel.name] = ziel
                offen.append(ziel)
    return list(alle.values())


KURSE = {i: f"00000000-0000-4000-8000-{i:012d}" for i in range(1, 5)}


@pytest.fixture
def alt(engine, tmp_path, monkeypatch):  # ``engine`` has already mapped JSONB to JSON
    """A database file as before the rollout: no visibility table, nothing unique."""
    datei = tmp_path / "bestand.sqlite"
    datenbank = create_engine(f"sqlite:///{datei.as_posix()}")
    SQLModel.metadata.create_all(datenbank, tables=TABELLEN)
    now = str(datetime.now())
    zeit = {"creation_date": now, "update_date": now}

    def einfuegen(modell, *zeilen) -> None:
        with datenbank.begin() as conn:
            for zeile in zeilen:
                conn.execute(modell.__table__.insert().values(**zeile))

    einfuegen(Organization, *({"id": i, "name": f"Anbieter {i}", "slug": f"a{i}", "email": "a@example.com",
                               "org_uuid": f"org_{i}", **zeit} for i in (1, 2)))
    einfuegen(User, *({"id": i, "username": f"person-{i}", "first_name": "", "last_name": "", "user_uuid": f"user_{i}",
                       "email": f"p{i}@example.com", "password": "x", **zeit} for i in (1, 2)))
    einfuegen(UserOrganization, {"user_id": 1, "org_id": 1, "role_id": 1, **zeit},
              {"user_id": 2, "org_id": 2, "role_id": 4, **zeit})
    einfuegen(Course, *({"id": i, "name": f"Kurs {i}", "public": i == 4, "published": i != 4, "org_id": 1,
                         "open_to_contributors": False, "course_uuid": f"course_{KURSE[i]}", **zeit} for i in KURSE))
    monkeypatch.setenv("LEARNHOUSE_SQL_CONNECTION_STRING", f"sqlite:///{datei.as_posix()}")
    yield SimpleNamespace(engine=datenbank, datei=datei, einfuegen=einfuegen, zeit=zeit)
    datenbank.dispose()


def _bestand(capsys) -> dict:
    assert learning_bestand.main() == 0
    return json.loads(capsys.readouterr().out)


def test_bestand_ohne_neue_tabelle(alt, capsys) -> None:
    gruppen = ((1, "Montag", ""), (2, "Muster", DESCRIPTION_PREFIX + "Muster"))
    alt.einfuegen(UserGroup, *({"id": i, "name": n, "description": b, "org_id": 1, "usergroup_uuid": f"ug_{i}",
                                **alt.zeit} for i, n, b in gruppen))
    alt.einfuegen(UserGroupResource, *({"usergroup_id": g, "resource_uuid": f"course_{KURSE[k]}", "org_id": 1,
                                        **alt.zeit} for g, k in ((1, 2), (1, 3), (2, 3))))
    alt.einfuegen(ResourceAuthor, *({"resource_uuid": f"course_{KURSE[1]}", "user_id": p, "authorship": "CREATOR",
                                     "authorship_status": "ACTIVE", **alt.zeit} for p in (1, 2)),
                  {"resource_uuid": "podcast_1", "user_id": 2, "authorship": "CREATOR",
                   "authorship_status": "ACTIVE", **alt.zeit})

    liste = _bestand(capsys)

    assert liste["kurse"][0] == {
        "course_uuid": f"course_{KURSE[1]}", "titel": "Kurs 1", "anbieter": "Anbieter 1", "veroeffentlicht": True,
        "oeffentlich": False, "gruppen": [], "kundengruppe": False, "sichtbarkeit": None, "vorschlag": "alle",
        "hat_uebungen": False,
    }
    assert [(k["gruppen"], k["kundengruppe"], k["vorschlag"]) for k in liste["kurse"][1:]] == [
        (["Montag"], False, "bestimmte"), (["Montag", "Muster"], True, "bestimmte"), ([], False, "alle")]
    assert (liste["kurse"][3]["veroeffentlicht"], liste["kurse"][3]["oeffentlich"]) == (False, True)
    assert (liste["doppelte_lernspuren"], liste["doppelte_durchlaeufe"]) == (0, 0)
    assert liste["doppelte_durchlaeufe_nach_zusammenlegen"] == liste["durchlaeufe_in_fremder_spur"] == 0
    assert liste["betroffene_lernspuren"] == liste["betroffene_durchlaeufe"] == []
    assert liste["beteiligte_ohne_mitgliedschaft"] == [{
        "course_uuid": f"course_{KURSE[1]}", "titel": "Kurs 1", "user_id": 2, "benutzername": "person-2",
        "art": "CREATOR", "status": "ACTIVE"}]


def test_bestand_nennt_kurse_mit_uebungen(alt, capsys) -> None:
    """The same answer as the course list gives, so a course about to lose its button shows here."""
    alt.einfuegen(Course, {"id": 9, "name": "Ohne Kennung", "public": False, "published": True, "org_id": 1,
                           "open_to_contributors": False, "course_uuid": "course_alt", **alt.zeit})
    alt.einfuegen(Activity, *(
        {"id": nummer, "name": "Seite", "activity_type": ActivityTypeEnum.TYPE_DYNAMIC,
         "activity_sub_type": ActivitySubTypeEnum.SUBTYPE_DYNAMIC_PAGE, "content": {}, "details": {},
         "published": veroeffentlicht, "org_id": 1, "course_id": kurs, "activity_uuid": f"activity_{nummer}",
         "extra_metadata": {"learning_kind": art}, "current_version": 1, **alt.zeit}
        for nummer, (kurs, art, veroeffentlicht) in enumerate(
            ((1, "task", True), (1, "quiz", True), (2, "lesson", True), (3, "task", False), (4, "task", True),
             (9, "task", True)), 1)))
    alt.einfuegen(LearningCourseState, *(  # course 4 is a copy: an exercise, but nothing of its own
        {"course_id": kurs, "revision": 1, "review_status": "changes_requested", "source_metadata": stand}
        for kurs, stand in ((1, {"factory_draft": {"factory_job_id": "j"}}), (2, {"factory_draft": {}}),
                            (3, {"werkstatt_freigaben": {"f1": {}}}), (4, {}), (9, {"factory_draft": {}}))))
    assert {k["titel"]: k["hat_uebungen"] for k in _bestand(capsys)["kurse"]} == {
        "Kurs 1": True, "Kurs 2": False, "Kurs 3": False, "Kurs 4": False, "Ohne Kennung": False}


def test_bestand_nennt_doppelte_beteiligungen(alt, capsys) -> None:
    """Whatever carries authors, not only courses."""
    kurs = f"course_{KURSE[1]}"
    alt.einfuegen(ResourceAuthor, *(
        {"resource_uuid": uuid, "user_id": person, "authorship": art, "authorship_status": "ACTIVE", **alt.zeit}
        for uuid, person, art in ((kurs, 1, "CREATOR"), (kurs, 2, "CONTRIBUTOR"), (kurs, 1, "CONTRIBUTOR"),
                                  ("podcast_1", 1, "MAINTAINER"), ("podcast_1", 1, "MAINTAINER"))))
    assert _bestand(capsys)["doppelte_beteiligungen"] == [
        {"resource_uuid": kurs, "user_id": 1, "eintraege": [
            {"id": 1, "art": "CREATOR", "status": "ACTIVE"}, {"id": 3, "art": "CONTRIBUTOR", "status": "ACTIVE"}]},
        {"resource_uuid": "podcast_1", "user_id": 1, "eintraege": [
            {"id": 4, "art": "MAINTAINER", "status": "ACTIVE"}, {"id": 5, "art": "MAINTAINER", "status": "ACTIVE"}]},
    ]


def test_bestand_zaehlt_doppelte_und_liest_nur(alt, capsys, monkeypatch) -> None:
    LearningKursSicht.__table__.create(alt.engine)
    alt.einfuegen(LearningKursSicht, {"course_id": 2, "sicht": "alle"})
    with alt.engine.begin() as conn:
        conn.execute(text("DROP TABLE trail"))
        conn.execute(text("DROP TABLE trailrun"))
        conn.execute(text('DROP TABLE "user"'))
        _alter_stand(conn)
        # Person 1 twice at provider 1, and once each at 2 and (without a provider) nowhere.
        conn.execute(text("INSERT INTO trail VALUES (2, 1, 1, 'b'), (3, 2, 1, 'c'), (4, NULL, 1, 'd'), (5, NULL, 1, 'e')"))
        conn.execute(text(
            "INSERT INTO trailrun VALUES (2, 1, 1, 1), (3, 1, 1, 1), (4, 2, 1, 1), "  # course 1: 1, 2, 3 and 4
            "(5, 1, 2, 1), (6, 2, 2, 1), "  # course 2: one in each of the trails to be merged
            "(7, 1, 3, 1), (8, 3, 3, 1), (9, 4, 4, 1), (10, 5, 4, 1)"))  # never the same trail
        conn.execute(text("ALTER TABLE \"user\" ADD COLUMN username VARCHAR"))
        conn.execute(text("ALTER TABLE trailrun ADD COLUMN org_id INTEGER"))
        conn.execute(text("UPDATE trailrun SET org_id = 1"))
    befehle = []
    echt = learning_bestand.create_engine

    def belauscht(*args, **kwargs):
        engine = echt(*args, **kwargs)
        event.listen(engine, "before_cursor_execute", lambda _c, _k, befehl, *_r: befehle.append(befehl))
        return engine

    monkeypatch.setattr(learning_bestand, "create_engine", belauscht)
    liste = _bestand(capsys)

    assert (liste["doppelte_lernspuren"], liste["doppelte_durchlaeufe"]) == (1, 2)
    assert liste["doppelte_durchlaeufe_nach_zusammenlegen"] == 4
    assert liste["durchlaeufe_in_fremder_spur"] == 3  # 8 at provider 2, 9 and 10 at none
    assert liste["betroffene_lernspuren"] == [{"user_id": 1, "org_id": 1, "lernspuren": [1, 2]}]
    assert liste["betroffene_durchlaeufe"] == [
        {"user_id": 1, "org_id": 1, "course_id": 1, "erst_nach_zusammenlegen": False, "durchlaeufe": [
            {"id": 1, "lernspur": 1}, {"id": 2, "lernspur": 1}, {"id": 3, "lernspur": 1}, {"id": 4, "lernspur": 2}]},
        {"user_id": 1, "org_id": 1, "course_id": 2, "erst_nach_zusammenlegen": True, "durchlaeufe": [
            {"id": 5, "lernspur": 1}, {"id": 6, "lernspur": 2}]},
    ]
    assert [k["sichtbarkeit"] for k in liste["kurse"]] == [None, "alle", None, None]
    assert befehle and all(b.lstrip().startswith(("SELECT", "PRAGMA")) for b in befehle)


def _datei(tmp_path, *zeilen: tuple[str, str, str]) -> str:
    datei = tmp_path / "besuche.jsonl"
    datei.write_text("".join(json.dumps({"actor_id": a, "course_id": k, "begonnen_am": b}) + "\n"
                             for a, k, b in zeilen), encoding="utf-8")
    return str(datei)


@pytest.fixture
def nachtrag(alt, tmp_path, monkeypatch) -> SimpleNamespace:
    monkeypatch.setenv("LEARNHOUSE_SQL_CONNECTION_STRING", f"sqlite+aiosqlite:///{alt.datei.as_posix()}")
    SQLModel.metadata.create_all(alt.engine)
    with alt.engine.begin() as conn:
        conn.execute(text("UPDATE course SET public = 1 WHERE id = 1"))  # both may open it without any role
    alt.einfuegen(UserOrganization, {"user_id": 2, "org_id": 1, "role_id": 4, **alt.zeit})
    alt.einfuegen(LearningPerson, {"user_id": 1, "actor_id": "lh-1-a"}, {"user_id": 2, "actor_id": "lh-2-b"})
    datei = _datei(
        tmp_path,
        ("lh-1-a", KURSE[1], "2026-12-01T10:00:00+00:00"),
        ("lh-1-a", KURSE[1], BEGINN.isoformat()),  # the earlier of two counts, the other is there by then
        ("lh-2-b", KURSE[1], "2026-12-02T11:00:00+01:00"),
        ("agent", KURSE[1], BEGINN.isoformat()),
        ("agent", KURSE[2], BEGINN.isoformat()),
        ("lh-1-a", str(uuid4()), BEGINN.isoformat()),
    )

    def zeilen() -> list[tuple]:
        with alt.engine.connect() as conn:
            return [tuple(z) for z in conn.execute(select(
                TrailRun.__table__.c["user_id", "course_id", "org_id", "status", "creation_date", "update_date"]
            ).order_by(TrailRun.__table__.c.id)).all()]

    return SimpleNamespace(datei=datei, zeilen=zeilen, engine=alt.engine)


def test_nachtrag_zeigt_nur_an(nachtrag, capsys) -> None:
    assert learning_besuch_nachtrag.main([nachtrag.datei]) == 0
    ausgabe = capsys.readouterr().out

    assert nachtrag.zeilen() == []
    with nachtrag.engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(Trail.__table__)).scalar_one() == 0
    assert "neu: 2, schon da: 1, ohne Konto: 1 (2 Zeilen), ohne Kurs: 1 (1 Zeilen)" in ausgabe
    assert "agent" in ausgabe and "Nichts geschrieben" in ausgabe


def test_nachtrag_ist_wiederholbar(nachtrag, capsys) -> None:
    ziele = ("src.services.analytics.analytics.track", "src.services.audit.audit.record_audit_event",
             "src.services.webhooks.dispatch.dispatch_webhooks", "src.services.trail.trail.track",
             "src.services.trail.trail.record_audit_event", "src.services.trail.trail.dispatch_webhooks",
             "src.services.courses.certifications.check_course_completion_and_create_certificate")
    patches = [patch(ziel, new_callable=AsyncMock) for ziel in ziele]
    stumm = [p.start() for p in patches]
    try:
        assert learning_besuch_nachtrag.main([nachtrag.datei, "--schreiben"]) == 0
        erste = nachtrag.zeilen()
        assert "neu: 2, schon da: 1" in capsys.readouterr().out
        assert learning_besuch_nachtrag.main([nachtrag.datei, "--schreiben"]) == 0
        assert "neu: 0, schon da: 3" in capsys.readouterr().out
    finally:
        for p in patches:
            p.stop()

    assert nachtrag.zeilen() == erste
    # Last used as long ago as begun: the backfill is no practice of today.
    assert [(z[:4], z[4] == z[5]) for z in erste] == [
        ((1, 1, 1, StatusEnum.STATUS_IN_PROGRESS), True), ((2, 1, 1, StatusEnum.STATUS_IN_PROGRESS), True)]
    assert datetime.fromisoformat(erste[0][4]).astimezone(timezone.utc) == BEGINN
    with nachtrag.engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(TrailStep.__table__)).scalar_one() == 0
        assert conn.execute(select(func.count()).select_from(LearningPerson.__table__)).scalar_one() == 2
    for aufruf in stumm:
        aufruf.assert_not_called()


@pytest.mark.parametrize("zeile", [
    "kein json", "[]", '{"actor_id": "lh-1-a"}',
    '{"actor_id": "lh-1-a", "course_id": "x", "begonnen_am": "gestern"}',
    '{"actor_id": 1, "course_id": "x", "begonnen_am": "2026-12-01T10:00:00+00:00"}',
])
def test_nachtrag_lehnt_kaputte_datei_ganz_ab(nachtrag, zeile) -> None:
    with open(nachtrag.datei, "a", encoding="utf-8") as datei:
        datei.write(zeile + "\n")
    with pytest.raises(SystemExit, match="Zeile 7"):
        learning_besuch_nachtrag.main([nachtrag.datei, "--schreiben"])
    assert nachtrag.zeilen() == []


async def test_nachtrag_nimmt_die_gespeicherte_kennung(db, leute, kurs_a) -> None:  # noqa: F811
    kennung = await actor_von(db, leute["person_a"])
    zeile = learning_besuch_nachtrag.Zeile(kennung, _course_id(kurs_a), BEGINN)
    ergebnis = await learning_besuch_nachtrag.nachtragen(db, [zeile], schreiben=True)
    assert len(ergebnis.neu) == 1
    assert await besuche_von(db, leute["person_a"].id) == {kurs_a.id: BEGINN}


async def test_nachtrag_erkennt_alte_kennungen(db, leute, kurs_a, kurs_gruppe) -> None:  # noqa: F811
    """Who practised before the ids were stored has no row; the old id names the account itself."""
    person, doppelt, andere = leute["person_a"], leute["neu"], leute["neu2"]
    fremd = f"lh-1-{andere.user_uuid}"
    db.add(LearningPerson(user_id=leute["leiter_a"].id, actor_id=fremd))  # a stored id counts first
    db.add(User(id=40, username="zwilling", first_name="", last_name="", email="z@example.com", password="x",
                user_uuid=doppelt.user_uuid))
    await db.commit()
    ohne_konto = [
        "agent", person.user_uuid, f"lh-1-{doppelt.user_uuid}", "lh-1-user_unbekannt", "lh-1-", "lh-x-user_person-a",
        f"lh-1-{person.user_uuid}:g5",
    ]
    zeilen = [learning_besuch_nachtrag.Zeile(k, _course_id(kurs_a), BEGINN) for k in (
        learner_id(person, 1), learner_id(person, None), fremd, *ohne_konto)]

    ergebnis = await learning_besuch_nachtrag.nachtragen(db, zeilen, schreiben=True)

    assert sorted(user_id for user_id, *_ in ergebnis.neu) == [leute["leiter_a"].id, person.id]
    assert ergebnis.schon_da == 1  # both old ids are the same person
    assert set(ergebnis.ohne_konto) == set(ohne_konto)
    assert await besuche_von(db, person.id) == {kurs_a.id: BEGINN}


@pytest.mark.parametrize("schreiben", [False, True])
async def test_nachtrag_nur_wo_die_person_heute_hineinkommt(
    db, org, leute, kurs_a, kurs_intern, schreiben  # noqa: F811
) -> None:
    """Who was removed from the provider must not turn up there again; a draft is closed to her, too."""
    drin, entfernt = leute["person_a"], leute["leiter_b"]
    # The provider's sign-in rule is about a session. There is none here, and it shuts nobody out.
    db.add(OrganizationConfig(org_id=org.id, config={
        "admin_toggles": {"security": {"allow_central_session_sharing": False}}}))
    await db.commit()
    zeilen = [learning_besuch_nachtrag.Zeile(await actor_von(db, p), _course_id(k), BEGINN) for p, k in (
        (drin, kurs_a), (drin, kurs_intern), (entfernt, kurs_a), (entfernt, kurs_a))]

    ergebnis = await learning_besuch_nachtrag.nachtragen(db, zeilen, schreiben)

    assert [(user_id, kurs.id) for user_id, kurs, _ in ergebnis.neu] == [(drin.id, kurs_a.id)]
    assert sorted(ergebnis.ohne_zugang.values()) == [1, 2]
    assert ergebnis.schon_da == 0
    assert await _durchlaeufe(db) == ([(drin.id, kurs_a.id, org.id)] if schreiben else [])


def test_nachtrag_nennt_personen_ohne_zugang(nachtrag, capsys) -> None:
    with nachtrag.engine.begin() as conn:
        conn.execute(text("DELETE FROM userorganization WHERE user_id = 2 AND org_id = 1"))
    assert learning_besuch_nachtrag.main([nachtrag.datei, "--schreiben"]) == 0
    ausgabe = capsys.readouterr().out
    assert "neu: 1, schon da: 1, ohne Konto: 1 (2 Zeilen), ohne Kurs: 1 (1 Zeilen), ohne Zugang: 1 (1 Zeilen)" in ausgabe
    assert f"ohne Zugang: Konto 2, Kurs „Kurs 1“ (course_{KURSE[1]}) (1 Zeilen)" in ausgabe
    assert [z[0] for z in nachtrag.zeilen()] == [1]


@pytest.mark.parametrize("anfang", ["postgres", "postgresql", "postgresql+psycopg2", "postgresql+asyncpg"])
def test_skripte_nehmen_jede_schreibweise_der_adresse(anfang) -> None:
    rest = "://learning:geheim@postgres:5432/learning"
    assert async_sql_url(anfang + rest) == "postgresql+asyncpg" + rest
    assert create_engine(runtime_schema._sync_url(anfang + rest)).dialect.driver == "psycopg2"
    assert async_sql_url("sqlite+aiosqlite:///x") == "sqlite+aiosqlite:///x"


# PostgreSQL ------------------------------------------------------------------


async def _pg_kurs(pg) -> tuple[async_sessionmaker, Course]:
    """Person 7 and course 1 in the empty schema."""
    sitzung = async_sessionmaker(pg, class_=AsyncSession, expire_on_commit=False)
    async with pg.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all, tables=_mit_zielen(*TABELLEN), checkfirst=False)
    async with sitzung() as db:
        db.add(Organization(id=1, name="A", slug="a", email="a@example.com", org_uuid="org_a"))
        db.add(User(id=7, username="p", first_name="", last_name="", email="p@example.com", password="x",
                    user_uuid="user_p"))
        await db.flush()
        kurs = Course(id=1, name="Kurs", public=False, open_to_contributors=False, org_id=1, course_uuid=KURS)
        db.add(kurs)
        await db.commit()
    return sitzung, kurs


async def test_zwei_gleichzeitige_erste_klicks_postgres(pg_leer) -> None:
    """The second click waits for the first one's commit and then finds its run."""
    sitzung, kurs = await _pg_kurs(pg_leer)
    async with sitzung() as erste, sitzung() as zweite:
        assert await besuch_beginnen(erste, 7, kurs) is True
        wartet = asyncio.create_task(besuch_beginnen(zweite, 7, kurs))
        await asyncio.sleep(0.5)
        assert not wartet.done()
        await erste.commit()
        assert await wartet is False
        await zweite.commit()

    async with sitzung() as db:
        assert await _stand(db) == (1, 1)


async def test_abgebrochene_transaktion_postgres(pg_leer, caplog) -> None:
    """After a failed statement PostgreSQL refuses every other one until the rollback."""
    sitzung, kurs = await _pg_kurs(pg_leer)
    async with sitzung() as db:
        await besuch_beginnen(db, 7, kurs, BEGINN)
        await db.commit()
        await db.execute(text("ALTER TABLE trailrun ADD CONSTRAINT fest CHECK (update_date = creation_date)"))
        await db.commit()

        await besuch_merken(db, 7, KURS)
        assert "learning visit not recorded: IntegrityError" in caplog.text
        assert (await verlaeufe_von(db, 7))[1] == (BEGINN, BEGINN)

        await db.execute(text("ALTER TABLE trailrun DROP CONSTRAINT fest"))
        await db.commit()
        await besuch_merken(db, 7, KURS)
        begonnen, zuletzt = (await verlaeufe_von(db, 7))[1]
        assert begonnen == BEGINN < zuletzt


async def test_ergaenzung_postgres(pg_leer) -> None:
    async with pg_leer.begin() as conn:
        await conn.run_sync(_ergaenzung_pruefen)


async def test_bestand_postgres_nur_lesend(pg_leer) -> None:
    async with pg_leer.begin() as conn:  # without learning_kurs_sicht
        await conn.run_sync(SQLModel.metadata.create_all, tables=_mit_zielen(*TABELLEN), checkfirst=False)
    async with pg_leer.connect() as conn:
        assert (await conn.run_sync(learning_bestand.bestand_lesen))["kurse"] == []
        with pytest.raises(Exception, match="read-only"):
            await conn.execute(text("DELETE FROM trail"))
