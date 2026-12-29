"""Visibility per course: „alle“ (every member of any provider here) or „bestimmte“.

No entry means the course follows LearnHouse's own rules, exactly like „bestimmte“.
``course.public`` is a different thing (readable without signing in) and plays no part here; choosing
„bestimmte“ in the administration ends it (``kursverwaltung.sichtbarkeit_aendern``).

The shared demo stands apart, since anybody gets into it: visiting it is no membership in the sense
of „alle“, and its own courses are never „alle“.
"""

from __future__ import annotations

from collections.abc import Collection
from typing import Literal

from fastapi import HTTPException
from sqlalchemy import ColumnElement, select, update
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.courses.courses import Course
from src.db.learning.kurse import LearningKursProtokoll, LearningKursSicht, jetzt
from src.db.organizations import Organization
from src.db.user_organizations import UserOrganization
from src.db.usergroup_resources import UserGroupResource
from src.services.demo.guards import is_demo_org

SICHT_ALLE = "alle"
SICHT_BESTIMMTE = "bestimmte"
Sicht = Literal["alle", "bestimmte"]
NICHT_IN_DER_DEMO = "Kurse der Demo lassen sich nicht für alle öffnen."


async def sicht_von(db: AsyncSession, course_id: int) -> str | None:
    return (await sichten_von(db, [course_id])).get(course_id)


async def sichten_von(db: AsyncSession, course_ids: Collection[int]) -> dict[int, str]:
    """The entries of these courses; a course without one is missing from the result."""
    if not course_ids:
        return {}
    zeilen = await db.execute(
        select(LearningKursSicht.course_id, LearningKursSicht.sicht).where(
            LearningKursSicht.course_id.in_(list(course_ids))
        )
    )
    return {int(course_id): sicht for course_id, sicht in zeilen.all()}


async def sicht_sperren(db: AsyncSession, course_id: int) -> str | None:
    """``sicht_von`` with the entry locked until the commit: nobody changes it or links a customer meanwhile.

    Whoever also locks the provider (``anbieter_sperren``) does that first."""
    zeile = await db.execute(
        select(LearningKursSicht.sicht).where(LearningKursSicht.course_id == course_id).with_for_update()
    )
    return zeile.scalar_one_or_none()


async def _erster_eintrag(db: AsyncSession, course_id: int, sicht: str, akteur_id: int | None) -> bool:
    """Write the first entry; False if another request has done so meanwhile (it waits for that one's commit)."""
    dialekt = sqlite if db.get_bind().dialect.name == "sqlite" else postgresql
    ergebnis = await db.execute(
        dialekt.insert(LearningKursSicht)
        .values(course_id=course_id, sicht=sicht, geaendert_von=akteur_id, geaendert_am=jetzt())
        .on_conflict_do_nothing(index_elements=["course_id"])
    )
    return ergebnis.rowcount == 1


async def erste_sicht(db: AsyncSession, org_id: int, sicht: str) -> str:
    """``sicht`` for a new course of this provider; „bestimmte“ in the demo."""
    return SICHT_BESTIMMTE if sicht == SICHT_ALLE and await is_demo_org(org_id, db) else sicht


async def sicht_setzen(db: AsyncSession, course_id: int, sicht: str, akteur_id: int | None) -> bool:
    """Set the visibility and log the change; flushes, the caller commits. True if it changed.

    The same value again writes nothing. „alle“ is refused (403) for courses of the demo. Who may do
    this is the caller's check.

    The course's entry stays locked until the commit, also if nothing changes: whoever links a group
    calls this in the same transaction, and whoever opens the course looks for groups after it."""
    if sicht not in (SICHT_ALLE, SICHT_BESTIMMTE):
        raise ValueError(f"unknown visibility: {sicht!r}")
    if sicht == SICHT_ALLE:
        org_id = (await db.execute(select(Course.org_id).where(Course.id == course_id))).scalar_one_or_none()
        if await is_demo_org(org_id, db):
            raise HTTPException(status_code=403, detail=NICHT_IN_DER_DEMO)
    alt = await sicht_sperren(db, course_id)
    if alt is None and not await _erster_eintrag(db, course_id, sicht, akteur_id):
        alt = await sicht_sperren(db, course_id)
    if alt == sicht:
        return False
    if alt is not None:
        await db.execute(
            update(LearningKursSicht)
            .where(LearningKursSicht.course_id == course_id)
            .values(sicht=sicht, geaendert_von=akteur_id, geaendert_am=jetzt())
        )
    db.add(LearningKursProtokoll(course_id=course_id, art="sicht", alt=alt, neu=sicht, akteur_id=akteur_id))
    await db.flush()
    return True


async def ist_irgendwo_mitglied(db: AsyncSession, user_id: int) -> bool:
    """Whether the account belongs to at least one provider of this installation, the demo aside."""
    mitgliedschaft = (
        await db.execute(
            select(UserOrganization.id)
            .join(Organization, Organization.id == UserOrganization.org_id)
            .where(UserOrganization.user_id == user_id, Organization.is_demo.is_not(True))
            .limit(1)
        )
    ).scalars().first()
    return mitgliedschaft is not None


async def _in_angeboten(db: AsyncSession, course_uuids: Collection[str]) -> set[str]:
    """Those of the courses that are linked to the access group of a paid offer."""
    from src.security.rbac.rbac import _get_offer_for_usergroup  # rbac imports this module

    zeilen = (
        await db.execute(
            select(UserGroupResource.resource_uuid, UserGroupResource.usergroup_id).where(
                UserGroupResource.resource_uuid.in_(list(course_uuids))
            )
        )
    ).all()
    verkauft = {g for g in {gruppe_id for _, gruppe_id in zeilen} if await _get_offer_for_usergroup(g, db)}
    return {course_uuid for course_uuid, gruppe_id in zeilen if gruppe_id in verkauft}


async def fuer_alle_lesbare(db: AsyncSession, user_id: int, *bedingungen: ColumnElement[bool]) -> set[str]:
    """``course_uuid`` of every course that „alle“ lets this person read: published, not sold, none of the
    demo's, and she is a member somewhere. ``bedingungen`` narrow down the courses.

    Says nothing about the other ways to a course, nor about its provider's sign-in rules."""
    zeilen = await db.execute(
        select(Course.course_uuid)
        .join(LearningKursSicht, LearningKursSicht.course_id == Course.id)
        .join(Organization, Organization.id == Course.org_id)
        .where(
            LearningKursSicht.sicht == SICHT_ALLE,
            Course.published.is_(True),
            Organization.is_demo.is_not(True),
            *bedingungen,
        )
    )
    kurse = set(zeilen.scalars().all())
    if not kurse or not await ist_irgendwo_mitglied(db, user_id):
        return set()
    return kurse - await _in_angeboten(db, kurse)


async def fuer_alle_lesbar(db: AsyncSession, course_uuid: str, user_id: int) -> bool:
    """``fuer_alle_lesbare`` for one course."""
    return course_uuid in await fuer_alle_lesbare(db, user_id, Course.course_uuid == course_uuid)
