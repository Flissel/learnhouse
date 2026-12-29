"""A role counts only at the provider where the person holds it."""

from __future__ import annotations

from datetime import datetime
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException

from src.db.courses.activities import Activity
from src.db.courses.assignments import Assignment, AssignmentUserSubmission, GradingTypeEnum
from src.db.courses.courses import Course, CourseCreate
from src.db.resource_authors import ResourceAuthor, ResourceAuthorshipEnum, ResourceAuthorshipStatusEnum
from src.db.roles import Role, RoleTypeEnum
from src.db.user_organizations import UserOrganization
from src.db.usergroups import UserGroupCreate
from src.db.users import APITokenUser, PublicUser, User
from src.routers.ai import courseplanning
from src.routers.courses.migration import require_migration_org_access
from src.security.rbac.rbac import authorization_verify_based_on_roles
from src.security.rbac.types import AccessAction
from src.services.ai.schemas.courseplanning import CoursePlan, CoursePlanningSessionData, FinalizeCoursePlanRequest
from src.services.courses.activities.activities import get_activityby_id
from src.services.courses.activities.assignments import (
    get_grade_assignment_submission,
    read_assignment_submissions,
    read_user_assignment_submissions,
)
from src.services.courses.courses import clone_course, create_course
from src.services.courses.transfer.export_service import export_course
from src.services.users.usergroups import create_usergroup
from src.tests.conftest import ADMIN_RIGHTS, USER_RIGHTS
from src.tests.learning.test_alle_nur_lesen import INHALT, _status
from src.tests.learning.test_sichtbarkeit import KURS, _pruefen, _request, kurs  # noqa: F401  (fixture)

KURS_B = "course_00000000-0000-4000-8000-000000000002"


@pytest.fixture
async def anbieter(db, org, other_org, kurs):  # noqa: F811
    """The built-in roles (they belong to no provider), one course each in A and B, and in A's course
    a locked lesson with an assignment that person 90 has handed in.

    Role 3 gets the right to change courses here, so that the rights decide and not the role number."""
    now = str(datetime.now())
    for rolle_id in (1, 2, 3, 4):
        db.add(Role(id=rolle_id, name=f"Rolle {rolle_id}", org_id=None, role_type=RoleTypeEnum.TYPE_GLOBAL,
                    role_uuid=f"role_global_{rolle_id}", creation_date=now, update_date=now,
                    rights=(USER_RIGHTS if rolle_id == 4 else ADMIN_RIGHTS).model_dump()))
    db.add(Course(id=102, name="Kurs B", public=False, published=True, open_to_contributors=False,
                  org_id=other_org.id, course_uuid=KURS_B, creation_date=now, update_date=now))
    db.add(User(id=90, username="abgabe", first_name="x", last_name="x", email="abgabe@example.com",
                password="x", user_uuid="user_abgabe", creation_date=now, update_date=now))
    db.add(Activity(id=1, name="Lektion", activity_type="TYPE_DYNAMIC", activity_sub_type="SUBTYPE_DYNAMIC_PAGE",
                    content=INHALT, published=True, lock_type="restricted", org_id=org.id, course_id=kurs.id,
                    activity_uuid="activity_a", creation_date=now, update_date=now))
    await db.commit()
    db.add(Assignment(id=1, title="Aufgabe", description="", due_date="", published=True,
                      grading_type=GradingTypeEnum.NUMERIC, org_id=org.id, course_id=kurs.id, chapter_id=1,
                      activity_id=1, assignment_uuid="assignment_a", creation_date=now, update_date=now))
    await db.commit()
    db.add(AssignmentUserSubmission(user_id=90, assignment_id=1, grade=1, creation_date=now, update_date=now,
                                    assignmentusersubmission_uuid="assignmentusersubmission_90"))
    await db.commit()


async def _person(db, rolle_a: int | None, rolle_b: int | None) -> PublicUser:
    now = str(datetime.now())
    db.add(User(id=50, username="p", first_name="p", last_name="p", email="p@example.com",
                password="x", user_uuid="user_p", creation_date=now, update_date=now))
    await db.commit()
    for org_id, rolle_id in ((1, rolle_a), (2, rolle_b)):
        if rolle_id is not None:
            db.add(UserOrganization(user_id=50, org_id=org_id, role_id=rolle_id, creation_date=now, update_date=now))
    await db.commit()
    return PublicUser(id=50, username="p", first_name="p", last_name="p", email="p@example.com", user_uuid="user_p")


async def _rechte_in_a(db, user) -> dict[str, bool]:
    with patch("src.services.courses.transfer.export_service._build_export_zip", return_value="kurs.zip"):
        export = await _status(export_course(_request(), KURS, user, db))
    abgaben = await read_assignment_submissions(_request(), "assignment_a", user, db)
    return {
        "aendern": (await _pruefen(db, user, KURS, AccessAction.UPDATE)).allowed,
        "loeschen": (await _pruefen(db, user, KURS, AccessAction.DELETE)).allowed,
        "export": export == 200,
        "abgabenliste": [z["user_id"] for z in abgaben] == [90],
        "abgaben": await _status(read_user_assignment_submissions(_request(), "assignment_a", 90, user, db)) == 200,
        "note": await _status(get_grade_assignment_submission(_request(), 90, "assignment_a", user, db)) == 200,
        "gesperrte_lektion": (await get_activityby_id(_request(), 1, user, db)).content == INHALT,
    }


@pytest.mark.parametrize("rolle_b", [1, 2, 3])
async def test_rolle_in_b_gibt_in_a_nichts(db, anbieter, rolle_b) -> None:
    user = await _person(db, 4, rolle_b)
    assert set((await _rechte_in_a(db, user)).values()) == {False}, await _rechte_in_a(db, user)
    assert (await _pruefen(db, user, KURS_B, AccessAction.UPDATE)).allowed


@pytest.mark.parametrize("rolle_a", [1, 2, 3])
async def test_rolle_in_a_bleibt_neben_einer_kleineren_in_b(db, anbieter, rolle_a) -> None:
    user = await _person(db, rolle_a, 4)
    assert set((await _rechte_in_a(db, user)).values()) == {True}, await _rechte_in_a(db, user)
    assert not (await _pruefen(db, user, KURS_B, AccessAction.UPDATE)).allowed


async def test_root_ohne_mitgliedschaft_unveraendert(db, anbieter) -> None:
    user = await _person(db, None, None)
    (await db.get(User, 50)).is_superadmin = True
    await db.commit()
    for uuid in (KURS, KURS_B):
        assert await authorization_verify_based_on_roles(_request(), user.id, "update", uuid, db)


async def test_anlegen_ohne_zielanbieter_zaehlt_jede_rolle(db, anbieter) -> None:
    """„course_x“ names no provider; who may create where is up to the callers."""
    user = await _person(db, 4, 1)
    assert await authorization_verify_based_on_roles(_request(), user.id, "create", "course_x", db)


# Creating -------------------------------------------------------------------

ANGEKOMMEN = 418  # past every permission check: the usage limit is asked next


async def _anlegen(db, user, org_id: int) -> dict[str, int]:
    """Status of every way to create a course or a group in the provider."""
    vorlage = KURS if org_id == 1 else KURS_B
    grenze = AsyncMock(side_effect=HTTPException(status_code=ANGEKOMMEN))
    kurs_neu = CourseCreate(name="Neu", description="", about="", org_id=org_id, public=False,
                            open_to_contributors=False)
    plan = FinalizeCoursePlanRequest(session_uuid="cp", plan=CoursePlan(
        name="Neu", description="", learnings="", tags=[], chapters=[]))
    with patch("src.services.courses.courses.check_limits_with_usage", new=grenze), \
         patch("src.services.users.usergroups.check_limits_with_usage", new=grenze), \
         patch.object(courseplanning, "Course", side_effect=HTTPException(status_code=ANGEKOMMEN)), \
         patch.object(courseplanning, "get_course_planning_session",
                      return_value=CoursePlanningSessionData(session_uuid="cp", org_id=org_id)):
        return {
            "neu": await _status(create_course(_request(), org_id, kurs_neu, user, db)),
            "kopie": await _status(clone_course(_request(), vorlage, user, db)),
            "planung": await _status(courseplanning.finalize_course_plan(_request(), plan, user, db)),
            "umzug": ANGEKOMMEN if await _status(
                require_migration_org_access(_request(), org_id, user, db)) == 200 else 403,
            "gruppe": await _status(create_usergroup(
                _request(), db, user, UserGroupCreate(name="G", description="", org_id=org_id))),
        }


async def _autorin(db, user) -> None:
    """The person wrote both courses, so that a copy fails only for the right to create."""
    for uuid in (KURS, KURS_B):
        db.add(ResourceAuthor(resource_uuid=uuid, user_id=user.id, authorship=ResourceAuthorshipEnum.CREATOR,
                              authorship_status=ResourceAuthorshipStatusEnum.ACTIVE, creation_date="", update_date=""))
    await db.commit()


async def test_anlegen_nur_mit_rolle_im_zielanbieter(db, anbieter) -> None:
    user = await _person(db, 4, 1)
    await _autorin(db, user)
    in_a, in_b = await _anlegen(db, user, 1), await _anlegen(db, user, 2)
    assert set(in_a.values()) == {403}, in_a
    assert set(in_b.values()) == {ANGEKOMMEN}, in_b


async def test_anlegen_im_eigenen_anbieter(db, anbieter) -> None:
    user = await _person(db, 1, None)
    in_a, in_b = await _anlegen(db, user, 1), await _anlegen(db, user, 2)
    assert set(in_a.values()) == {ANGEKOMMEN}, in_a
    assert set(in_b.values()) == {403}, in_b


async def test_root_legt_ueberall_an(db, anbieter) -> None:
    user = await _person(db, None, None)
    (await db.get(User, 50)).is_superadmin = True
    await db.commit()
    for org_id in (1, 2):
        wege = await _anlegen(db, user, org_id)
        assert set(wege.values()) == {ANGEKOMMEN}, (org_id, wege)


@pytest.mark.parametrize("rolle, gruppe", [(4, 403), (1, ANGEKOMMEN)])
async def test_schluessel_legt_mit_eigenem_recht_an(db, anbieter, rolle, gruppe) -> None:
    """For courses the rights of the key count alone; for groups whoever made it must still have hers."""
    await _person(db, rolle, None)
    schluessel = APITokenUser(org_id=1, token_name="t", created_by_user_id=50, rights={
        "courses": {"action_create": True, "action_update": True}, "usergroups": {"action_create": True}})
    wege = await _anlegen(db, schluessel, 1)
    assert wege.pop("gruppe") == gruppe
    assert set(wege.values()) == {ANGEKOMMEN}, wege
