"""Which rows of an organization its lists and its search show a reader.

They follow the page of the entry itself (``resource_access``), as SQL so that paging and counting
stay right.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import ColumnElement, and_, func, or_, select, true
from sqlmodel.ext.asyncio.session import AsyncSession

from src.db.folders.folder_content import FolderContent
from src.db.folders.folders import Folder
from src.db.media.media import Media
from src.db.playgrounds import Playground, PlaygroundAccessType
from src.db.resource_authors import ResourceAuthor, ResourceAuthorshipStatusEnum
from src.db.usergroup_resources import UserGroupResource
from src.db.usergroup_user import UserGroupUser
from src.db.users import AnonymousUser, APITokenUser, PublicUser
from src.security.org_auth import is_org_admin, is_org_member
from src.security.rbac.resource_access import AUTHOR_AUTHORSHIPS

Reader = PublicUser | AnonymousUser | APITokenUser


def _user_id(current_user: Reader) -> int:
    from src.security.auth import resolve_acting_user_id  # its module needs services that import this one

    return resolve_acting_user_id(current_user)


def in_any_group(uuid: Any) -> ColumnElement[bool]:
    return select(UserGroupResource.id).where(UserGroupResource.resource_uuid == uuid).exists()


def in_own_group(uuid: Any, user_id: int) -> ColumnElement[bool]:
    return (
        select(UserGroupUser.id)
        .join(UserGroupResource, UserGroupResource.usergroup_id == UserGroupUser.usergroup_id)
        .where(UserGroupResource.resource_uuid == uuid, UserGroupUser.user_id == user_id)
        .exists()
    )


def is_author(uuid: Any, user_id: int) -> ColumnElement[bool]:
    """An ACTIVE author, no REPORTER; of several entries the oldest counts, as on the entry's page."""
    oldest_entry = (
        select(func.min(ResourceAuthor.id))
        .where(ResourceAuthor.resource_uuid == uuid, ResourceAuthor.user_id == user_id)
        .correlate(uuid.class_)
        .scalar_subquery()
    )
    return (
        select(ResourceAuthor.id)
        .where(
            ResourceAuthor.id == oldest_entry,
            ResourceAuthor.authorship.in_(AUTHOR_AUTHORSHIPS),
            ResourceAuthor.authorship_status == ResourceAuthorshipStatusEnum.ACTIVE,
        )
        .exists()
    )


async def _sees_everything(db_session: AsyncSession, current_user: Reader, org_id: int) -> bool:
    if isinstance(current_user, APITokenUser):
        return current_user.org_id == org_id  # its rights were checked before
    return await is_org_admin(_user_id(current_user), org_id, db_session)


async def closed_folder_ids(db_session: AsyncSession, user_id: int, org_id: int) -> set[int]:
    """The organization's folders that the groups of others close to this person, with all below them.

    The nearest rule counts: a folder that is public, the person's own or linked to groups itself
    does not ask the folder above. Says nothing about admins, who may open every folder.
    """
    linked = set((await db_session.execute(
        select(Folder.id).where(Folder.org_id == org_id, in_any_group(Folder.folder_uuid))
    )).scalars().all())
    if not linked:
        return set()
    open_ids = set((await db_session.execute(
        select(Folder.id).where(
            Folder.org_id == org_id,
            or_(Folder.public.is_(True), in_own_group(Folder.folder_uuid, user_id), is_author(Folder.folder_uuid, user_id)),
        )
    )).scalars().all())
    parents = dict((await db_session.execute(
        select(Folder.id, Folder.parent_folder_id).where(Folder.org_id == org_id)
    )).tuples().all())

    closed = set()
    for folder_id in parents:
        current, seen = folder_id, set()
        while current is not None and current not in seen and current not in open_ids:
            if current in linked:
                closed.add(folder_id)
                break
            seen.add(current)
            current = parents.get(current)
    return closed


async def closed_folder_ids_for(db_session: AsyncSession, current_user: Reader, org_id: int) -> set[int]:
    """``closed_folder_ids`` for a caller of the API, admins and the organization's own tokens included."""
    if await _sees_everything(db_session, current_user, org_id):
        return set()
    return await closed_folder_ids(db_session, _user_id(current_user), org_id)


async def listed_to(
    db_session: AsyncSession, current_user: Reader, org_id: int, uuid: Any
) -> ColumnElement[bool]:
    """The rows of ``uuid``'s model this reader may find in the organization's lists.

    ``uuid`` is the model's column with the resource uuid, e.g. ``Podcast.podcast_uuid``.
    """
    if await _sees_everything(db_session, current_user, org_id):
        return true()
    user_id = _user_id(current_user)
    model = uuid.class_

    if model is Playground:
        open_to_members = Playground.access_type.in_([PlaygroundAccessType.PUBLIC, PlaygroundAccessType.AUTHENTICATED])
        return or_(
            and_(Playground.published.is_(True), or_(open_to_members, in_own_group(uuid, user_id))),
            Playground.created_by == user_id,
        )

    is_public, without_group = model.public.is_(True), ~in_any_group(uuid)
    if model is Folder:
        without_group = and_(without_group, Folder.id.not_in(await closed_folder_ids(db_session, user_id, org_id)))
    elif model is Media:
        placed_in = select(FolderContent.id).where(FolderContent.resource_uuid == uuid)
        closed = await closed_folder_ids(db_session, user_id, org_id)
        without_group = and_(without_group, ~placed_in.where(FolderContent.folder_id.in_(closed)).exists())
        # A file inside any private folder is private, whatever its own flag says.
        is_public = and_(is_public, ~(
            placed_in.join(Folder, Folder.id == FolderContent.folder_id).where(Folder.public.is_(False)).exists()
        ))
    ways = [is_public, in_own_group(uuid, user_id)]
    if await is_org_member(user_id, org_id, db_session):
        ways.append(without_group)
    shown = or_(*ways)
    if hasattr(model, "published"):
        shown = and_(model.published.is_(True), shown)
    return or_(shown, is_author(uuid, user_id))
