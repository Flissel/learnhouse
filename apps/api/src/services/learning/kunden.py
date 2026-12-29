"""Customers of the learning platform: one usergroup per customer in the one organisation.

LearnHouse OSS serves a single organisation (separate organisations per customer are an
Enterprise feature), so a customer is a usergroup: its courses are private, restricted
(„bestimmte“) and linked to the group, which makes them visible to the group's members only,
and its invite code puts whoever signs up with it straight into the group.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.courses.courses import Course
from src.db.usergroup_resources import UserGroupResource
from src.db.usergroup_user import UserGroupUser
from src.db.usergroups import UserGroup, UserGroupCreate
from src.db.users import PublicUser
from src.security.org_auth import require_org_membership
from src.security.rbac import AccessAction, check_resource_access, forget_access_answers
from src.services.learning.austritt import anbieter_sperren
from src.services.learning.sichtbarkeit import SICHT_BESTIMMTE, sicht_setzen
from src.services.orgs.invites import create_invite_code
from src.services.users.usergroups import create_usergroup, rbac_check

DESCRIPTION_PREFIX = "Kunde: "


class CustomerCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, Field(min_length=2, max_length=100)]
    course_ids: Annotated[list[str], Field(min_length=1, max_length=50)]


class CustomerRead(BaseModel):
    usergroup_uuid: str
    name: str
    courses: list[str]
    members: int
    invite_code: str | None = None
    signup_path: str | None = None


async def create_customer(
    request: Request,
    db_session: AsyncSession,
    owner: PublicUser,
    org_id: int,
    name: str,
    courses: list[Course],
) -> CustomerRead:
    """Who may do this is the caller's check; it is repeated here once the provider is locked."""
    kurse = {c.course_uuid: c.id for c in courses}

    async def beschraenken() -> None:
        # Provider, visibility, course: the order of ``sichtbarkeit_aendern``.
        await anbieter_sperren(db_session, org_id)
        forget_access_answers(request)
        await require_org_membership(owner.id, org_id, db_session)
        await rbac_check(request, "usergroup_X", owner, "create", db_session, org_id=org_id)
        for uuid in kurse:
            await check_resource_access(request, db_session, owner, uuid, AccessAction.UPDATE)
        for uuid in sorted(kurse):
            await sicht_setzen(db_session, kurse[uuid], SICHT_BESTIMMTE, owner.id)
        gesperrt = await db_session.execute(
            select(Course).where(Course.id.in_(kurse.values())).order_by(Course.id)
            .with_for_update().execution_options(populate_existing=True)
        )
        for course in gesperrt.scalars():
            course.public = False

    # Linked, restricted and private, all in the commit of the group: only the customer's members see
    # the courses (admins always do). Without the group, every member of the provider would.
    try:
        group = await create_usergroup(
            request, db_session, owner,
            UserGroupCreate(name=name, description=DESCRIPTION_PREFIX + name, org_id=org_id),
            resource_uuids=list(kurse),
            before_writing=beschraenken,
        )
    except Exception:
        await db_session.rollback()
        raise
    invite = await create_invite_code(request, org_id, owner, db_session, group.id)
    code = invite["invite_code"]
    return CustomerRead(
        usergroup_uuid=group.usergroup_uuid,
        name=group.name,
        courses=list(kurse),
        members=0,
        invite_code=code,
        signup_path=f"/signup?inviteCode={code}",
    )


async def list_customers(db_session: AsyncSession, org_id: int) -> list[CustomerRead]:
    groups = (
        await db_session.execute(
            select(UserGroup)
            .where(UserGroup.org_id == org_id, UserGroup.description.startswith(DESCRIPTION_PREFIX))
            .order_by(UserGroup.id)
        )
    ).scalars().all()
    customers = []
    for group in groups:
        courses = (
            await db_session.execute(
                select(UserGroupResource.resource_uuid).where(UserGroupResource.usergroup_id == group.id)
            )
        ).scalars().all()
        members = (
            await db_session.execute(
                select(func.count()).select_from(UserGroupUser).where(UserGroupUser.usergroup_id == group.id)
            )
        ).scalar_one()
        customers.append(CustomerRead(
            usergroup_uuid=group.usergroup_uuid, name=group.name,
            courses=[c for c in courses if c.startswith("course_")], members=int(members),
        ))
    return customers
