"""Creating, copying and importing a course against a removal at the same time."""

from __future__ import annotations

from sqlmodel.ext.asyncio.session import AsyncSession

from src.db.users import AnonymousUser, APITokenUser, PublicUser
from src.security.auth import resolve_acting_user_id
from src.security.org_auth import require_create_permission_in_org, require_org_membership
from src.services.learning.austritt import anbieter_sperren


async def anlegen_sperren(
    db: AsyncSession, current_user: PublicUser | AnonymousUser | APITokenUser, org_id: int
) -> None:
    """Lock the provider and check again that the person may create courses in it; 403 if not any more.

    Between the first check and this one files are uploaded or copied, and she may have been removed.
    Call it once they are done and before her entry as author is written; then one commit."""
    await anbieter_sperren(db, org_id)
    await require_org_membership(resolve_acting_user_id(current_user), org_id, db)
    await require_create_permission_in_org(current_user, org_id, db, "courses")
