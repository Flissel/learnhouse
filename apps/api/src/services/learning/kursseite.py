"""Who may open the course page, who may change something there, and as whom Learning knows her.

Root and the Admins of the course's provider see and change, the lead of the course looks on. In the demo,
where every visitor is Admin, only Root changes. For everybody else there is no such course, whatever else
her role allows."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.courses.courses import Course
from src.security.org_auth import enforce_org_mfa
from src.services.demo.guards import is_demo_org
from src.services.learning.kurs_kennung import kennung_oder_nichts
from src.services.learning.kursleitung import leitet
from src.services.learning.personen import KennungVergeben, actor_von, learner_id, person_zu_actor
from src.services.learning.verwaltung import Person, Rolle, rolle_von


class KursFehlt(Exception):
    """There is no such course for this person (route: 404, never 403)."""


@dataclass(frozen=True)
class Kurszugang:
    course_uuid: str
    course_id: str  # as Learning knows the course
    titel: str
    darf_aendern: bool


async def rolle_aendert(db: AsyncSession, rolle: Rolle | None, org_id: int) -> bool:
    """Whether this role at the provider may change its courses in the Werkstatt."""
    return rolle is Rolle.ROOT or (rolle is Rolle.ADMIN and not await is_demo_org(org_id, db))


async def kurszugang(db: AsyncSession, person: Person, course_uuid: str) -> Kurszugang:
    """The person's access to this course, else ``KursFehlt``.

    Whoever has it must also meet the provider's two-factor and sign-in rules (403 as in the administration)."""
    course = (await db.execute(select(Course).where(Course.course_uuid == course_uuid))).scalars().first()
    course_id = kennung_oder_nichts(course_uuid)
    if course is None or course_id is None:
        raise KursFehlt()
    rolle = await rolle_von(db, person, course.org_id)
    if rolle not in (Rolle.ROOT, Rolle.ADMIN) and not await leitet(db, person.id, course_uuid):
        raise KursFehlt()
    await enforce_org_mfa(person.id, course.org_id, db)
    darf_aendern = await rolle_aendert(db, rolle, course.org_id)
    return Kurszugang(course_uuid=course_uuid, course_id=course_id, titel=course.name, darf_aendern=darf_aendern)


async def person_fuer_learning(db: AsyncSession, person: Person) -> str:
    """The person's ``actor_id``, stored on first use as ``actor_von`` does.

    Without a membership, which here only Root can be, there is nothing to make a lasting id from: she gets
    one for this request that is not stored. ``KennungVergeben`` when the id is another account's."""
    try:
        return await actor_von(db, person)
    except HTTPException:  # its only one: no membership
        kennung = learner_id(person, None)
    if await person_zu_actor(db, kennung) is not None:
        raise KennungVergeben(kennung)
    return kennung
