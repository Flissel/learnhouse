"""Visited courses: a person has visited a course once she has a run (``TrailRun``) in it.

LearnHouse keeps the run in the person's trail at the course's provider; the trail is created on the
way. The database allows one trail per person and provider and one run per trail and course, so of two
first clicks at once the second finds the entry of the first.

Nothing here reports a visit: no analytics, no audit row, no webhook. The course page does that itself.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import case, func, select, update
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.courses.courses import Course
from src.db.trail_runs import StatusEnum, TrailRun
from src.db.trails import Trail
from src.db.user_organizations import UserOrganization

logger = logging.getLogger(__name__)


def _als_text(moment: datetime) -> str:
    """The form of LearnHouse's own timestamps, ``str(datetime.now())``: local time without a zone."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return str(moment.astimezone().replace(tzinfo=None))


def _als_zeit(gespeichert: str) -> datetime:
    """Back from that form, in UTC. An unreadable entry counts as 1970: the visit itself is certain."""
    try:
        return datetime.fromisoformat(gespeichert).astimezone(timezone.utc)
    except ValueError:
        return datetime.fromtimestamp(0, timezone.utc)


async def _anlegen(db: AsyncSession, modell: type, schluessel: list[str], **werte) -> bool:
    """Insert a row; False if one with this key exists (a concurrent one is waited for)."""
    dialekt = sqlite if db.get_bind().dialect.name == "sqlite" else postgresql
    ergebnis = await db.execute(
        dialekt.insert(modell).values(**werte).on_conflict_do_nothing(index_elements=schluessel).returning(modell.id)
    )
    return ergebnis.scalars().first() is not None


async def spur_anlegen(db: AsyncSession, user_id: int, org_id: int) -> bool:
    """The person's trail at this provider; False if she has one. The caller commits."""
    jetzt = _als_text(datetime.now(timezone.utc))
    return await _anlegen(
        db, Trail, ["user_id", "org_id"],
        user_id=user_id, org_id=org_id, trail_uuid=f"trail_{uuid4()}", creation_date=jetzt, update_date=jetzt,
    )


async def besuch_beginnen(
    db: AsyncSession, user_id: int, course: Course, begonnen_am: datetime | None = None
) -> bool:
    """Enter the visit unless there is one; True if it is new. The caller commits.

    Written in a savepoint: if it fails, the caller's session is still usable. Whether the person may
    open the course is the caller's check. A ``begonnen_am`` without a zone counts as UTC."""
    vorhanden = await db.execute(
        select(TrailRun.id).where(TrailRun.course_id == course.id, TrailRun.user_id == user_id).limit(1)
    )
    if vorhanden.scalars().first() is not None:
        return False
    beginn = _als_text(begonnen_am or datetime.now(timezone.utc))
    async with db.begin_nested():
        await spur_anlegen(db, user_id, course.org_id)
        spur_id = (
            await db.execute(select(Trail.id).where(Trail.user_id == user_id, Trail.org_id == course.org_id))
        ).scalars().one()
        return await _anlegen(
            db, TrailRun, ["trail_id", "course_id", "user_id"],
            trail_id=spur_id, course_id=course.id, org_id=course.org_id, user_id=user_id,
            data={}, status=StatusEnum.STATUS_IN_PROGRESS, creation_date=beginn, update_date=beginn,
        )


async def durchlauf_von(db: AsyncSession, user_id: int, course_id: int, *bedingungen) -> TrailRun | None:
    """The person's run in this course. Of several the one in her trail at the course's provider counts,
    without one there the oldest: older runs may sit in the trail of another provider."""
    return (
        await db.execute(
            select(TrailRun)
            .outerjoin(Trail, Trail.id == TrailRun.trail_id)
            .outerjoin(Course, Course.id == TrailRun.course_id)
            .where(TrailRun.user_id == user_id, TrailRun.course_id == course_id, *bedingungen)
            .order_by(case((Trail.org_id == Course.org_id, 0), else_=1), TrailRun.id)
            .limit(1)
        )
    ).scalars().first()


async def besuch_merken(db: AsyncSession, user_id: int, course_uuid: str, *, geuebt: bool = True) -> None:
    """Enter and commit that the person practises a course she may open: the visit, or if there is one, that
    it was used now. Begin, status and steps stay. A failure never stops the practice.

    Without ``geuebt`` she has only joined: that begins the course, but does not use it again.

    Call it last: the rollback of a failure expires what the session has loaded."""
    try:
        kurs = (await db.execute(select(Course).where(Course.course_uuid == course_uuid))).scalars().one()
        if not await besuch_beginnen(db, user_id, kurs) and geuebt:
            await db.execute(
                update(TrailRun)
                .where(TrailRun.user_id == user_id, TrailRun.course_id == kurs.id)
                .values(update_date=_als_text(datetime.now(timezone.utc)))
            )
        await db.commit()
    except Exception as error:  # noqa: BLE001 - see above; only the type is logged
        logger.warning("learning visit not recorded: %s", type(error).__name__)
        await db.rollback()


async def verlaeufe_von(db: AsyncSession, user_id: int) -> dict[int, tuple[datetime, datetime]]:
    """Begin and latest change of every course this person has visited.

    Older runs may sit in the trail of another provider, so a course can have more than one."""
    zeilen = await db.execute(
        select(TrailRun.course_id, TrailRun.creation_date, TrailRun.update_date).where(TrailRun.user_id == user_id)
    )
    verlaeufe: dict[int, tuple[datetime, datetime]] = {}
    for course_id, beginn, geaendert in zeilen.all():
        begonnen = _als_zeit(beginn)
        zuletzt = max(begonnen, _als_zeit(geaendert))
        if course_id in verlaeufe:
            begonnen, zuletzt = min(begonnen, verlaeufe[course_id][0]), max(zuletzt, verlaeufe[course_id][1])
        verlaeufe[course_id] = begonnen, zuletzt
    return verlaeufe


async def besuche_von(db: AsyncSession, user_id: int) -> dict[int, datetime]:
    """The courses this person has visited, and since when."""
    return {course_id: begonnen for course_id, (begonnen, _) in (await verlaeufe_von(db, user_id)).items()}


async def besuche_im_anbieter(db: AsyncSession, org_id: int) -> list[tuple[int, int, datetime]]:
    """Person, course and begin of every visit to this provider's courses, whatever trail the run sits in.

    Who may see them is the caller's check."""
    zeilen = await db.execute(
        select(TrailRun.user_id, TrailRun.course_id, TrailRun.creation_date)
        .join(Course, Course.id == TrailRun.course_id)
        .where(Course.org_id == org_id)
    )
    beginne: dict[tuple[int, int], datetime] = {}
    for user_id, course_id, gespeichert in zeilen.all():
        beginn = _als_zeit(gespeichert)
        beginne[(user_id, course_id)] = min(beginn, beginne.get((user_id, course_id), beginn))
    return [(user_id, course_id, beginn) for (user_id, course_id), beginn in sorted(beginne.items())]


async def fremde_besuche(db: AsyncSession, org_id: int) -> dict[int, int]:
    """Per course of this provider how many of its visitors are not members of the provider; none is left out."""
    zeilen = await db.execute(
        select(TrailRun.course_id, func.count(func.distinct(TrailRun.user_id)))
        .join(Course, Course.id == TrailRun.course_id)
        .where(
            Course.org_id == org_id,
            TrailRun.user_id.not_in(select(UserOrganization.user_id).where(UserOrganization.org_id == org_id)),
        )
        .group_by(TrailRun.course_id)
    )
    return {int(course_id): int(zahl) for course_id, zahl in zeilen.all()}
