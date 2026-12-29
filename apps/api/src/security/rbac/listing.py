"""Which rows of an organization its lists and its search show a reader.

They follow the page of the entry itself (``resource_access``), as SQL so that paging and counting
stay right.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from fastapi import Request
from sqlalchemy import ColumnElement, and_, func, or_, select, true
from sqlmodel.ext.asyncio.session import AsyncSession

from src.db.boards import Board
from src.db.communities.communities import Community
from src.db.folders.folder_content import FolderContent
from src.db.folders.folders import Folder
from src.db.media.media import Media
from src.db.playgrounds import Playground, PlaygroundAccessType
from src.db.podcasts.podcasts import Podcast
from src.db.resource_authors import ResourceAuthor, ResourceAuthorshipStatusEnum
from src.db.usergroup_resources import UserGroupResource
from src.db.usergroup_user import UserGroupUser
from src.db.users import AnonymousUser, APITokenUser, PublicUser
from src.security.org_auth import get_user_org_role, is_org_admin, is_org_member
from src.security.rbac.resource_access import AUTHOR_AUTHORSHIPS, _get_request_checker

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


async def _closed_folder_ids(db_session: AsyncSession, user_id: int, org_id: int) -> frozenset[int]:
    """The organization's folders that the groups of others close to this person, with all below them.

    The nearest rule counts: a folder that is public, the person's own or linked to groups itself
    does not ask the folder above. Says nothing about admins, who may open every folder.
    """
    linked = set((await db_session.execute(
        select(Folder.id).where(Folder.org_id == org_id, in_any_group(Folder.folder_uuid))
    )).scalars().all())
    if not linked:
        return frozenset()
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
    return frozenset(closed)


@dataclass(frozen=True)
class _Reach:
    """What an organization's lists ask about their reader, the same for every row."""

    user_id: int
    is_member: bool
    kinds: frozenset[type]  # of these the reader finds every entry
    closed: frozenset[int]  # the folders the groups of others close


# Only the library: whoever may change every folder and file has to find them.
_MAINTAINED = {"folders": Folder, "media": Media}
_ALL_KINDS = frozenset((Board, Community, Folder, Media, Playground, Podcast))


async def _read_reach(db_session: AsyncSession, current_user: Reader, org_id: int) -> _Reach:
    user_id = _user_id(current_user)
    if isinstance(current_user, APITokenUser):
        # The token's own rights are for the caller to check.
        sees_everything = is_member = current_user.org_id == org_id
    else:
        sees_everything = await is_org_admin(user_id, org_id, db_session)
        is_member = sees_everything or await is_org_member(user_id, org_id, db_session)
    if sees_everything:
        return _Reach(user_id, True, _ALL_KINDS, frozenset())

    # A token has the rights it was given, not the role of whoever made it.
    role = None if isinstance(current_user, APITokenUser) else await get_user_org_role(user_id, org_id, db_session)
    rights = role.rights if role and isinstance(role.rights, dict) else {}
    maintained = frozenset(
        model for kind, model in _MAINTAINED.items() if (rights.get(kind) or {}).get("action_update")
    )
    return _Reach(user_id, is_member, maintained, await _closed_folder_ids(db_session, user_id, org_id))


async def _reach(request: Request, db_session: AsyncSession, current_user: Reader, org_id: int) -> _Reach:
    """Asked once per request; ``forget_access_answers`` forgets it with the other answers."""
    known = _get_request_checker(request, db_session, current_user).list_reach
    if org_id not in known:
        known[org_id] = await _read_reach(db_session, current_user, org_id)
    return known[org_id]


async def closed_folder_ids(
    request: Request, db_session: AsyncSession, current_user: Reader, org_id: int, kind: type = Folder
) -> frozenset[int]:
    """The organization's folders closed to this reader, with regard to the folders or the files (``Media``) in them."""
    reach = await _reach(request, db_session, current_user, org_id)
    return frozenset() if kind in reach.kinds else reach.closed


async def listed_to(
    request: Request, db_session: AsyncSession, current_user: Reader, org_id: int, uuid: Any
) -> ColumnElement[bool]:
    """The rows of ``uuid``'s model this reader may find in the organization's lists.

    ``uuid`` is the model's column with the resource uuid, e.g. ``Podcast.podcast_uuid``.
    """
    reach = await _reach(request, db_session, current_user, org_id)
    user_id, model = reach.user_id, uuid.class_
    if model in reach.kinds:
        return true()

    if model is Playground:
        open_to_members = Playground.access_type.in_([PlaygroundAccessType.PUBLIC, PlaygroundAccessType.AUTHENTICATED])
        return or_(
            and_(Playground.published.is_(True), or_(open_to_members, in_own_group(uuid, user_id))),
            Playground.created_by == user_id,
        )

    is_public, without_group = model.public.is_(True), ~in_any_group(uuid)
    if model is Folder:
        without_group = and_(without_group, Folder.id.not_in(reach.closed))
    elif model is Media:
        placed_in = select(FolderContent.id).where(FolderContent.resource_uuid == uuid)
        without_group = and_(without_group, ~placed_in.where(FolderContent.folder_id.in_(reach.closed)).exists())
        # A file inside any private folder is private, whatever its own flag says.
        is_public = and_(is_public, ~(
            placed_in.join(Folder, Folder.id == FolderContent.folder_id).where(Folder.public.is_(False)).exists()
        ))
    ways = [is_public, in_own_group(uuid, user_id)]
    if reach.is_member:
        ways.append(without_group)
    shown = or_(*ways)
    if hasattr(model, "published"):
        shown = and_(model.published.is_(True), shown)
    return or_(shown, is_author(uuid, user_id))
