"""The end of a membership, the same on every way out of a provider."""

from __future__ import annotations

from collections.abc import Collection
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.boards import Board, BoardMember
from src.db.learning.teil_b import LearningEntfernung
from src.db.organizations import Organization
from src.db.user_organizations import UserOrganization
from src.db.usergroup_user import UserGroupUser
from src.db.usergroups import UserGroup
from src.db.users import User
from src.services.learning.kursleitung import beteiligungen_beenden, darf_leitung_vergeben, leitende_unter
from src.services.learning.verwaltung import (
    KEIN_ADMIN_ENTFERNEN,
    LEITET_KURSE,
    LETZTER_ADMIN,
    ROOT_BLEIBT,
    Rolle,
    Verweigert,
    _utc,
)


async def admins_von(db: AsyncSession, org_id: int) -> set[int]:
    """The persons who are Admin of the provider, each once however many memberships she has."""
    return set((await db.execute(select(UserOrganization.user_id).where(
        UserOrganization.org_id == org_id, UserOrganization.role_id == int(Rolle.ADMIN)
    ))).scalars().all())


async def letzter_admin(db: AsyncSession, org_id: int, user_ids: Collection[int]) -> bool:
    """Whether the provider would lose its last Admin with these persons. Call with the provider locked."""
    admins = await admins_von(db, org_id)
    return bool(admins) and admins <= set(user_ids)


async def entfernen_pruefen(
    db: AsyncSession, akteur_id: int, org_id: int, user_ids: Collection[int], *, selbst: bool = False
) -> None:
    """The protection rules of every way to remove members; ``Verweigert`` if one of them is protected.

    Root stays, and so does the last Admin. An Admin, or whoever leads a course of the provider, is
    removed by Root and Admins only. Whether the person acting may remove anyone is the caller's check.
    Call with the provider locked (``anbieter_sperren``).

    ``selbst``: she removes herself, which leading a course does not stop, as it does not stop leaving."""
    user_ids = set(user_ids)
    root = await db.execute(select(User.id).where(User.id.in_(user_ids), User.is_superadmin.is_(True)).limit(1))
    if root.first() is not None:
        raise Verweigert(ROOT_BLEIBT)
    als_admin = await darf_leitung_vergeben(db, akteur_id, org_id)
    if not als_admin and await admins_von(db, org_id) & user_ids:
        raise Verweigert(KEIN_ADMIN_ENTFERNEN)
    if await letzter_admin(db, org_id, user_ids):
        raise Verweigert(LETZTER_ADMIN)
    if not als_admin and not selbst and await leitende_unter(db, org_id, user_ids):
        raise Verweigert(LEITET_KURSE)


async def entfernen_erlauben(db: AsyncSession, akteur_id: int, org_id: int, user_ids: Collection[int]) -> None:
    """``entfernen_pruefen`` for LearnHouse's own ways: 403 with the same text."""
    try:
        await entfernen_pruefen(db, akteur_id, org_id, user_ids)
    except Verweigert as fehler:
        raise HTTPException(status_code=403, detail=fehler.text) from None


async def anbieter_sperren(db: AsyncSession, org_id: int) -> None:
    """One change of memberships at a time in this provider, until the commit. The only lock they need.

    Everywhere the same: slow checks first, then this, then read and check, write, one commit. No network
    call and no other commit in between; several providers in ascending order. What the session has read
    about memberships and Root before is forgotten here. Rows may go on referring to the provider meanwhile."""
    await db.execute(select(Organization.id).where(Organization.id == org_id).with_for_update(key_share=True))
    for merker in ("_user_org_cache", "_superadmin_cache"):  # of ``get_user_org`` and ``is_user_superadmin``
        getattr(db, merker, {}).clear()
    for gelesen in list(db.identity_map.values()):
        if isinstance(gelesen, UserOrganization):
            db.expire(gelesen)


async def links_entwerten(db: AsyncSession, user_id: int, org_id: int, jetzt: datetime | None = None) -> None:
    """Note that no link of the provider created up to now counts for this person any more.

    Everybody else keeps using them. The note never moves back. Call with the provider locked; the
    caller commits."""
    jetzt = _utc(jetzt)
    vermerk = await db.get(LearningEntfernung, (user_id, org_id), populate_existing=True)
    if vermerk is None:
        db.add(LearningEntfernung(user_id=user_id, org_id=org_id, entfernt_am=jetzt))
    else:
        vermerk.entfernt_am = max(_utc(vermerk.entfernt_am), jetzt)


async def mitgliedschaft_beenden(
    db: AsyncSession, user_id: int, org_id: int, *, akteur_id: int | None, entfernt: bool,
    jetzt: datetime | None = None,
) -> None:
    """Delete the membership and what hangs on it: places in the provider's groups (those that unlock
    chapters and lessons too), places at its boards and entries as author. Other providers stay untouched.

    ``akteur_id``: who acts, for the log of course leads.

    ``entfernt``: someone else removed the person. A note (``learning_entfernung``) then keeps links
    created before ``jetzt`` from readmitting her; whoever leaves on her own may come back by them.
    Call with the provider locked (``anbieter_sperren``), after the caller's check who may do this.
    Flushes, the caller commits."""
    await db.execute(
        delete(UserOrganization).where(UserOrganization.user_id == user_id, UserOrganization.org_id == org_id)
    )
    await db.execute(
        delete(UserGroupUser).where(
            UserGroupUser.user_id == user_id,
            UserGroupUser.usergroup_id.in_(select(UserGroup.id).where(UserGroup.org_id == org_id)),
        )
    )
    await db.execute(
        delete(BoardMember).where(
            BoardMember.user_id == user_id,
            BoardMember.board_id.in_(select(Board.id).where(Board.org_id == org_id)),
        )
    )
    await beteiligungen_beenden(db, user_id, org_id, akteur_id)
    if entfernt:
        await links_entwerten(db, user_id, org_id, jetzt)
    await db.flush()
