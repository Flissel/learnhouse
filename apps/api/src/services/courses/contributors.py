from datetime import datetime
from fastapi import HTTPException, Request
from sqlmodel import select, and_
from sqlmodel.ext.asyncio.session import AsyncSession
from src.db.users import PublicUser, AnonymousUser, APITokenUser, User, UserRead, UserReadPublic
from src.db.courses.courses import Course
from src.db.resource_authors import ResourceAuthor, ResourceAuthorshipEnum, ResourceAuthorshipStatusEnum
from src.security.auth import resolve_acting_user_id
from src.security.org_auth import require_org_role_permission
from src.services.security.rate_limiting import enforce_batch_size_limit
from src.security.rbac import (
    AccessAction,
    authorization_verify_if_user_is_anon,
    check_resource_access,
    deny_if_only_open_to_all,
)
from src.services.learning.austritt import anbieter_sperren
from src.services.learning.kursleitung import (
    LEITUNGSARTEN,
    darf_leitung_vergeben,
    eintrag_beenden,
    fruehere_ersteller,
    leitet,
    leitung_vermerken,
    leitungsart,
    mitglieder_unter,
)
from src.services.webhooks.dispatch import dispatch_webhooks
from typing import List


async def _decides_about_leads(
    course: Course,
    current_user: PublicUser | AnonymousUser | APITokenUser,
    db_session: AsyncSession,
) -> bool:
    """
    How far someone with UPDATE access to the course may manage its contributors

    True: everyone, including course leads (superadmins and admins of the organization).
    False: contributors only (course leads, and roles that may update every course).
    Raises 403 for those whose UPDATE access rests on a mere contributor entry, or is gone.

    Call with the organization locked: this asks again, whatever the access check found before it.
    """
    acting_user_id = resolve_acting_user_id(current_user)
    if await darf_leitung_vergeben(db_session, acting_user_id, course.org_id):
        return True
    if isinstance(current_user, APITokenUser):
        return False  # its own rights let it in, not a membership
    if not await leitet(db_session, acting_user_id, course.course_uuid):
        # The "own" rights of a role do not count: they treat a contributor like an owner.
        await require_org_role_permission(
            acting_user_id, course.org_id, db_session, "courses", "action_update"
        )
    return False


async def _entries_by_user(
    db_session: AsyncSession, course_uuid: str, user_ids: List[int]
) -> dict[int, List[ResourceAuthor]]:
    """
    All entries of these users at the course; nothing in the database limits a user to one
    """
    entries: dict[int, List[ResourceAuthor]] = {}
    if user_ids:
        rows = (await db_session.execute(
            select(ResourceAuthor)
            .where(and_(ResourceAuthor.resource_uuid == course_uuid, ResourceAuthor.user_id.in_(user_ids)))
            .order_by(ResourceAuthor.id)
        )).scalars().all()
        for row in rows:
            entries.setdefault(row.user_id, []).append(row)
    return entries


def _lead_among(entries: List[ResourceAuthor]) -> str | None:
    return next(filter(None, map(leitungsart, entries)), None)


async def apply_course_contributor(
    request: Request,
    course_uuid: str,
    current_user: PublicUser | AnonymousUser | APITokenUser,
    db_session: AsyncSession,
):
    """
    Apply to become a course contributor

    SECURITY NOTES:
    - Any authenticated user can apply to become a contributor
    - Applications are created with PENDING status
    - Only course owners (CREATOR, MAINTAINER) or admins can approve applications
    """
    acting_user_id = resolve_acting_user_id(current_user)

    # Verify user is not anonymous
    await authorization_verify_if_user_is_anon(acting_user_id)

    # Check if course exists
    statement = select(Course).where(Course.course_uuid == course_uuid)
    course = (await db_session.execute(statement)).scalars().first()

    if not course:
        raise HTTPException(
            status_code=404,
            detail="Course not found",
        )

    # Check if user already has any authorship role for this course
    existing_authorship = (await db_session.execute(
        select(ResourceAuthor).where(
            and_(
                ResourceAuthor.resource_uuid == course_uuid,
                ResourceAuthor.user_id == acting_user_id
            )
        )
    )).scalars().first()

    if existing_authorship:
        raise HTTPException(
            status_code=400,
            detail="You already have an authorship role for this course",
        )

    # Create pending contributor application
    resource_author = ResourceAuthor(
        resource_uuid=course_uuid,
        user_id=acting_user_id,
        authorship=ResourceAuthorshipEnum.CONTRIBUTOR,
        authorship_status=ResourceAuthorshipStatusEnum.PENDING,
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
    )

    db_session.add(resource_author)
    await db_session.commit()
    await db_session.refresh(resource_author)

    return {
        "detail": "Contributor application submitted successfully",
        "status": "pending"
    }

async def update_course_contributor(
    request: Request,
    course_uuid: str,
    contributor_user_id: int,
    authorship: ResourceAuthorshipEnum,
    authorship_status: ResourceAuthorshipStatusEnum,
    current_user: PublicUser | AnonymousUser | APITokenUser,
    db_session: AsyncSession,
):
    """
    Update a course contributor's role and status

    SECURITY NOTES:
    - Only course owners (CREATOR, MAINTAINER) or admins can update contributors
    - Only admins can make someone a course owner or change one, and only members can become one
    - Others can activate members of the organization only
    - Cannot modify the role of the course creator
    - Requires strict course ownership checks
    """
    # Verify user is not anonymous
    await authorization_verify_if_user_is_anon(resolve_acting_user_id(current_user))

    # SECURITY: Require course ownership or admin role for updating contributors
    await check_resource_access(request, db_session, current_user, course_uuid, AccessAction.UPDATE)

    # Check if course exists
    statement = select(Course).where(Course.course_uuid == course_uuid)
    course = (await db_session.execute(statement)).scalars().first()

    if not course:
        raise HTTPException(
            status_code=404,
            detail="Course not found",
        )

    # Until the commit nobody else changes who is a member, so nobody leaves or becomes a lead meanwhile
    await anbieter_sperren(db_session, course.org_id)
    decides_about_leads = await _decides_about_leads(course, current_user, db_session)

    # Check if the contributor exists for this course
    entries = (await _entries_by_user(db_session, course_uuid, [contributor_user_id])).get(contributor_user_id)

    if not entries:
        raise HTTPException(
            status_code=404,
            detail="Contributor not found for this course",
        )

    # SECURITY: Don't allow changing the role of the creator
    if any(entry.authorship == ResourceAuthorshipEnum.CREATOR for entry in entries):
        raise HTTPException(
            status_code=400,
            detail="Cannot modify the role of the course creator",
        )

    # SECURITY: The course lead is given and taken by admins only, whatever the status
    concerns_lead = authorship in LEITUNGSARTEN or any(entry.authorship in LEITUNGSARTEN for entry in entries)
    if concerns_lead and not decides_about_leads:
        raise HTTPException(
            status_code=403,
            detail="Only admins of the organization can change who maintains a course",
        )

    # SECURITY: Nobody outside the organization becomes a lead, or a contributor unless an admin says so
    if (
        authorship_status == ResourceAuthorshipStatusEnum.ACTIVE
        and (authorship in LEITUNGSARTEN or not decides_about_leads)
        and not await mitglieder_unter(db_session, course.org_id, [contributor_user_id])
    ):
        raise HTTPException(
            status_code=403,
            detail="This user is not a member of the organization",
        )

    # Update the contributor's role and status
    lead_before = _lead_among(entries)
    for entry in entries:
        entry.authorship = authorship
        entry.authorship_status = authorship_status
        entry.update_date = str(datetime.now())
        db_session.add(entry)
    leitung_vermerken(
        db_session, course.id, contributor_user_id, lead_before, _lead_among(entries),
        resolve_acting_user_id(current_user),
    )

    await db_session.commit()

    return {
        "detail": "Contributor updated successfully",
        "status": "success"
    }

async def get_course_contributors(
    request: Request,
    course_uuid: str,
    current_user: PublicUser | AnonymousUser | APITokenUser,
    db_session: AsyncSession,
) -> List[dict]:
    """
    Get all contributors for a course with their user information

    SECURITY NOTES:
    - Requires read access to the course
    - Contributors are visible to course readers, unless the course is merely open to all ("alle")
    - Email and other account data only for those who may update the course
    """
    # Check if course exists
    statement = select(Course).where(Course.course_uuid == course_uuid)
    course = (await db_session.execute(statement)).scalars().first()

    if not course:
        raise HTTPException(
            status_code=404,
            detail="Course not found",
        )

    # SECURITY: Require read access to the course. Account data (email etc.) is only
    # for those who may update the course; other readers get the public profile.
    deny_if_only_open_to_all(
        await check_resource_access(request, db_session, current_user, course_uuid, AccessAction.READ)
    )
    may_update = (await check_resource_access(
        request, db_session, current_user, course_uuid, AccessAction.UPDATE, raise_on_deny=False
    )).allowed
    user_model = UserRead if may_update else UserReadPublic

    # Get all contributors for this course with user information
    statement = (
        select(ResourceAuthor, User)
        .join(User)  # SQLModel will automatically join on foreign key
        .where(ResourceAuthor.resource_uuid == course_uuid)
    )
    results = (await db_session.execute(statement)).all()

    return [
        {
            "user_id": contributor.user_id,
            "authorship": contributor.authorship,
            "authorship_status": contributor.authorship_status,
            "creation_date": contributor.creation_date,
            "update_date": contributor.update_date,
            "user": user_model.model_validate(user).model_dump()
        }
        for contributor, user in results
    ]

async def add_bulk_course_contributors(
    request: Request,
    course_uuid: str,
    usernames: List[str],
    current_user: PublicUser | AnonymousUser | APITokenUser,
    db_session: AsyncSession,
):
    """
    Add multiple contributors to a course by their usernames

    SECURITY NOTES:
    - Only course owners (CREATOR, MAINTAINER) or admins can add contributors
    - Only admins can add someone who is not a member of the organization
    - Requires strict course ownership checks
    - Cannot add contributors to courses the user doesn't own
    """
    # Verify user is not anonymous
    await authorization_verify_if_user_is_anon(resolve_acting_user_id(current_user))

    # SECURITY: Require course ownership or admin role for adding contributors
    await check_resource_access(request, db_session, current_user, course_uuid, AccessAction.UPDATE)

    enforce_batch_size_limit(len(usernames), "contributors")

    # Check if course exists
    statement = select(Course).where(Course.course_uuid == course_uuid)
    course = (await db_session.execute(statement)).scalars().first()

    if not course:
        raise HTTPException(
            status_code=404,
            detail="Course not found",
        )

    # Until the commit nobody else changes who is a member, so nobody leaves or becomes a lead meanwhile
    await anbieter_sperren(db_session, course.org_id)
    decides_about_leads = await _decides_about_leads(course, current_user, db_session)

    # Process results
    results = {
        "successful": [],
        "failed": []
    }

    current_time = str(datetime.now())

    # Batch fetch all users and existing authorships to avoid N+1 queries
    found_users = (await db_session.execute(
        select(User).where(User.username.in_(usernames))
    )).scalars().all()
    user_map = {u.username: u for u in found_users if u.id is not None}

    found_user_ids = [u.id for u in user_map.values()]
    authorship_map = await _entries_by_user(db_session, course_uuid, found_user_ids)

    member_ids = (
        None if decides_about_leads
        else await mitglieder_unter(db_session, course.org_id, found_user_ids)
    )

    for username in dict.fromkeys(usernames):  # each name once
        user = user_map.get(username)

        if not user:
            results["failed"].append({
                "username": username,
                "reason": "User not found or invalid"
            })
            continue

        if user.id in authorship_map:
            results["failed"].append({
                "username": username,
                "reason": "User already has an authorship role for this course"
            })
            continue

        # SECURITY: Only admins may bring in someone from outside the organization
        if member_ids is not None and user.id not in member_ids:
            results["failed"].append({
                "username": username,
                "reason": "User is not a member of the organization"
            })
            continue

        # Create contributor (add to session, commit after the loop)
        resource_author = ResourceAuthor(
            resource_uuid=course_uuid,
            user_id=user.id,
            authorship=ResourceAuthorshipEnum.CONTRIBUTOR,
            authorship_status=ResourceAuthorshipStatusEnum.PENDING,
            creation_date=current_time,
            update_date=current_time,
        )

        db_session.add(resource_author)

        results["successful"].append({
            "username": username,
            "user_id": user.id
        })

    # Single commit for all staged additions; surface DB errors via failed list
    if results["successful"]:
        try:
            await db_session.commit()
        except Exception as db_err:
            await db_session.rollback()
            for item in list(results["successful"]):
                results["failed"].append({"username": item["username"], "reason": f"Database error: {db_err}"})
            results["successful"] = []

    if results["successful"]:
        await dispatch_webhooks(
            event_name="course_contributor_added",
            org_id=course.org_id,
            data={
                "course_uuid": course_uuid,
                "contributors": results["successful"],
            },
        )

    return results

async def remove_bulk_course_contributors(
    request: Request,
    course_uuid: str,
    usernames: List[str],
    current_user: PublicUser | AnonymousUser | APITokenUser,
    db_session: AsyncSession,
):
    """
    Remove multiple contributors from a course by their usernames

    SECURITY NOTES:
    - Only course owners (CREATOR, MAINTAINER) or admins can remove contributors
    - Only admins can remove a maintainer
    - Requires strict course ownership checks
    - Cannot remove contributors from courses the user doesn't own
    - Cannot remove the course creator
    """
    # Verify user is not anonymous
    await authorization_verify_if_user_is_anon(resolve_acting_user_id(current_user))

    # SECURITY: Require course ownership or admin role for removing contributors
    await check_resource_access(request, db_session, current_user, course_uuid, AccessAction.UPDATE)

    enforce_batch_size_limit(len(usernames), "contributors")

    # Check if course exists
    statement = select(Course).where(Course.course_uuid == course_uuid)
    course = (await db_session.execute(statement)).scalars().first()

    if not course:
        raise HTTPException(
            status_code=404,
            detail="Course not found",
        )

    # Until the commit nobody else changes who is a member, so nobody leaves or becomes a lead meanwhile
    await anbieter_sperren(db_session, course.org_id)
    decides_about_leads = await _decides_about_leads(course, current_user, db_session)

    # Process results
    results = {
        "successful": [],
        "failed": []
    }

    # Batch fetch all users and existing authorships to avoid N+1 queries
    found_users = (await db_session.execute(
        select(User).where(User.username.in_(usernames))
    )).scalars().all()
    user_map = {u.username: u for u in found_users if u.id is not None}

    found_user_ids = [u.id for u in user_map.values()]
    authorship_map = await _entries_by_user(db_session, course_uuid, found_user_ids)
    former_creators = await fruehere_ersteller(db_session, course.id, found_user_ids)

    for username in dict.fromkeys(usernames):  # each name once
        user = user_map.get(username)

        if not user:
            results["failed"].append({
                "username": username,
                "reason": "User not found or invalid"
            })
            continue

        entries = authorship_map.get(user.id)

        if not entries:
            results["failed"].append({
                "username": username,
                "reason": "User is not a contributor for this course"
            })
            continue

        # SECURITY: Don't allow removing the creator
        if any(entry.authorship == ResourceAuthorshipEnum.CREATOR for entry in entries):
            results["failed"].append({
                "username": username,
                "reason": "Cannot remove the course creator"
            })
            continue

        # SECURITY: The course lead is taken by admins only
        if not decides_about_leads and any(entry.authorship in LEITUNGSARTEN for entry in entries):
            results["failed"].append({
                "username": username,
                "reason": "Only admins of the organization can remove a maintainer"
            })
            continue

        # Mark for removal (commit after the loop)
        lead_before = _lead_among(entries)
        for entry in entries:
            await eintrag_beenden(db_session, entry, user.id in former_creators)
        leitung_vermerken(
            db_session, course.id, user.id, lead_before, None, resolve_acting_user_id(current_user)
        )

        results["successful"].append({
            "username": username,
            "user_id": user.id
        })

    # Single commit for all staged removals; surface DB errors via failed list
    if results["successful"]:
        try:
            await db_session.commit()
        except Exception as db_err:
            await db_session.rollback()
            for item in list(results["successful"]):
                results["failed"].append({"username": item["username"], "reason": f"Database error: {db_err}"})
            results["successful"] = []

    if results["successful"]:
        await dispatch_webhooks(
            event_name="course_contributor_removed",
            org_id=course.org_id,
            data={
                "course_uuid": course_uuid,
                "contributors": results["successful"],
            },
        )

    return results
