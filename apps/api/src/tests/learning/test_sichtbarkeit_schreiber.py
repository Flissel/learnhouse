"""Who writes a course's visibility: creating, copying, linking groups, customers.

The entry must be there in the very commit that makes the course or its group link visible."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from datetime import datetime
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, event, select, update
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlmodel import SQLModel
from sqlmodel.ext.asyncio.session import AsyncSession

import src.services.learning.kunden as kunden
from src.core.events.database import get_db_session
from src.db.courses.chapters import Chapter
from src.db.courses.courses import Course
from src.db.learning.kurse import LearningKursProtokoll, LearningKursSicht
from src.db.organizations import Organization
from src.db.podcasts.podcasts import Podcast
from src.db.roles import Role, RoleTypeEnum
from src.db.user_organizations import UserOrganization
from src.db.usergroup_resources import UserGroupResource
from src.db.usergroups import UserGroup
from src.db.users import APITokenUser
from src.routers.ai import courseplanning
from src.routers.courses.courses import router as kurs_router
from src.security.auth import get_current_user
from src.security.features_utils.dependencies import require_courses_feature
from src.services.admin.admin import add_course_to_usergroup
from src.services.ai.schemas.courseplanning import CoursePlan, CoursePlanningSessionData, FinalizeCoursePlanRequest
from src.services.courses.courses import clone_course
from src.services.courses.lock_usergroups import add_usergroup_to_chapter
from src.services.courses.transfer.import_service import _import_single_course
from src.services.courses.transfer.models import ImportOptions
from src.services.learning.kursverwaltung import Konflikt, sichtbarkeit_aendern
from src.services.learning.sichtbarkeit import SICHT_ALLE, SICHT_BESTIMMTE, sicht_setzen, sicht_von
from src.services.learning.verwaltung import gruppe_anlegen
from src.services.setup.setup import install_default_elements
from src.services.users.usergroups import add_resources_to_usergroup
from src.tests.learning.test_alle_nur_lesen import _status
from src.tests.learning.test_anbieter_sperre import _an_der_sperre, _ersetzen
from src.tests.learning.test_bootstrap import (
    SERVICE_HEADER,
    SERVICE_KEY,
    _enable_local_mode,
    _mounted_learning_client,
)
from src.tests.learning.test_kursleitung import _konto
from src.tests.learning.test_sichtbarkeit import KURS, _pruefen, _request, kurs, leute  # noqa: F401  (fixtures)

KURSE = "/api/v1/learning/courses"
KOPF = {SERVICE_HEADER: SERVICE_KEY}


@pytest.fixture(autouse=True)
def _ohne_nebenwirkungen():
    """Usage counting and webhooks need Redis; both run after the writes tested here."""
    ziele = [f"src.services.{modul}.{name}"
             for modul in ("courses.courses", "users.usergroups", "admin.admin")
             for name in ("dispatch_webhooks", "check_limits_with_usage", "increase_feature_usage")]
    patches = [patch(ziel, new_callable=AsyncMock) for ziel in ziele]
    for p in patches:
        p.start()
    yield
    for p in patches:
        p.stop()


@pytest.fixture
def commits(db, monkeypatch) -> list[tuple[dict[str, str | None], set[str]]]:
    """What each commit makes visible: the entry per course, and the uuids linked to a group."""
    gesehen = []
    echt = db.commit

    async def commit() -> None:
        kurse = await db.execute(
            select(Course.course_uuid, LearningKursSicht.sicht)
            .outerjoin(LearningKursSicht, LearningKursSicht.course_id == Course.id)
        )
        verknuepft = await db.execute(select(UserGroupResource.resource_uuid))
        gesehen.append((dict(kurse.tuples().all()), set(verknuepft.scalars().all())))
        await echt()

    monkeypatch.setattr(db, "commit", commit)
    return gesehen


async def _protokoll(db, course_id: int) -> list[tuple]:
    zeilen = await db.execute(
        select(LearningKursProtokoll).where(LearningKursProtokoll.course_id == course_id)
        .order_by(LearningKursProtokoll.id)
    )
    return [(z.art, z.alt, z.neu, z.akteur_id) for z in zeilen.scalars().all()]


async def _gruppe(db, org_id: int, gruppe_id: int = 1) -> UserGroup:
    now = str(datetime.now())
    gruppe = UserGroup(id=gruppe_id, name=f"Gruppe {gruppe_id}", description="", org_id=org_id,
                       usergroup_uuid=f"usergroup_{gruppe_id}", creation_date=now, update_date=now)
    db.add(gruppe)
    await db.commit()
    return gruppe


async def _verknuepfen(db, gruppe: UserGroup, uuid: str) -> None:
    now = str(datetime.now())
    db.add(UserGroupResource(usergroup_id=gruppe.id, resource_uuid=uuid, org_id=gruppe.org_id,
                             creation_date=now, update_date=now))
    await db.commit()


async def _gruppen_von(db, uuid: str) -> set[int]:
    zeilen = await db.execute(select(UserGroupResource.usergroup_id).where(UserGroupResource.resource_uuid == uuid))
    return set(zeilen.scalars().all())


# New courses ----------------------------------------------------------------


async def _ueber_formular(db, user, org_id: int, **felder):
    app = FastAPI()
    app.include_router(kurs_router, prefix="/courses")
    app.dependency_overrides = {
        get_db_session: lambda: db, get_current_user: lambda: user, require_courses_feature: lambda: True,
    }
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.post(f"/courses/?org_id={org_id}", data={
            "name": "Neu", "description": "x", "public": "false", "about": "x", **felder,
        })


async def _ueber_planung(db, user, org_id: int) -> str:
    sitzung = CoursePlanningSessionData(session_uuid=f"cp_{uuid4()}", org_id=org_id)
    with patch.object(courseplanning, "get_course_planning_session", return_value=sitzung), \
         patch.object(courseplanning, "save_course_planning_session"):
        ergebnis = await courseplanning.finalize_course_plan(
            _request(),
            FinalizeCoursePlanRequest(
                session_uuid=sitzung.session_uuid,
                plan=CoursePlan(name="Neu", description="", learnings="", tags=[], chapters=[]),
            ),
            user, db,
        )
    return ergebnis.course_uuid


async def _pruefe_neuen_kurs(db, commits, uuid: str, sicht: str, akteur_id: int) -> None:
    erster = next(sichten for sichten, _ in commits if uuid in sichten)
    assert erster[uuid] == sicht  # never visible without its entry
    kurs = (await db.execute(select(Course).where(Course.course_uuid == uuid))).scalars().one()  # noqa: F811
    assert await _protokoll(db, kurs.id) == [("sicht", None, sicht, akteur_id)]
    assert kurs.public is False


@pytest.mark.parametrize("weg", ["formular", "planung"])
async def test_neuer_kurs_ist_alle(db, org, admin_user, commits, weg) -> None:
    if weg == "planung":
        uuid = await _ueber_planung(db, admin_user, org.id)
    else:
        antwort = await _ueber_formular(db, admin_user, org.id)
        assert antwort.status_code == 200, antwort.text
        uuid = antwort.json()["course_uuid"]
    await _pruefe_neuen_kurs(db, commits, uuid, SICHT_ALLE, admin_user.id)


async def test_neuer_kurs_bestimmte_auf_wunsch(db, org, admin_user, commits) -> None:
    antwort = await _ueber_formular(db, admin_user, org.id, sichtbarkeit="bestimmte")
    assert antwort.status_code == 200, antwort.text
    await _pruefe_neuen_kurs(db, commits, antwort.json()["course_uuid"], SICHT_BESTIMMTE, admin_user.id)

    falsch = await _ueber_formular(db, admin_user, org.id, sichtbarkeit="public")
    assert falsch.status_code == 422
    assert len((await db.execute(select(Course))).scalars().all()) == 1


@pytest.mark.parametrize("wunsch, sicht", [({}, "alle"), ({"sichtbarkeit": "alle"}, "alle"),
                                           ({"sichtbarkeit": "bestimmte"}, "bestimmte")])
async def test_neuer_kurs_ueber_die_learning_route(db, monkeypatch, commits, wunsch, sicht) -> None:
    _enable_local_mode(monkeypatch)
    async with _mounted_learning_client(db) as dienst:
        angelegt = await dienst.post(KURSE, headers=KOPF, json={"title": "Neu", **wunsch})
        assert angelegt.status_code == 200, angelegt.text
        course_id = angelegt.json()["course"]["course_id"]
        assert angelegt.json()["course"]["sichtbarkeit"] == sicht
        kurs = (await db.execute(select(Course))).scalars().one()  # noqa: F811
        [(_, _, _, akteur_id)] = await _protokoll(db, kurs.id)
        await _pruefe_neuen_kurs(db, commits, kurs.course_uuid, sicht, akteur_id)

        async def gelesen() -> list:
            offen = await dienst.get(f"{KURSE}/{course_id}", headers=KOPF)
            liste = await dienst.get(KURSE, headers=KOPF)
            return [offen.json()["course"]["sichtbarkeit"], *(k["sichtbarkeit"] for k in liste.json()["courses"])]

        assert await gelesen() == [sicht, sicht]
        await db.execute(delete(LearningKursSicht))
        await db.commit()
        assert await gelesen() == [None, None]


@pytest.mark.parametrize("wert", ["public", "", None])
async def test_learning_route_lehnt_andere_werte_ab(db, monkeypatch, wert) -> None:
    _enable_local_mode(monkeypatch)
    async with _mounted_learning_client(db) as dienst:
        antwort = await dienst.post(KURSE, headers=KOPF, json={"title": "Neu", "sichtbarkeit": wert})
    assert antwort.status_code == 422
    assert (await db.execute(select(Course))).scalars().all() == []


@pytest.mark.parametrize("weg", ["formular", "planung", "kopie"])
async def test_neuer_kurs_der_demo_ist_bestimmte(db, org, admin_user, kurs, commits, weg) -> None:  # noqa: F811
    """Visitors go on creating courses there; none of them reaches the real providers."""
    if weg == "kopie":
        await sicht_setzen(db, kurs.id, SICHT_ALLE, None)
    org.is_demo = True
    db.add(org)
    await db.commit()
    if weg == "planung":
        uuid = await _ueber_planung(db, admin_user, org.id)
    elif weg == "formular":
        antwort = await _ueber_formular(db, admin_user, org.id)
        assert antwort.status_code == 200, antwort.text
        uuid = antwort.json()["course_uuid"]
    else:
        with patch("os.makedirs"):
            uuid = (await clone_course(_request(), KURS, admin_user, db)).course_uuid
    await _pruefe_neuen_kurs(db, commits, uuid, SICHT_BESTIMMTE, admin_user.id)


# Copies and imports ---------------------------------------------------------


@pytest.mark.parametrize("sicht", [SICHT_ALLE, SICHT_BESTIMMTE, None])
async def test_kopie_erbt(db, org, admin_user, kurs, commits, sicht) -> None:  # noqa: F811
    for nummer in (1, 2):
        await _verknuepfen(db, await _gruppe(db, org.id, nummer), KURS)
    if sicht is not None:
        await sicht_setzen(db, kurs.id, sicht, None)
        await db.commit()

    with patch("os.makedirs"):
        kopie = await clone_course(_request(), KURS, admin_user, db)

    sichten, verknuepft = next(c for c in commits if kopie.course_uuid in c[0])
    assert sichten[kopie.course_uuid] == sicht
    assert kopie.course_uuid in verknuepft
    assert await _gruppen_von(db, kopie.course_uuid) == await _gruppen_von(db, KURS) == {1, 2}
    erwartet = [] if sicht is None else [("sicht", None, sicht, admin_user.id)]
    assert await _protokoll(db, kopie.id) == erwartet


@pytest.mark.parametrize("sicht, bezahlt, wodurch_a, wodurch_b", [
    (None, False, None, None),
    (SICHT_ALLE, True, None, None),
    (SICHT_ALLE, False, "via_open_to_all", "via_open_to_all"),  # a study group does not restrict the course
])
async def test_veroeffentlichte_kopie_steht_nicht_weiter_offen(
    db, org, admin_user, leute, kurs, sicht, bezahlt, wodurch_a, wodurch_b  # noqa: F811
) -> None:
    """For people outside the original's group: a member of its provider (a) and of another one (b)."""
    await _verknuepfen(db, await _gruppe(db, org.id), KURS)
    if sicht is not None:
        await sicht_setzen(db, kurs.id, sicht, None)
        await db.commit()
    with patch("os.makedirs"):
        kopie = await clone_course(_request(), KURS, admin_user, db)
    (await db.get(Course, kopie.id)).published = True
    await db.commit()

    angebot = {"offer_id": 7, "offer_name": "Paket", "amount": 19.0, "currency": "EUR"} if bezahlt else None
    with patch("src.security.rbac.rbac._get_offer_for_usergroup", new=AsyncMock(return_value=angebot)):
        for wer, wodurch in (("teilnehmend_a", wodurch_a), ("teilnehmend_b", wodurch_b)):
            for uuid in (KURS, kopie.course_uuid):
                entscheidung = await _pruefen(db, leute[wer], uuid)
                gesetzt = [n for n, w in entscheidung.model_dump().items() if n.startswith("via_") and w]
                assert gesetzt == ([wodurch] if wodurch else []), (wer, uuid)
                assert entscheidung.allowed is bool(wodurch), (wer, uuid)


async def test_kopie_liest_sicht_und_gruppen_unter_der_sperre(
    db, engine, org, admin_user, kurs, monkeypatch  # noqa: F811
) -> None:
    """A customer gets the original while it is copied: the copy has both the group and the restriction."""
    await sicht_setzen(db, kurs.id, SICHT_ALLE, None)
    await db.commit()
    gruppe = await _gruppe(db, org.id)

    async def kunde(andere) -> None:
        await sicht_setzen(andere, kurs.id, SICHT_BESTIMMTE, None)
        await _verknuepfen(andere, gruppe, KURS)

    _an_der_sperre(monkeypatch, engine, kunde)
    schritte, echt = [], db.execute

    async def execute(anweisung, *args, **kwargs):
        if not anweisung.is_select:
            return await echt(anweisung, *args, **kwargs)
        # As PostgreSQL gets it: SQLite has no row locks.
        fertig = anweisung.compile(dialect=postgresql.dialect())
        sql = str(fertig)
        if sql.endswith("FOR NO KEY UPDATE") and "FROM organization" in sql:
            schritte.append("anbieter")
        elif "FROM learning_kurs_sicht" in sql and kurs.id in fertig.params.values():
            schritte.append("eintrag" if sql.endswith("FOR UPDATE") else "eintrag ungesperrt")
        elif sql.startswith("SELECT usergroupresource.usergroup_id") and KURS in fertig.params.values():
            schritte.append("gruppen")
        return await echt(anweisung, *args, **kwargs)

    monkeypatch.setattr(db, "execute", execute)
    with patch("os.makedirs"):
        kopie = await clone_course(_request(), KURS, admin_user, db)
    monkeypatch.undo()

    assert schritte == ["anbieter", "eintrag", "gruppen"]
    assert await sicht_von(db, kopie.id) == SICHT_BESTIMMTE
    assert await _gruppen_von(db, kopie.course_uuid) == {gruppe.id}


async def test_import_bleibt_ohne_eintrag(db, org, admin_user, tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "paket").mkdir()
    (tmp_path / "paket" / "course.json").write_text(json.dumps({"name": "Importiert"}))

    importiert = await _import_single_course(
        course_path=str(tmp_path / "paket"), organization=org, current_user=admin_user,
        options=ImportOptions(course_uuids=["x"]), db_session=db, new_course_uuid="course_importiert",
    )
    await db.commit()

    assert await sicht_von(db, importiert.id) is None
    assert await _protokoll(db, importiert.id) == []


# Groups ---------------------------------------------------------------------


async def _ueber_gruppe(db, user, gruppe: UserGroup, uuid: str) -> None:
    await add_resources_to_usergroup(_request(), db, user, gruppe.id, uuid)


async def _ueber_schnittstelle(db, user, gruppe: UserGroup, uuid: str) -> None:
    schluessel = APITokenUser(org_id=gruppe.org_id, token_name="t", created_by_user_id=user.id)
    await add_course_to_usergroup(schluessel, gruppe.usergroup_uuid, uuid, db)


@pytest.mark.parametrize("vorher", [SICHT_ALLE, None])
@pytest.mark.parametrize("weg", [_ueber_gruppe, _ueber_schnittstelle])
async def test_gruppe_ueber_learnhouse_beschraenkt(db, org, admin_user, kurs, commits, weg, vorher) -> None:  # noqa: F811
    gruppe = await _gruppe(db, org.id)
    if vorher is not None:
        await sicht_setzen(db, kurs.id, vorher, None)
        await db.commit()

    await weg(db, admin_user, gruppe, KURS)

    erster = next(sichten for sichten, verknuepft in commits if KURS in verknuepft)
    assert erster[KURS] == SICHT_BESTIMMTE
    assert (await _protokoll(db, kurs.id))[-1] == ("sicht", vorher, SICHT_BESTIMMTE, admin_user.id)


async def test_lerngruppe_ausdruecklich_zugeordnet_beschraenkt(db, org, admin_user, kurs, commits) -> None:  # noqa: F811
    """It is linked already; choosing it in LearnHouse's access settings still restricts the course."""
    lerngruppe, _ = await gruppe_anlegen(db, admin_user, org.id, KURS, "Montag")
    await sicht_setzen(db, kurs.id, SICHT_ALLE, None)
    await db.commit()
    commits.clear()

    await _ueber_gruppe(db, admin_user, await db.get(UserGroup, lerngruppe.usergroup_id), KURS)

    assert commits[0][0][KURS] == SICHT_BESTIMMTE
    assert (await _protokoll(db, kurs.id))[-1] == ("sicht", SICHT_ALLE, SICHT_BESTIMMTE, admin_user.id)
    verknuepft = await db.execute(select(UserGroupResource.id).where(UserGroupResource.resource_uuid == KURS))
    assert len(verknuepft.all()) == 1


@pytest.mark.parametrize("sicht", [SICHT_ALLE, SICHT_BESTIMMTE, None])
async def test_lerngruppe_laesst_alle_bestehen(db, org, admin_user, kurs, sicht) -> None:  # noqa: F811
    if sicht is not None:
        await sicht_setzen(db, kurs.id, sicht, None)
        await db.commit()
    vorher = await _protokoll(db, kurs.id)

    await gruppe_anlegen(db, admin_user, org.id, KURS, "Montag")

    assert len(await _gruppen_von(db, KURS)) == 1
    assert await sicht_von(db, kurs.id) == sicht
    assert await _protokoll(db, kurs.id) == vorher


async def test_kapitelsperre_laesst_alle_bestehen(db, org, admin_user, kurs) -> None:  # noqa: F811
    """A group on a chapter locks that chapter; the course stays open."""
    gruppe = await _gruppe(db, org.id)
    now = str(datetime.now())
    db.add(Chapter(id=1, name="Kapitel", description="", org_id=org.id, course_id=kurs.id,
                   chapter_uuid="chapter_a", creation_date=now, update_date=now))
    await sicht_setzen(db, kurs.id, SICHT_ALLE, None)
    await db.commit()

    await add_usergroup_to_chapter(_request(), "chapter_a", gruppe.usergroup_uuid, admin_user, db)

    assert await _gruppen_von(db, "chapter_a") == {1}
    assert await sicht_von(db, kurs.id) == SICHT_ALLE


async def test_andere_ressourcen_unberuehrt(db, org, admin_user, kurs) -> None:  # noqa: F811
    gruppe = await _gruppe(db, org.id)
    db.add(Podcast(id=kurs.id, name="Podcast", public=False, org_id=org.id, podcast_uuid="podcast_a"))
    await db.commit()

    await _ueber_gruppe(db, admin_user, gruppe, "podcast_a")

    assert await _gruppen_von(db, "podcast_a") == {1}
    assert (await db.execute(select(LearningKursSicht))).scalars().all() == []
    assert (await db.execute(select(LearningKursProtokoll))).scalars().all() == []


async def test_kundenkurs_ist_im_ersten_commit_ganz_beschraenkt(
    db, org, admin_user, kurs, commits, monkeypatch  # noqa: F811
) -> None:
    """Group, link, entry and ``public`` together: never restricted without the group that restricts it."""
    monkeypatch.setattr(kunden, "create_invite_code", AsyncMock(return_value={"invite_code": "Ab12Cd34"}))
    await sicht_setzen(db, kurs.id, SICHT_ALLE, None)
    kurs.public = True
    await db.commit()
    commits.clear()
    oeffentlich, echt = [], db.commit

    async def commit() -> None:
        oeffentlich.append((await db.execute(select(Course.public).where(Course.id == kurs.id))).scalar_one())
        await echt()

    monkeypatch.setattr(db, "commit", commit)

    kunde = await kunden.create_customer(_request(), db, admin_user, org.id, "Musterkunde", [kurs])

    assert commits and [(sichten[KURS], KURS in linked) for sichten, linked in commits] == [
        (SICHT_BESTIMMTE, True)] * len(commits)
    assert oeffentlich == [False] * len(commits)
    assert kunde.courses == [KURS]
    assert (await _protokoll(db, kurs.id))[1:] == [("sicht", SICHT_ALLE, SICHT_BESTIMMTE, admin_user.id)]


async def _kundenstand(db, course_id: int) -> tuple[bool, str | None, set[int], int]:
    """Public, visibility, linked groups, and how many groups there are."""
    return (
        (await db.execute(select(Course.public).where(Course.course_uuid == KURS))).scalar_one(),
        await sicht_von(db, course_id),
        await _gruppen_von(db, KURS),
        len((await db.execute(select(UserGroup.id))).all()),
    )


@pytest.fixture
async def offener_kurs(db, org, admin_user, kurs, monkeypatch) -> int:  # noqa: F811
    """Readable without signing in and open to all, about to become a customer's course."""
    monkeypatch.setattr(kunden, "create_invite_code", AsyncMock(return_value={"invite_code": "Ab12Cd34"}))
    await sicht_setzen(db, kurs.id, SICHT_ALLE, None)
    kurs.public = True
    await db.commit()
    return kurs.id


async def test_kunde_prueft_das_kontingent_vor_der_sperre(
    db, org, admin_user, kurs, offener_kurs, commits, monkeypatch  # noqa: F811
) -> None:
    """The quota asks the network, so it comes first; nothing is written until the provider is locked."""
    ablauf = []

    async def vorher(_org_id: int) -> None:
        ablauf.append("sperre")
        assert not db.new and not db.dirty
        assert await _kundenstand(db, offener_kurs) == (True, SICHT_ALLE, set(), 0)

    async def kontingent(*_args) -> None:
        ablauf.append("kontingent")

    _ersetzen(monkeypatch, vorher)
    monkeypatch.setattr("src.services.users.usergroups.check_limits_with_usage", kontingent)
    commits.clear()

    await kunden.create_customer(_request(), db, admin_user, org.id, "Musterkunde", [kurs])

    assert ablauf == ["kontingent", "sperre"]
    assert len(commits) == 1
    assert await _kundenstand(db, offener_kurs) == (False, SICHT_BESTIMMTE, {1}, 1)


@pytest.mark.parametrize("wechsel", ["entfernt", "nur_noch_mitglied", "kurs_nicht_mehr"])
async def test_kunde_prueft_nach_der_sperre_neu(
    db, org, admin_user, user_role, kurs, offener_kurs, monkeypatch, wechsel  # noqa: F811
) -> None:
    """Whoever lost the right while waiting leaves nothing: no group, and the course as it was."""
    mitglied = UserOrganization.user_id == admin_user.id, UserOrganization.org_id == org.id
    if wechsel == "kurs_nicht_mehr":  # may still make groups, but no longer change the course
        rechte = {**user_role.rights, "usergroups": {"action_create": True}}
        db.add(Role(id=9, name="Gruppen", org_id=org.id, role_type=RoleTypeEnum.TYPE_ORGANIZATION,
                    role_uuid="role_gruppen", rights=rechte, creation_date="", update_date=""))
        await db.commit()
    anweisung = {
        "entfernt": delete(UserOrganization).where(*mitglied),
        "nur_noch_mitglied": update(UserOrganization).where(*mitglied).values(role_id=user_role.id),
        "kurs_nicht_mehr": update(UserOrganization).where(*mitglied).values(role_id=9),
    }[wechsel]

    async def vorher(_org_id: int) -> None:
        assert (await (await db.connection()).execute(anweisung)).rowcount == 1

    _ersetzen(monkeypatch, vorher)
    assert await _status(kunden.create_customer(
        _request(), db, admin_user, org.id, "Musterkunde", [kurs])) == 403
    assert await _kundenstand(db, offener_kurs) == (True, SICHT_ALLE, set(), 0)


async def test_kunde_ohne_kontingent_laesst_den_kurs_wie_er_war(
    db, org, admin_user, kurs, offener_kurs, monkeypatch  # noqa: F811
) -> None:
    voll = AsyncMock(side_effect=HTTPException(status_code=403, detail="voll"))
    monkeypatch.setattr("src.services.users.usergroups.check_limits_with_usage", voll)
    assert await _status(kunden.create_customer(
        _request(), db, admin_user, org.id, "Musterkunde", [kurs])) == 403
    await db.commit()  # whatever the caller still writes must not carry the course along
    assert await _kundenstand(db, offener_kurs) == (True, SICHT_ALLE, set(), 0)


# Two first entries at once --------------------------------------------------


@pytest.mark.parametrize("gewinner, protokoll", [
    (SICHT_ALLE, [("sicht", SICHT_ALLE, SICHT_BESTIMMTE, 7)]),
    (SICHT_BESTIMMTE, []),
])
async def test_gleichzeitiger_erster_eintrag(engine, tmp_path, gewinner, protokoll) -> None:
    """Another connection commits the first entry between our look and our write."""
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
        if statement.startswith("INSERT INTO learning_kurs_") and not zuvorgekommen:
            zuvorgekommen.append(statement)
            with sqlite3.connect(datei) as andere:
                andere.execute("INSERT INTO learning_kurs_sicht (course_id, sicht) VALUES (1, ?)", (gewinner,))
            andere.close()

    try:
        async with sitzung() as db:
            await sicht_setzen(db, 1, SICHT_BESTIMMTE, 7)
            (await db.get(Course, 1)).name = "Danach geändert"  # the caller's transaction still works
            await db.commit()
        assert zuvorgekommen
        async with sitzung() as db:
            assert await sicht_von(db, 1) == SICHT_BESTIMMTE
            assert await _protokoll(db, 1) == protokoll
            assert (await db.get(Course, 1)).name == "Danach geändert"
    finally:
        await zwei.dispose()


async def test_gleichzeitiger_erster_eintrag_postgres(pg) -> None:
    """On PostgreSQL the second writer waits for the first and then updates its entry."""
    sitzung = async_sessionmaker(pg, class_=AsyncSession, expire_on_commit=False)
    async with sitzung() as db:
        db.add(Organization(id=1, name="A", slug="a", email="a@example.com", org_uuid="org_a"))
        await db.flush()
        db.add(Course(id=1, name="Kurs", public=False, open_to_contributors=False, org_id=1, course_uuid=KURS))
        await db.commit()

    async with sitzung() as erste, sitzung() as zweite:
        await sicht_setzen(erste, 1, SICHT_ALLE, None)
        wartet = asyncio.create_task(sicht_setzen(zweite, 1, SICHT_BESTIMMTE, None))
        await asyncio.sleep(0.5)
        assert not wartet.done()
        await erste.commit()
        await wartet
        await zweite.commit()

    async with sitzung() as db:
        assert await sicht_von(db, 1) == SICHT_BESTIMMTE
        assert await _protokoll(db, 1) == [
            ("sicht", None, SICHT_ALLE, None), ("sicht", SICHT_ALLE, SICHT_BESTIMMTE, None),
        ]


@pytest.mark.parametrize("zuerst", ["kopie", "kunde"])
async def test_kopie_und_kundengruppe_zugleich_postgres(pg, zuerst) -> None:
    """On PostgreSQL whichever comes second waits: no copy is open to all and linked to the customer."""
    sitzung = async_sessionmaker(pg, class_=AsyncSession, expire_on_commit=False)
    gehalten, weiter = asyncio.Event(), asyncio.Event()

    def anhalten(db) -> None:
        """Stop the first one just before its commit."""
        echt = db.commit

        async def commit() -> None:
            gehalten.set()
            await weiter.wait()
            await echt()

        db.commit = commit

    async def kopieren(db, admin) -> None:
        await clone_course(_request(), KURS, admin, db)

    async def verknuepfen(db, admin) -> None:
        await add_resources_to_usergroup(_request(), db, admin, 1, KURS)

    async with sitzung() as db:
        db.add(Organization(id=1, name="A", slug="a", email="a@example.com", org_uuid="org_a"))
        await db.flush()
        await install_default_elements(db)
        db.add(Course(id=100, name="Kurs", public=False, open_to_contributors=False, org_id=1, course_uuid=KURS))
        admin = await _konto(db, 1, "admin-a", (1, 1))
        await _gruppe(db, 1)
        await sicht_setzen(db, 100, SICHT_ALLE, None)
        await db.commit()

    erster, zweiter = (kopieren, verknuepfen) if zuerst == "kopie" else (verknuepfen, kopieren)
    with patch("os.makedirs"):
        async with sitzung() as eine, sitzung() as andere:
            anhalten(eine)
            vorn = asyncio.create_task(erster(eine, admin))
            await gehalten.wait()
            hinten = asyncio.create_task(zweiter(andere, admin))
            await asyncio.sleep(0.5)
            assert not hinten.done()
            weiter.set()
            await vorn
            await hinten

    async with sitzung() as db:
        kopie = (await db.execute(select(Course).where(Course.course_uuid != KURS))).scalars().one()
        stand = await sicht_von(db, kopie.id), await _gruppen_von(db, kopie.course_uuid)
    assert stand == ((SICHT_ALLE, set()) if zuerst == "kopie" else (SICHT_BESTIMMTE, {1}))


@pytest.mark.parametrize("sicht", [SICHT_ALLE, SICHT_BESTIMMTE])
@pytest.mark.parametrize("zuerst", ["kunde", "sicht"])
async def test_kundenanlage_und_sichtbarkeit_zugleich_postgres(pg, monkeypatch, zuerst, sicht) -> None:
    """Both lock provider, visibility, course: the second waits instead of locking up with the first, and
    whoever comes last, the customer's course ends up restricted, linked and behind the sign-in."""
    monkeypatch.setattr(kunden, "create_invite_code", AsyncMock(return_value={"invite_code": "Ab12Cd34"}))
    sitzung = async_sessionmaker(pg, class_=AsyncSession, expire_on_commit=False)
    gehalten, weiter = asyncio.Event(), asyncio.Event()

    def anhalten(db) -> None:
        """Stop the first one just before its commit."""
        echt = db.commit

        async def commit() -> None:
            gehalten.set()
            await weiter.wait()
            await echt()

        db.commit = commit

    async def anlegen(db, admin) -> str:
        kurs = (await db.execute(select(Course).where(Course.course_uuid == KURS))).scalars().one()  # noqa: F811
        await kunden.create_customer(_request(), db, admin, 1, "Musterkunde", [kurs])
        return "angelegt"

    async def aendern(db, admin) -> str:
        try:
            await sichtbarkeit_aendern(db, admin, KURS, sicht, False)
        except Konflikt:
            return "gefragt"
        return "geaendert"

    async with sitzung() as db:
        db.add(Organization(id=1, name="A", slug="a", email="a@example.com", org_uuid="org_a"))
        await db.flush()
        await install_default_elements(db)
        db.add(Course(id=100, name="Kurs", public=True, open_to_contributors=False, org_id=1, course_uuid=KURS))
        admin = await _konto(db, 1, "admin-a", (1, 1))
        await db.commit()

    erster, zweiter = (anlegen, aendern) if zuerst == "kunde" else (aendern, anlegen)
    async with sitzung() as eine, sitzung() as andere:
        anhalten(eine)
        vorn = asyncio.create_task(erster(eine, admin))
        await gehalten.wait()
        hinten = asyncio.create_task(zweiter(andere, admin))
        await asyncio.sleep(0.5)
        assert not hinten.done()
        weiter.set()
        ergebnisse = await asyncio.wait_for(asyncio.gather(vorn, hinten), 10)

    danach = "gefragt" if sicht == SICHT_ALLE else "geaendert"
    assert ergebnisse == (["angelegt", danach] if zuerst == "kunde" else ["geaendert", "angelegt"])
    async with sitzung() as db:
        assert await _kundenstand(db, 100) == (False, SICHT_BESTIMMTE, {1}, 1)
