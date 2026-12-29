from sqlalchemy import func, or_
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession
from src.db.courses.courses import Course, CourseRead
from src.db.courses.chapters import Chapter, LockType
from src.db.courses.activities import ActivityCreate, Activity, ActivityLockType, ActivityRead, ActivityUpdate
from src.db.courses.chapter_activities import ChapterActivity
from src.db.organizations import Organization, OrganizationRead
from src.db.organization_config import OrganizationConfig
from src.db.users import AnonymousUser, PublicUser, User
from src.security.auth import resolve_acting_user_id
from fastapi import HTTPException, Request
from pydantic import BaseModel
from uuid import uuid4
from datetime import datetime

import asyncio
import logging

from src.core.ee_hooks import check_ee_activity_paid_access, has_ee_activity_paid_access
from src.security.rbac import check_resource_access, AccessAction
from src.services.courses.activities.versioning import create_activity_version
from src.services.courses.locks import (
    batch_accessible_restricted_uuids,
    is_locked_for_user,
    is_org_admin,
)

logger = logging.getLogger(__name__)

# Module-level set to hold strong references to background embedding tasks,
# preventing them from being garbage-collected before they complete.
_embedding_tasks: set = set()


####################################################
# CRUD
####################################################


async def create_activity(
    request: Request,
    activity_object: ActivityCreate,
    current_user: PublicUser | AnonymousUser,
    db_session: AsyncSession,
):

    # CHeck if org exists
    statement = select(Chapter).where(Chapter.id == activity_object.chapter_id)
    chapter = (await db_session.execute(statement)).scalars().first()

    if not chapter:
        raise HTTPException(
            status_code=404,
            detail="Chapter not found",
        )

    # RBAC check
    statement = select(Course).where(Course.id == chapter.course_id)
    course = (await db_session.execute(statement)).scalars().first()

    if not course:
        raise HTTPException(
            status_code=404,
            detail="Course not found",
        )

    await check_resource_access(request, db_session, current_user, course.course_uuid, AccessAction.CREATE)

    # Create Activity
    activity = Activity(**activity_object.model_dump())

    activity.activity_uuid = str(f"activity_{uuid4()}")
    activity.creation_date = str(datetime.now())
    activity.update_date = str(datetime.now())
    activity.org_id = chapter.org_id
    activity.course_id = chapter.course_id

    # Flush to get the DB-assigned ID without committing yet
    db_session.add(activity)
    await db_session.flush()

    if activity.id is None:
        raise HTTPException(
            status_code=500,
            detail="Activity creation failed: could not retrieve activity ID",
        )

    # Determine insertion order using MAX to avoid loading all rows
    max_order = (await db_session.execute(
        select(func.max(ChapterActivity.order)).where(
            ChapterActivity.chapter_id == activity_object.chapter_id
        )
    )).scalars().first()
    to_be_used_order = (max_order or 0) + 1

    # Add activity to chapter
    activity_chapter = ChapterActivity(
        chapter_id=activity_object.chapter_id,
        activity_id=activity.id,
        course_id=chapter.course_id,
        org_id=chapter.org_id,
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
        order=to_be_used_order,
    )

    # Single atomic commit for both Activity and ChapterActivity
    db_session.add(activity_chapter)
    await db_session.commit()
    await db_session.refresh(activity)

    return ActivityRead.model_validate(activity)


async def get_activity(
    request: Request,
    activity_uuid: str,
    current_user: PublicUser,
    db_session: AsyncSession,
):
    # Optimize by joining Activity with Course and last modified user in a single query
    statement = (
        select(Activity, Course, User)
        .join(Course)
        .outerjoin(User, Activity.last_modified_by_id == User.id)
        .where(Activity.activity_uuid == activity_uuid)
    )
    result = (await db_session.execute(statement)).first()

    if not result:
        raise HTTPException(
            status_code=404,
            detail="Activity not found",
        )

    activity, course, last_modified_user = result

    # RBAC check
    await check_resource_access(request, db_session, current_user, course.course_uuid, AccessAction.READ)
    await _deny_draft(request, activity, course, current_user, db_session)

    # Paid access check (via EE hook with fallback to True if EE not available)
    has_paid_access = await check_ee_activity_paid_access(
        request=request,
        activity_id=activity.id,
        user=current_user,
        db_session=db_session
    )

    activity_read = ActivityRead.model_validate(activity)
    activity_read.content = activity_read.content if has_paid_access else { "paid_access": False }
    # Include last modified user info
    activity_read.last_modified_by_username = last_modified_user.username if last_modified_user else None

    await _apply_activity_lock(activity_read, activity, course, current_user, db_session)

    return activity_read


class EditorBootstrapCourse(BaseModel):
    course_uuid: str
    name: str
    description: str | None = None
    thumbnail_image: str | None = None
    org_uuid: str
    org_id: int


class EditorBootstrapResponse(BaseModel):
    activity: ActivityRead
    course: EditorBootstrapCourse
    org: OrganizationRead


async def get_editor_bootstrap(
    request: Request,
    activity_uuid: str,
    current_user: PublicUser,
    db_session: AsyncSession,
) -> EditorBootstrapResponse:
    """Single-roundtrip payload for the activity editor.

    Replaces three separate fetches (course meta + activity + org) with one.
    All needed rows are pulled in a single SQL round-trip via joins, including
    OrganizationConfig and the parent Chapter (for lock checks) so the lock
    helper does not need a follow-up query.

    Intentionally not cached — activity content must always reflect the latest
    saved state for collaborators to avoid editing against stale data.
    """
    statement = (
        select(Activity, Course, Organization, OrganizationConfig, User, Chapter)
        .join(Course, Course.id == Activity.course_id)  # type: ignore
        .join(Organization, Organization.id == Course.org_id)  # type: ignore
        .outerjoin(OrganizationConfig, OrganizationConfig.org_id == Organization.id)  # type: ignore
        .outerjoin(User, Activity.last_modified_by_id == User.id)  # type: ignore
        .outerjoin(ChapterActivity, ChapterActivity.activity_id == Activity.id)  # type: ignore
        .outerjoin(Chapter, Chapter.id == ChapterActivity.chapter_id)  # type: ignore
        .where(Activity.activity_uuid == activity_uuid)
    )
    db_result = (await db_session.execute(statement)).first()

    if not db_result:
        raise HTTPException(status_code=404, detail="Activity not found")

    activity, course, org, org_config, last_modified_user, parent_chapter = db_result

    await check_resource_access(
        request, db_session, current_user, course.course_uuid, AccessAction.READ
    )
    await _deny_draft(request, activity, course, current_user, db_session)

    has_paid_access = await check_ee_activity_paid_access(
        request=request,
        activity_id=activity.id,
        user=current_user,
        db_session=db_session,
    )

    activity_read = ActivityRead.model_validate(activity)
    activity_read.content = (
        activity_read.content if has_paid_access else {"paid_access": False}
    )
    activity_read.last_modified_by_username = (
        last_modified_user.username if last_modified_user else None
    )
    await _apply_activity_lock(
        activity_read,
        activity,
        course,
        current_user,
        db_session,
        parent_chapter=parent_chapter,
    )

    # Build org with resolved_features (same shape the existing /orgs/uuid/{uuid}
    # endpoint returns, so the frontend doesn't have to reshape anything).
    from src.services.orgs.orgs import _build_org_read_with_resolved
    org_read = _build_org_read_with_resolved(org, org_config)

    return EditorBootstrapResponse(
        activity=activity_read,
        course=EditorBootstrapCourse(
            course_uuid=course.course_uuid,
            name=course.name,
            description=course.description,
            thumbnail_image=course.thumbnail_image,
            org_uuid=org.org_uuid,
            org_id=org.id or 0,
        ),
        org=org_read,
    )


async def _apply_activity_lock(
    activity_read: ActivityRead,
    activity: Activity,
    course: Course,
    current_user,
    db_session: AsyncSession,
    *,
    parent_chapter: Chapter | None = None,
) -> None:
    """Enforce chapter/activity lock_type on a single-activity read.

    If the activity is locked for the reader, we scrub content/details and set
    ``is_locked=True`` so the client renders a gate instead of an empty page.
    """
    if await _is_activity_locked(
        activity, course, current_user, db_session, parent_chapter=parent_chapter
    ):
        _scrub_locked(activity_read)


def _scrub_locked(activity_read: ActivityRead) -> None:
    activity_read.content = {}
    activity_read.details = None
    activity_read.is_locked = True


async def _is_activity_locked(
    activity: Activity,
    course: Course,
    current_user,
    db_session: AsyncSession,
    *,
    parent_chapter: Chapter | None = None,
) -> bool:
    """Is the activity, or its parent chapter, locked for this reader?

    Admins/maintainers bypass. A usergroup attached at the course level also
    unlocks every restricted chapter/activity inside that course (same
    inheritance rule as the TOC read).
    """
    is_anon = isinstance(current_user, AnonymousUser)
    acting_user_id = resolve_acting_user_id(current_user)
    admin = False if is_anon else await is_org_admin(acting_user_id, course.org_id, db_session)
    if admin:
        return False

    # Caller may have already fetched the parent chapter (e.g. via the editor
    # bootstrap join); only run the extra query when it wasn't supplied.
    if parent_chapter is not None:
        parent_chapter_row = parent_chapter
    else:
        parent_chapter_row = await parent_chapter_of(activity, db_session)

    check_uuids: list[str] = [course.course_uuid]
    if (activity.lock_type or "public") == "restricted":
        check_uuids.append(activity.activity_uuid)
    if parent_chapter_row and (parent_chapter_row.lock_type or "public") == "restricted":
        check_uuids.append(parent_chapter_row.chapter_uuid)

    accessible: set[str] = set()
    if not is_anon:
        accessible = await batch_accessible_restricted_uuids(
            acting_user_id, check_uuids, db_session
        )

    # Course-level usergroup membership unlocks everything below it.
    if course.course_uuid in accessible:
        return False

    chapter_locked = False
    if parent_chapter_row:
        chapter_locked = await is_locked_for_user(
            parent_chapter_row.lock_type,
            parent_chapter_row.chapter_uuid,
            course.org_id,
            current_user,
            db_session,
            accessible_restricted_uuids=accessible,
            is_admin=admin,
        )

    return chapter_locked or await is_locked_for_user(
        activity.lock_type,
        activity.activity_uuid,
        course.org_id,
        current_user,
        db_session,
        accessible_restricted_uuids=accessible,
        is_admin=admin,
    )


async def parent_chapter_of(activity: Activity | ActivityRead, db_session: AsyncSession) -> Chapter | None:
    return (await db_session.execute(
        select(Chapter)
        .join(ChapterActivity, ChapterActivity.chapter_id == Chapter.id)  # type: ignore
        .where(ChapterActivity.activity_id == activity.id)
    )).scalars().first()


async def _is_activity_unpaid(request: Request, activity: Activity, current_user, db_session: AsyncSession) -> bool:
    return has_ee_activity_paid_access() and not await check_ee_activity_paid_access(
        request=request, activity_id=activity.id, user=current_user, db_session=db_session
    )


async def is_activity_withheld(
    request: Request,
    activity: Activity,
    course: Course,
    current_user,
    db_session: AsyncSession,
    *,
    parent_chapter: Chapter | None = None,
) -> bool:
    """The lock and the payment check of ``get_activity`` for the other ways to an activity's content.

    Whoever may update the course is let through: authors manage locked
    activities there, even without belonging to the group they are locked for.
    """
    if not (
        await _is_activity_locked(activity, course, current_user, db_session, parent_chapter=parent_chapter)
        or await _is_activity_unpaid(request, activity, current_user, db_session)
    ):
        return False
    decision = await check_resource_access(
        request, db_session, current_user, course.course_uuid, AccessAction.UPDATE, raise_on_deny=False
    )
    return not decision.allowed


async def _is_draft_withheld(
    request: Request,
    activity: Activity | ActivityRead,
    course: Course | CourseRead,
    current_user,
    db_session: AsyncSession,
) -> bool:
    """Is the activity unpublished and the reader not one who may update its course?"""
    if activity.published:
        return False
    decision = await check_resource_access(
        request, db_session, current_user, course.course_uuid, AccessAction.UPDATE, raise_on_deny=False
    )
    return not decision.allowed


async def _deny_draft(request: Request, activity: Activity, course: Course, current_user, db_session: AsyncSession):
    """404 for a draft, as if it did not exist yet; a lock is shown to the reader instead."""
    if await _is_draft_withheld(request, activity, course, current_user, db_session):
        raise HTTPException(status_code=404, detail="Activity not found")


async def ist_lektion_vorenthalten(
    request: Request,
    activity: Activity | ActivityRead,
    course: Course | CourseRead,
    current_user,
    db_session: AsyncSession,
    *,
    parent_chapter: Chapter | None = None,
) -> bool:
    """Is the lesson withheld from this reader, or a draft of a course they may not update?"""
    return (
        await is_activity_withheld(
            request, activity, course, current_user, db_session, parent_chapter=parent_chapter
        )
        or await _is_draft_withheld(request, activity, course, current_user, db_session)
    )


async def verlange_lektion(
    request: Request,
    activity: Activity | ActivityRead,
    course: Course | CourseRead,
    current_user,
    db_session: AsyncSession,
    *,
    parent_chapter: Chapter | None = None,
) -> None:
    """403 where ``ist_lektion_vorenthalten``. Only a lock is called one."""
    if not await ist_lektion_vorenthalten(
        request, activity, course, current_user, db_session, parent_chapter=parent_chapter
    ):
        return
    locked = await _is_activity_locked(
        activity, course, current_user, db_session, parent_chapter=parent_chapter
    )
    raise HTTPException(
        status_code=403, detail="This lesson is locked" if locked else "This lesson is not available"
    )


async def withheld_activity_ids(
    request: Request,
    course: Course,
    current_user,
    db_session: AsyncSession,
) -> set[int]:
    """The activities of a course that ``is_activity_withheld`` keeps from this reader."""
    statement = select(Activity).where(Activity.course_id == course.id)
    if not has_ee_activity_paid_access():  # then only a lock can withhold one
        in_locked_chapter = (
            select(ChapterActivity.activity_id)
            .join(Chapter, Chapter.id == ChapterActivity.chapter_id)  # type: ignore
            .where(Chapter.lock_type != LockType.PUBLIC)
        )
        statement = statement.where(
            or_(Activity.lock_type != ActivityLockType.PUBLIC, Activity.id.in_(in_locked_chapter))  # type: ignore
        )
    candidates = (await db_session.execute(statement)).scalars().all()
    return {
        activity.id for activity in candidates
        if await is_activity_withheld(request, activity, course, current_user, db_session)
    }


async def readable_and_withheld_activity_ids(
    request: Request,
    course: Course,
    current_user,
    db_session: AsyncSession,
) -> tuple[set[int], set[int]]:
    """``readable_activity_ids`` and ``withheld_activity_ids`` of a course."""
    withheld = await withheld_activity_ids(request, course, current_user, db_session)

    async def may(action: AccessAction) -> bool:
        return (await check_resource_access(
            request, db_session, current_user, course.course_uuid, action, raise_on_deny=False
        )).allowed

    if not await may(AccessAction.READ):
        return set(), withheld
    statement = select(Activity.id).where(Activity.course_id == course.id)
    if not await may(AccessAction.UPDATE):
        statement = statement.where(Activity.published == True)  # noqa: E712
    activity_ids = set((await db_session.execute(statement)).scalars().all())
    return activity_ids - withheld, withheld


async def readable_activity_ids(
    request: Request,
    course: Course,
    current_user,
    db_session: AsyncSession,
) -> set[int]:
    """The activities of a course whose content may be handed to this reader, e.g. as search results.

    None without READ on the course. Drafts only for those who may update it.
    """
    readable, _ = await readable_and_withheld_activity_ids(request, course, current_user, db_session)
    return readable


async def get_activityby_id(
    request: Request,
    activity_id: int,
    current_user: PublicUser,
    db_session: AsyncSession,
):
    # Optimize by joining Activity with Course in a single query
    statement = (
        select(Activity, Course)
        .join(Course)
        .where(Activity.id == activity_id)
    )
    result = (await db_session.execute(statement)).first()

    if not result:
        raise HTTPException(
            status_code=404,
            detail="Activity not found",
        )

    activity, course = result

    # RBAC check
    await check_resource_access(request, db_session, current_user, course.course_uuid, AccessAction.READ)
    await _deny_draft(request, activity, course, current_user, db_session)

    activity_read = ActivityRead.model_validate(activity)
    if await is_activity_withheld(request, activity, course, current_user, db_session):
        _scrub_locked(activity_read)
    return activity_read


async def update_activity(
    request: Request,
    activity_object: ActivityUpdate,
    activity_uuid: str,
    current_user: PublicUser | AnonymousUser,
    db_session: AsyncSession,
):
    statement = select(Activity).where(Activity.activity_uuid == activity_uuid)
    activity = (await db_session.execute(statement)).scalars().first()

    if not activity:
        raise HTTPException(
            status_code=404,
            detail="Activity not found",
        )

    # RBAC check
    statement = select(Course).where(Course.id == activity.course_id)
    course = (await db_session.execute(statement)).scalars().first()

    if not course:
        raise HTTPException(
            status_code=404,
            detail="Course not found",
        )

    await check_resource_access(request, db_session, current_user, course.course_uuid, AccessAction.UPDATE)

    # Update only the fields that were explicitly set (not default values)
    # Using model_dump(exclude_unset=True) to get only the fields that were passed in
    update_data = activity_object.model_dump(exclude_unset=True)

    # Create a version snapshot before updating content
    # This preserves the current state for version history.
    # resolve_acting_user_id unwraps APITokenUser → the creating human's id,
    # because current_user.id on a token is 0 (the token id, not a user id)
    # and created_by_id is an FK to user.id — writing 0 triggers a FK
    # violation and the whole update 500s.
    if 'content' in update_data and activity.content:
        user_id = resolve_acting_user_id(current_user)
        await create_activity_version(activity, user_id, db_session)
        # Increment version number
        activity.current_version = (activity.current_version or 1) + 1
        # Track who made the change
        activity.last_modified_by_id = user_id

    if 'content' in update_data and isinstance(update_data['content'], str):
        logger.warning("[Activity Update] Content is STRING not dict for %s", activity_uuid)

    for field, value in update_data.items():
        setattr(activity, field, value)

    # Update the update_date timestamp
    activity.update_date = str(datetime.now())

    # Mark content as modified if it was updated (important for JSON fields)
    if 'content' in update_data:
        from sqlalchemy.orm.attributes import flag_modified
        flag_modified(activity, "content")

    db_session.add(activity)
    await db_session.commit()
    await db_session.refresh(activity)

    # Trigger background re-indexing for RAG when content changes
    if 'content' in update_data:
        task = asyncio.create_task(_trigger_course_embedding(activity.course_id, activity.org_id))
        _embedding_tasks.add(task)
        task.add_done_callback(_embedding_tasks.discard)
        task.add_done_callback(
            lambda t: logger.error("Embedding task failed: %s", t.exception()) if t.exception() else None
        )

    activity = ActivityRead.model_validate(activity)

    return activity


async def _trigger_course_embedding(course_id: int, org_id: int) -> None:
    """Background task to re-index course embeddings after content update."""
    from src.core.learning_mode import is_local_learning_mode_enabled

    if is_local_learning_mode_enabled():
        return

    try:
        from src.core.events.database import get_db_session
        from src.services.ai.rag.embedding_service import embed_course_content

        async for session in get_db_session():
            course = (await session.execute(select(Course).where(Course.id == course_id))).scalars().first()
            if not course:
                logger.warning("Skipping embedding for deleted course %d", course_id)
                return
            await embed_course_content(course_id, org_id, session)
    except Exception as e:
        logger.warning("Background embedding update failed (non-critical): %s", e)


async def delete_activity(
    request: Request,
    activity_uuid: str,
    current_user: PublicUser | AnonymousUser,
    db_session: AsyncSession,
):
    statement = select(Activity).where(Activity.activity_uuid == activity_uuid)
    activity = (await db_session.execute(statement)).scalars().first()

    if not activity:
        raise HTTPException(
            status_code=404,
            detail="Activity not found",
        )

    # RBAC check
    statement = select(Course).where(Course.id == activity.course_id)
    course = (await db_session.execute(statement)).scalars().first()

    if not course:
        raise HTTPException(
            status_code=404,
            detail="Course not found",
        )

    await check_resource_access(request, db_session, current_user, course.course_uuid, AccessAction.DELETE)

    # Clean up content files from storage
    from src.db.organizations import Organization
    org_statement = select(Organization).where(Organization.id == course.org_id)
    org = (await db_session.execute(org_statement)).scalars().first()
    if org:
        from src.services.courses.transfer.storage_utils import delete_storage_directory
        content_path = f"content/orgs/{org.org_uuid}/courses/{course.course_uuid}/activities/{activity_uuid}"
        delete_storage_directory(content_path)

    # Delete activity from chapter
    statement = select(ChapterActivity).where(
        ChapterActivity.activity_id == activity.id
    )
    activity_chapter = (await db_session.execute(statement)).scalars().first()

    if not activity_chapter:
        raise HTTPException(
            status_code=404,
            detail="Activity not found in chapter",
        )

    await db_session.delete(activity_chapter)
    await db_session.delete(activity)
    await db_session.commit()

    return {"detail": "Activity deleted"}


####################################################
# Misc
####################################################


async def get_activities(
    request: Request,
    coursechapter_id: int,
    current_user: PublicUser | AnonymousUser,
    db_session: AsyncSession,
) -> list[ActivityRead]:
    # Single query joining Activity, Chapter, and Course to avoid 3 sequential queries
    statement = (
        select(Activity, Chapter, Course)
        .join(ChapterActivity, Activity.id == ChapterActivity.activity_id)
        .join(Chapter, ChapterActivity.chapter_id == Chapter.id)
        .join(Course, Chapter.course_id == Course.id)
        .where(
            ChapterActivity.chapter_id == coursechapter_id,
            Activity.published == True,
        )
    )
    results = (await db_session.execute(statement)).all()

    if not results:
        raise HTTPException(
            status_code=404,
            detail="No published activities found",
        )

    _, chapter, course = results[0]
    await check_resource_access(request, db_session, current_user, course.course_uuid, AccessAction.READ)

    activities = []
    for activity, _, _ in results:
        activity_read = ActivityRead.model_validate(activity)
        if await is_activity_withheld(
            request, activity, course, current_user, db_session, parent_chapter=chapter
        ):
            _scrub_locked(activity_read)
        activities.append(activity_read)
    return activities
