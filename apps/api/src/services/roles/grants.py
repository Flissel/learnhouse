"""Whom a person may act on, beyond the right to change members at all: their roles, and their accounts."""

from collections.abc import Sequence

from fastapi import HTTPException
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.db.roles import Role
from src.db.user_organizations import UserOrganization
from src.db.users import APITokenUser
from src.security.org_auth import enforce_org_mfa, get_user_org_role
from src.security.rbac.constants import ADMIN_ROLE_ID, MAINTAINER_ROLE_ID
from src.security.superadmin import is_user_superadmin
from src.services.demo.guards import demo_org_ids
from src.services.learning.austritt import links_entwerten
from src.services.learning.kursleitung import darf_leitung_vergeben, leitende_unter
from src.services.learning.verwaltung import _rang


def first_exceeding(rights, own, *, by_admin: bool = False) -> tuple[str, str] | None:
    """
    The first (resource, action) that ``rights`` grants and ``own`` does not; None if there is none

    A value counts as it does when permissions are checked: whatever is truthy grants, 1 and "true" too.
    ``by_admin``: resources that ``own`` does not name are passed over, an admin's stored role may be
    older than them.
    """
    own = own if isinstance(own, dict) else {}
    for resource, permissions in (rights or {}).items():
        if not isinstance(permissions, dict) or (by_admin and resource not in own):
            continue
        held = own.get(resource)
        for action, value in permissions.items():
            if value and not (isinstance(held, dict) and held.get(action)):
                return resource, action
    return None


def _covers(own: Role | None, role: Role) -> bool:
    """Whether ``own`` reaches at least as far as ``role``, below admin.

    Maintainers cover the built-in roles, whatever rights are stored for them."""
    if own is not None and own.id == MAINTAINER_ROLE_ID and role.org_id is None:
        return True
    return first_exceeding(role.rights, own.rights if own else None) is None


async def require_may_assign_role(
    db_session: AsyncSession, acting_user_id: int, org_id: int, role: Role, current_role_id: int | None
) -> None:
    """
    403 unless this user may move a member from ``current_role_id`` (None: not a member yet) to ``role``

    - A role made by another organization is assigned by nobody
    - Superadmins and admins of the organization assign every other role
    - Nobody else gives or takes the admin role, or gives a role with more rights than their own
    """
    if role.org_id is not None and role.org_id != org_id:
        raise HTTPException(status_code=403, detail="Role does not belong to this organization")
    if await darf_leitung_vergeben(db_session, acting_user_id, org_id):
        return
    if ADMIN_ROLE_ID in (role.id, current_role_id):
        raise HTTPException(
            status_code=403, detail="Only admins of the organization can give or take the admin role"
        )
    if not _covers(await get_user_org_role(acting_user_id, org_id, db_session), role):
        raise HTTPException(status_code=403, detail="You cannot assign a role with more rights than your own")


async def require_creator_may(
    db_session: AsyncSession, token_user: APITokenUser, resource: str, action: str, *, maintainers: bool = False
) -> None:
    """
    403 unless whoever made the API token may do this in its organization now, as if signed in

    Superadmins and admins of the organization may, others by the rights of their role. Making a token
    takes ``roles.action_create`` alone, and the token outlives its creator's role and membership.

    ``maintainers``: for what the member pages let maintainers do whatever rights are stored for them.
    """
    creator_id, org_id = token_user.created_by_user_id, token_user.org_id
    if await darf_leitung_vergeben(db_session, creator_id, org_id):
        return
    role = await get_user_org_role(creator_id, org_id, db_session)
    if role is not None:
        if maintainers and role.id == MAINTAINER_ROLE_ID:
            return
        if ((role.rights or {}).get(resource) or {}).get(action):
            return
    raise HTTPException(status_code=403, detail="The creator of this API token may not do this (any more)")


async def note_demotion(
    db_session: AsyncSession, user_id: int, org_id: int, memberships: Sequence[UserOrganization], role: Role
) -> None:
    """
    When a member is given a lower role, keep older invitation links from raising it again

    Lower: it lacks a right of the previous one, or ranks below it in Learning, where a role of the
    organization's own counts as Teilnehmende whatever its rights. ``memberships``: all of the member's
    here, before the change; one higher role among them is enough. Call with the organization locked; the
    caller commits, together with the new role.
    """
    if role.id == ADMIN_ROLE_ID:
        return
    for previous_role_id in {membership.role_id for membership in memberships}:
        previous = await db_session.get(Role, previous_role_id)
        if _rang(role.id) > _rang(previous_role_id) or (previous is not None and not _covers(role, previous)):
            await links_entwerten(db_session, user_id, org_id)
            return


def highest_role_id(memberships: Sequence[UserOrganization]) -> int:
    """Of one person in one organization; nothing in the database limits them to one membership"""
    return min((membership.role_id for membership in memberships), key=_rang)


async def may_change_account(
    db_session: AsyncSession, acting_user_id: int, target_user_id: int, *, by_token: bool = False
) -> bool:
    """
    Whether this user reaches far enough to take over or delete the target's account

    An account is one across all organizations: whoever sets its email resets its password. So in every
    organization of the target the user needs at least the target's rights; leading a course counts as
    one that only admins cover. Superadmin accounts are for superadmins, one's own is one's own.

    - The shared demo gives no rights over accounts: every visitor is an admin there
    - A role counts only while the user meets the two-factor and sign-in rules of its organization.
      ``by_token``: the user made the API token and is not the one asking, so there is no session to judge.
    """
    if acting_user_id == target_user_id or await is_user_superadmin(acting_user_id, db_session):
        return True
    if await is_user_superadmin(target_user_id, db_session):
        return False
    memberships = (await db_session.execute(
        select(UserOrganization.org_id, Role)
        .outerjoin(Role, Role.id == UserOrganization.role_id)
        .where(UserOrganization.user_id == target_user_id)
    )).all()
    demo = await demo_org_ids(db_session)
    memberships = [(org_id, role) for org_id, role in memberships if org_id not in demo]
    for org_id, role in memberships:
        if not await darf_leitung_vergeben(db_session, acting_user_id, org_id):
            own = await get_user_org_role(acting_user_id, org_id, db_session)
            if own is None or role is None or role.id == ADMIN_ROLE_ID or not _covers(own, role):
                return False
            if await leitende_unter(db_session, org_id, [target_user_id]):
                return False
        if not by_token:
            try:
                await enforce_org_mfa(acting_user_id, org_id, db_session)  # despite its name: both rules
            except HTTPException:
                return False
    return bool(memberships)


async def require_may_change_account(
    db_session: AsyncSession, acting_user_id: int, target_user_id: int, *, by_token: bool = False
) -> None:
    """403 unless ``may_change_account``"""
    if not await may_change_account(db_session, acting_user_id, target_user_id, by_token=by_token):
        raise HTTPException(
            status_code=403,
            detail="Only someone with at least this user's rights in all their organizations can do this",
        )
