"""„Alle in VibeMind“ means reading and practising, not managing and not taking away."""

from __future__ import annotations

from datetime import datetime
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from src.core.events.database import get_db_session
from src.db.courses.activities import Activity, ActivityLockType, ActivitySubTypeEnum, ActivityTypeEnum
from src.db.courses.activity_versions import ActivityVersion
from src.db.courses.chapter_activities import ChapterActivity
from src.db.courses.chapters import Chapter, LockType
from src.db.courses.course_chapters import CourseChapter
from src.db.resource_authors import ResourceAuthor, ResourceAuthorshipEnum, ResourceAuthorshipStatusEnum
from src.db.roles import Role, RoleTypeEnum
from src.db.usergroup_resources import UserGroupResource
from src.db.usergroup_user import UserGroupUser
from src.db.usergroups import UserGroup
from src.db.user_organizations import UserOrganization
from src.routers.courses.courses import router as kurs_router
from src.routers.stream import _verify_course_activity_access
from src.security.auth import get_current_user
from src.security.features_utils.dependencies import require_courses_feature
from src.security.rbac.rbac import check_usergroup_access
from src.security.rbac.types import AccessContext
from src.services.courses.activities.activities import get_activities, get_activity, get_activityby_id
from src.services.courses.activities.versioning import (
    get_activity_state,
    get_activity_version,
    get_activity_versions,
)
from src.services.courses.contributors import get_course_contributors
from src.services.courses.courses import clone_course
from src.services.courses.lock_usergroups import get_activity_usergroups, get_chapter_usergroups
from src.services.courses.transfer.export_service import export_course, export_courses_batch
from src.services.learning.sichtbarkeit import SICHT_ALLE, fuer_alle_lesbar, sicht_setzen
from src.tests.conftest import USER_RIGHTS
from src.tests.learning.test_sichtbarkeit import (  # noqa: F401  (fixtures)
    KURS,
    _konto,
    _pruefen,
    _regel,
    _request,
    kurs,
    leute,
)

VERSIONING = "src.services.courses.activities.versioning.check_feature_access"
ANGEBOT = "src.security.rbac.rbac._get_offer_for_usergroup"
LEKTION = "activity_a"
KAPITEL = "chapter_a"
INHALT = {"type": "doc", "content": ["geheim"]}


@pytest.fixture
async def bestand(db, org, admin_role, leute, kurs):  # noqa: F811
    """Provider A's private course, set to „alle“, with one lesson and a group of A linked to it.

    ``lehrkraft_*`` may create courses in A but not change this one; ``*_fremd`` are not in the group."""
    now = str(datetime.now())
    rechte = USER_RIGHTS.model_dump()
    rechte["courses"]["action_create"] = True
    db.add(Role(id=3, name="Lehrkraft", org_id=org.id, role_type=RoleTypeEnum.TYPE_ORGANIZATION,
                role_uuid="role_lehrkraft", rights=rechte, creation_date=now, update_date=now))
    await db.commit()
    for user_id, name, role_id in (
        (21, "autorin", 4), (22, "admin-a", 1), (23, "lehrkraft-gruppe", 3), (24, "lehrkraft-fremd", 3),
    ):
        leute[name.replace("-", "_")] = await _konto(db, user_id, name, None)
        db.add(UserOrganization(user_id=user_id, org_id=org.id, role_id=role_id, creation_date=now, update_date=now))
    db.add(ResourceAuthor(resource_uuid=KURS, user_id=21, authorship=ResourceAuthorshipEnum.CREATOR,
                          authorship_status=ResourceAuthorshipStatusEnum.ACTIVE, creation_date=now, update_date=now))
    db.add(UserGroup(id=1, name="Gruppe A", description="", org_id=org.id, usergroup_uuid="usergroup_a",
                     creation_date=now, update_date=now))
    db.add(Chapter(id=1, name="Kapitel", description="", org_id=org.id, course_id=kurs.id,
                   chapter_uuid=KAPITEL, creation_date=now, update_date=now))
    db.add(Activity(id=1, name="Lektion", activity_type=ActivityTypeEnum.TYPE_DYNAMIC,
                    activity_sub_type=ActivitySubTypeEnum.SUBTYPE_DYNAMIC_PAGE, content=INHALT, details={"a": 1},
                    published=True, org_id=org.id, course_id=kurs.id, activity_uuid=LEKTION,
                    creation_date=now, update_date=now))
    await db.commit()
    db.add(CourseChapter(chapter_id=1, course_id=kurs.id, org_id=org.id, order=1, creation_date=now, update_date=now))
    db.add(ChapterActivity(order=1, chapter_id=1, activity_id=1, course_id=kurs.id, org_id=org.id,
                           creation_date=now, update_date=now))
    db.add(ActivityVersion(activity_id=1, org_id=org.id, version_number=1, content=INHALT, created_at=datetime.now()))
    db.add(UserGroupResource(usergroup_id=1, resource_uuid=KURS, org_id=org.id, creation_date=now, update_date=now))
    for user_id in (11, 23):
        db.add(UserGroupUser(usergroup_id=1, user_id=user_id, org_id=org.id, creation_date=now, update_date=now))
    await sicht_setzen(db, kurs.id, SICHT_ALLE, None)
    await db.commit()
    return leute


NUR_ALLE = ("teilnehmend_b", "lehrkraft_fremd")
WIE_BISHER = ("teilnehmend_a", "autorin", "admin_a", "lehrkraft_gruppe")
DARF_AENDERN = ("autorin", "admin_a")


async def _status(aufruf) -> int:
    try:
        await aufruf
    except HTTPException as fehler:
        return fehler.status_code
    return 200


# 1: order and flag ----------------------------------------------------------


@pytest.mark.parametrize("wer, wodurch", [
    ("teilnehmend_b", "via_open_to_all"),
    ("lehrkraft_fremd", "via_open_to_all"),
    ("teilnehmend_a", "via_usergroup"),
    ("autorin", "via_authorship"),
    ("admin_a", "via_admin"),
])
async def test_grund_bleibt_wo_schon_ein_zugang_besteht(db, bestand, wer, wodurch) -> None:
    for context in (AccessContext.PUBLIC_VIEW, AccessContext.DASHBOARD):
        entscheidung = await _pruefen(db, bestand[wer], KURS, context=context)
        gesetzt = {n for n, wert in entscheidung.model_dump().items() if n.startswith("via_") and wert}
        assert entscheidung.allowed and gesetzt == {wodurch}, context
    assert [n for n, w in (await _pruefen(db, bestand[wer], KAPITEL)).model_dump().items()
            if n.startswith("via_") and w] == [wodurch]


# 2, 6, 7: nothing to manage, nothing to take away ---------------------------


async def _verwaltendes_lesen(db, user) -> dict[str, int]:
    with patch(VERSIONING, new_callable=AsyncMock):
        return {
            "fassungen": await _status(get_activity_versions(_request(), LEKTION, user, db)),
            "fassung": await _status(get_activity_version(_request(), LEKTION, 1, user, db)),
            "stand": await _status(get_activity_state(_request(), LEKTION, user, db)),
            "gruppen_kapitel": await _status(get_chapter_usergroups(_request(), KAPITEL, user, db)),
            "gruppen_lektion": await _status(get_activity_usergroups(_request(), LEKTION, user, db)),
            "beteiligte": await _status(get_course_contributors(_request(), KURS, user, db)),
        }


@pytest.mark.parametrize("wer, status", [(w, 403) for w in NUR_ALLE] + [(w, 200) for w in WIE_BISHER])
async def test_verwaltendes_lesen(db, bestand, wer, status) -> None:
    ergebnis = await _verwaltendes_lesen(db, bestand[wer])
    assert set(ergebnis.values()) == {status}, ergebnis


@pytest.mark.parametrize("wer", NUR_ALLE + WIE_BISHER)
async def test_kopieren_verlangt_aendern_am_kurs(db, bestand, wer) -> None:
    """418 stands for the quota check, the first step after all permissions passed.

    The author may create courses here, so that only the right to the original decides."""
    rolle = await db.get(Role, 3)
    autorin = (await db.execute(select(UserOrganization).where(UserOrganization.user_id == 21))).scalars().one()
    autorin.role_id = rolle.id
    await db.commit()
    with patch("src.services.courses.courses.check_limits_with_usage",
               new=AsyncMock(side_effect=HTTPException(status_code=418))):
        assert await _status(clone_course(_request(), KURS, bestand[wer], db)) == (418 if wer in DARF_AENDERN else 403)


async def test_kopie_behaelt_die_sperren(db, bestand) -> None:
    (await db.get(Chapter, 1)).lock_type = LockType.RESTRICTED
    (await db.get(Activity, 1)).lock_type = ActivityLockType.AUTHENTICATED
    await db.commit()

    with patch("os.makedirs"), \
         patch("src.services.courses.courses.check_limits_with_usage", new_callable=AsyncMock), \
         patch("src.services.courses.courses.increase_feature_usage", new_callable=AsyncMock):
        kopie = await clone_course(_request(), KURS, bestand["admin_a"], db)

    kapitel = (await db.execute(select(Chapter).where(Chapter.course_id == kopie.id))).scalars().one()
    lektion = (await db.execute(select(Activity).where(Activity.course_id == kopie.id))).scalars().one()
    assert (kapitel.lock_type, lektion.lock_type) == (LockType.RESTRICTED, ActivityLockType.AUTHENTICATED)


@pytest.mark.parametrize("wer", NUR_ALLE + WIE_BISHER)
async def test_export_verlangt_aendern_am_kurs(db, bestand, wer) -> None:
    status = 200 if wer in DARF_AENDERN else 403
    with patch("src.services.courses.transfer.export_service._build_export_zip", return_value="kurs.zip"):
        assert await _status(export_course(_request(), KURS, bestand[wer], db)) == status
        assert await _status(export_courses_batch(_request(), [KURS], bestand[wer], db)) == status


async def test_beteiligte_nennen_kontodaten_nur_mit_aenderungsrecht(db, bestand) -> None:
    for wer in WIE_BISHER:
        [eintrag] = await get_course_contributors(_request(), KURS, bestand[wer], db)
        assert (eintrag["user"]["username"], eintrag["authorship"]) == ("autorin", ResourceAuthorshipEnum.CREATOR)
        privat = {"email", "is_superadmin", "signup_method", "last_login_at", "extra_metadata"} & set(eintrag["user"])
        assert bool(privat) is (wer in DARF_AENDERN), (wer, privat)


# 3: no account data of the authors ------------------------------------------


async def _autoren(db, user, nur: tuple[str, ...] | None = None) -> dict[str, dict]:
    """The one author as each course answer names her, read over HTTP like the web client does."""
    app = FastAPI()
    app.include_router(kurs_router, prefix="/courses")
    app.dependency_overrides = {
        get_db_session: lambda: db, get_current_user: lambda: user, require_courses_feature: lambda: True,
    }
    wege = {
        "kurs": f"/courses/{KURS}", "nummer": "/courses/id/101", "meta": f"/courses/{KURS}/meta",
        "liste": "/courses/org_slug/test-org/page/1/limit/10",
        "suche": "/courses/org_slug/test-org/search?query=Kurs",
    }
    ergebnis = {}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        for name, pfad in wege.items():
            if nur is not None and name not in nur:
                continue
            antwort = await client.get(pfad)
            assert antwort.status_code == 200, (name, antwort.text)
            kurse = antwort.json()
            for eintrag in kurse if isinstance(kurse, list) else [kurse]:
                [autorin] = eintrag["authors"]
                ergebnis[name] = autorin["user"]
    return ergebnis


@pytest.mark.parametrize("wer", NUR_ALLE)
async def test_autoren_ohne_kontodaten_fuer_alle(db, bestand, wer) -> None:
    autoren = await _autoren(db, bestand[wer])
    assert {"kurs", "nummer", "meta"} <= set(autoren)
    for weg, person in autoren.items():
        assert set(person) == {"id", "user_uuid", "username", "first_name", "last_name", "avatar_image"}, weg
        assert person["first_name"] == "autorin"


async def test_listen_ohne_kontodaten_fuer_alle(db, org, bestand) -> None:
    """The lists show the course to people of other providers, but not to whoever is a member nowhere."""
    await db.execute(delete(UserGroupResource).where(UserGroupResource.resource_uuid == KURS))
    await db.commit()

    assert await _autoren(db, bestand["ohne_mitgliedschaft"], nur=("liste", "suche")) == {}
    for wer, erwartet in (("teilnehmend_b", False), ("teilnehmend_a", True), ("autorin", True), ("admin_a", True)):
        personen = await _autoren(db, bestand[wer], nur=("liste", "suche"))
        assert set(personen) == {"liste", "suche"}, wer
        for weg, person in personen.items():
            assert ("email" in person) is erwartet, (wer, weg)

    await _regel(db, org.id)  # the lists ignore sign-in rules today, and must not start failing on them
    for person in (await _autoren(db, bestand["teilnehmend_b"], nur=("liste", "suche"))).values():
        assert "email" not in person


async def test_listen_zeigen_entwurf_nur_der_autorin(db, kurs, bestand) -> None:  # noqa: F811
    kurs.published = False
    await db.commit()
    assert await _autoren(db, bestand["teilnehmend_a"], nur=("liste", "suche")) == {}
    personen = await _autoren(db, bestand["autorin"], nur=("liste", "suche"))
    assert [p["email"] for p in personen.values()] == ["autorin@example.com"] * 2


@pytest.mark.parametrize("wer", WIE_BISHER)
async def test_autoren_bleiben_vollstaendig_fuer_alle_anderen(db, bestand, wer) -> None:
    for weg, person in (await _autoren(db, bestand[wer])).items():
        assert person["email"] == "autorin@example.com" and "is_superadmin" in person, weg


# 4: locked lessons ----------------------------------------------------------


async def _lesewege(db, user) -> dict[str, bool]:
    """Per way to the lesson's content: does this person get it?"""
    einzeln = await get_activityby_id(_request(), 1, user, db)
    [aus_kapitel] = await get_activities(_request(), 1, user, db)
    for gelesen in (einzeln, aus_kapitel):
        assert gelesen.is_locked is (gelesen.content != INHALT)
        assert gelesen.details == (None if gelesen.is_locked else {"a": 1})
    return {
        "nummer": einzeln.content == INHALT,
        "kapitel": aus_kapitel.content == INHALT,
        "medien": await _status(_verify_course_activity_access(_request(), KURS, LEKTION, user, db)) == 200,
    }


async def _fassungen(db, user) -> set[bool]:
    with patch(VERSIONING, new_callable=AsyncMock):
        [erste] = await get_activity_versions(_request(), LEKTION, user, db)
        einzeln = await get_activity_version(_request(), LEKTION, 1, user, db)
    return {erste.content == INHALT, einzeln.content == INHALT}


@pytest.mark.parametrize("gesperrt", [Chapter, Activity])
async def test_gesperrte_lektion_auf_jedem_leseweg(db, org, bestand, gesperrt) -> None:
    """Locked for a second group; the course itself is linked to none."""
    now = str(datetime.now())
    zeile = await db.get(gesperrt, 1)
    zeile.lock_type = "restricted"
    db.add(UserGroup(id=2, name="Sperrgruppe", description="", org_id=org.id, usergroup_uuid="usergroup_sperre",
                     creation_date=now, update_date=now))
    await db.execute(delete(UserGroupResource).where(UserGroupResource.resource_uuid == KURS))
    await db.commit()
    db.add(UserGroupResource(usergroup_id=2, resource_uuid=KAPITEL if gesperrt is Chapter else LEKTION,
                             org_id=org.id, creation_date=now, update_date=now))
    db.add(UserGroupUser(usergroup_id=2, user_id=23, org_id=org.id, creation_date=now, update_date=now))
    await db.commit()

    for wer, offen in (("teilnehmend_b", False), ("teilnehmend_a", False),
                       ("lehrkraft_gruppe", True), ("autorin", True), ("admin_a", True)):
        wege = await _lesewege(db, bestand[wer])
        assert set(wege.values()) == {offen}, (wer, wege)
        if wer != "teilnehmend_b":
            assert await _fassungen(db, bestand[wer]) == {offen}, wer
    assert (await get_activity(_request(), LEKTION, bestand["teilnehmend_b"], db)).is_locked is True


async def test_offene_lektion_bleibt_fuer_alle_lesbar(db, bestand) -> None:
    for wer in NUR_ALLE + WIE_BISHER:
        assert set((await _lesewege(db, bestand[wer])).values()) == {True}, wer


# 5: what is paid for stays paid for ------------------------------------------


async def test_bezahlte_gruppe_geht_alle_vor(db, bestand) -> None:
    angebot = {"offer_id": 7, "offer_name": "Paket", "amount": 19.0, "currency": "EUR"}
    with patch(ANGEBOT, new=AsyncMock(return_value=angebot)):
        for wer in NUR_ALLE:
            user = bestand[wer]
            assert not await fuer_alle_lesbar(db, KURS, user.id)
            assert not (await _pruefen(db, user, KURS)).allowed
            with pytest.raises(HTTPException) as fehler:
                await check_usergroup_access(KURS, user.id, db)
            assert (fehler.value.status_code, fehler.value.detail["offer_id"]) == (402, 7)
        for wer in WIE_BISHER:
            assert (await _pruefen(db, bestand[wer], KURS)).allowed, wer
        assert await check_usergroup_access(KURS, bestand["teilnehmend_a"].id, db) is True

    for wer in NUR_ALLE:  # a linked group without an offer changes nothing
        assert (await _pruefen(db, bestand[wer], KURS)).allowed
        assert await check_usergroup_access(KURS, bestand[wer].id, db) is True


# Assignments: read-only checks, but others' submissions stay with those who teach ----


async def test_keine_fremden_abgaben_ueber_alle(db, org, kurs, bestand) -> None:  # noqa: F811
    from src.db.courses.assignments import (
        Assignment,
        AssignmentUserSubmission,
        GradingTypeEnum,
    )
    from src.services.courses.activities.assignments import (
        read_assignment_submissions,
        read_user_assignment_submissions,
    )

    now = str(datetime.now())
    db.add(Assignment(id=1, title="Aufgabe", description="", due_date="", published=True,
                      grading_type=GradingTypeEnum.NUMERIC, org_id=org.id, course_id=kurs.id, chapter_id=1,
                      activity_id=1, assignment_uuid="assignment_a", creation_date=now, update_date=now))
    await db.commit()
    for user_id in (11, 12):
        db.add(AssignmentUserSubmission(
            user_id=user_id, assignment_id=1, grade=1, creation_date=now, update_date=now,
            assignmentusersubmission_uuid=f"assignmentusersubmission_{user_id}"))
    await db.commit()

    for wer, gesehen, status in (("teilnehmend_b", {12}, 403), ("admin_a", {11, 12}, 200)):
        user = bestand[wer]
        zeilen = await read_assignment_submissions(_request(), "assignment_a", user, db)
        assert {z["user_id"] for z in zeilen} == gesehen, wer
        fremde = read_user_assignment_submissions(_request(), "assignment_a", 11, user, db)
        assert await _status(fremde) == status, wer
