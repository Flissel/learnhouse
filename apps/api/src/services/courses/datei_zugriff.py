"""Who may fetch the files of a lesson (videos, documents, media blocks, exercise databases) or chat about it.

Files that belong to the course itself (its thumbnail) are not checked here; they are open to all."""

from fastapi import HTTPException, Request
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.db.courses.activities import Activity
from src.db.courses.courses import Course
from src.db.users import AnonymousUser, APITokenUser, PublicUser
from src.security.org_auth import is_org_member
from src.security.rbac import AccessAction, AccessContext, check_resource_access
from src.services.courses.activities.activities import (
    ist_lektion_vorenthalten,
    parent_chapter_of,
    verlange_lektion,
)
from src.services.learning.sichtbarkeit import fuer_alle_lesbar

# Cache-Control for files. Only what everyone may fetch may be kept by a shared cache: it would go
# on serving the file to others, and after an access was withdrawn.
CACHE_OEFFENTLICH = "public, max-age=86400"
CACHE_PRIVAT = "private, max-age=86400"


async def verlange_kursdatei_zugriff(
    request: Request,
    db_session: AsyncSession,
    current_user: PublicUser | AnonymousUser | APITokenUser,
    course: Course,
    activity: Activity | None,
) -> str:
    """Raise 401/403 unless the caller may fetch the files of this lesson of the course.

    Returns the Cache-Control value for them: public only if someone who is not signed in
    would be let through as well.

    ``activity`` is None when the path names no lesson of the course; that is refused.
    Everyone needs READ on the course: without signing in that is a public, published one, for an
    API token one of its own org and the right to read courses. A person must also still belong to
    the org, unless the course is public or open to all ("alle"): group and author entries outlive
    a membership.
    """
    is_anonymous = isinstance(current_user, AnonymousUser)
    decision = await check_resource_access(
        request, db_session, current_user, course.course_uuid, AccessAction.READ,
        context=AccessContext.DASHBOARD, raise_on_deny=False,
    )
    if not decision.allowed:
        if is_anonymous:
            raise HTTPException(status_code=401, detail="Authentication required")
        raise HTTPException(status_code=403, detail=decision.reason)

    # Before every shortcut below: a public course may contain locked lessons too.
    if activity is None:
        raise HTTPException(status_code=403, detail="Access denied")
    # Without signing in, the course check needs just these flags; the lock and the payment follow below.
    offen = course.public and course.published and activity.published
    kapitel = await parent_chapter_of(activity, db_session) if offen else None
    await verlange_lektion(request, activity, course, current_user, db_session, parent_chapter=kapitel)

    if not (
        is_anonymous
        or isinstance(current_user, APITokenUser)
        or course.public
        or await is_org_member(current_user.id, course.org_id, db_session)
        or await fuer_alle_lesbar(db_session, course.course_uuid, current_user.id)
    ):
        raise HTTPException(status_code=403, detail="Access denied")

    if offen and not is_anonymous:
        offen = not await ist_lektion_vorenthalten(
            request, activity, course, AnonymousUser(), db_session, parent_chapter=kapitel
        )
    return CACHE_OEFFENTLICH if offen else CACHE_PRIVAT


async def verlange_zugriff_auf_pfad(
    request: Request,
    db_session: AsyncSession,
    current_user: PublicUser | AnonymousUser | APITokenUser,
    course_uuid: str,
    activity_uuid: str,
) -> str:
    """``verlange_kursdatei_zugriff`` for a path ``.../courses/{course}/activities/{activity}/...``."""
    course = (await db_session.execute(
        select(Course).where(Course.course_uuid == course_uuid)
    )).scalars().first()
    if not course:
        raise HTTPException(status_code=403, detail="Access denied")
    activity = (await db_session.execute(
        select(Activity).where(Activity.activity_uuid == activity_uuid, Activity.course_id == course.id)
    )).scalars().first()
    return await verlange_kursdatei_zugriff(request, db_session, current_user, course, activity)
