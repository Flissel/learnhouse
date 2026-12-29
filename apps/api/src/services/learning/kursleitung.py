"""Course lead per course, carried by LearnHouse's own ``ResourceAuthor``; there is no second role model.

A person leads a course with an ACTIVE entry as CREATOR or MAINTAINER, as long as she is a member of
the provider that owns the course. Only Root and the provider's Admins give and take the lead; the
LearnHouse ways to a course's contributors (``services/courses/contributors.py``) keep to that too.

The service account under which agent and course factory create courses is their CREATOR without
leading them; it leads only where it was made MAINTAINER.
"""

from __future__ import annotations

from collections.abc import Collection
from datetime import datetime

from sqlalchemy import Select, and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.learning_mode import LOCAL_LEARNING_OWNER_EMAIL, LOCAL_LEARNING_OWNER_USERNAME
from src.db.boards import Board
from src.db.courses.courses import Course
from src.db.folders.folders import Folder
from src.db.learning.kurse import LearningKursProtokoll
from src.db.media.media import Media
from src.db.podcasts.podcasts import Podcast
from src.db.resource_authors import ResourceAuthor, ResourceAuthorshipEnum, ResourceAuthorshipStatusEnum
from src.db.user_organizations import UserOrganization
from src.db.users import User
from src.security.org_auth import enforce_org_mfa
from src.services.learning.verwaltung import Person, Rolle, Verweigert, _rolle_nach_id

LEITUNGSARTEN = (ResourceAuthorshipEnum.CREATOR, ResourceAuthorshipEnum.MAINTAINER)
NUR_MITGLIEDER = "Die Kursleitung kann nur ein Mitglied dieses Anbieters übernehmen."
# Everything a ``ResourceAuthor`` can point at; each belongs to a provider (``org_id``).
TRAEGER = (Course.course_uuid, Podcast.podcast_uuid, Folder.folder_uuid, Media.media_uuid, Board.board_uuid)


def leitungsart(eintrag: ResourceAuthor) -> str | None:
    """The kind of lead this entry gives (CREATOR, MAINTAINER), ``None`` if it gives none."""
    if eintrag.authorship_status != ResourceAuthorshipStatusEnum.ACTIVE or eintrag.authorship not in LEITUNGSARTEN:
        return None
    return eintrag.authorship.value


def _dienstkonto() -> Select:
    return select(User.id).where(
        User.username == LOCAL_LEARNING_OWNER_USERNAME, User.email == LOCAL_LEARNING_OWNER_EMAIL
    )


async def ohne_dienstkonto(db: AsyncSession, user_ids: Collection[int]) -> set[int]:
    """These accounts without the one of ``provision_local_learning_mode``."""
    if not user_ids:
        return set()
    dienstkonto = await db.execute(_dienstkonto().where(User.id.in_(list(user_ids))))
    return set(user_ids) - set(dienstkonto.scalars().all())


async def mitglieder_unter(db: AsyncSession, org_id: int, user_ids: Collection[int]) -> set[int]:
    """Those of the accounts that are members of the provider.

    Before writing an entry on this answer, lock the provider (``anbieter_sperren``): the entry is there
    before a simultaneous removal ends the person's entries, or the removal comes first and is seen here."""
    if not user_ids:
        return set()
    zeilen = await db.execute(
        select(UserOrganization.user_id)
        .where(UserOrganization.org_id == org_id, UserOrganization.user_id.in_(list(user_ids)))
    )
    return set(zeilen.scalars().all())


def _leitungen(*spalten) -> Select:
    """``spalten`` of every entry that gives a lead; the caller narrows it down."""
    return (
        select(*spalten)
        .select_from(ResourceAuthor)
        .join(Course, Course.course_uuid == ResourceAuthor.resource_uuid)
        .join(
            UserOrganization,
            (UserOrganization.org_id == Course.org_id) & (UserOrganization.user_id == ResourceAuthor.user_id),
        )
        .where(
            ResourceAuthor.authorship_status == ResourceAuthorshipStatusEnum.ACTIVE,
            or_(
                ResourceAuthor.authorship == ResourceAuthorshipEnum.MAINTAINER,
                and_(
                    ResourceAuthor.authorship == ResourceAuthorshipEnum.CREATOR,
                    ResourceAuthor.user_id.not_in(_dienstkonto()),
                ),
            ),
        )
    )


async def geleitete_kurse(db: AsyncSession, user_id: int, org_id: int | None = None) -> set[str]:
    """``course_uuid`` of every course the person leads (``org_id``: at this provider)."""
    nur_anbieter = [] if org_id is None else [Course.org_id == org_id]
    zeilen = await db.execute(
        _leitungen(Course.course_uuid).where(ResourceAuthor.user_id == user_id, *nur_anbieter)
    )
    return set(zeilen.scalars().all())


async def anbieter_mit_leitung(db: AsyncSession, user_id: int) -> set[int]:
    """The providers at which the person leads a course."""
    zeilen = await db.execute(_leitungen(Course.org_id).where(ResourceAuthor.user_id == user_id))
    return set(zeilen.scalars().all())


def leitungen_im_anbieter(org_id: int) -> Select[tuple[str, User]]:
    """``course_uuid`` and account of every lead at this provider; who may see them is the caller's check."""
    return (
        _leitungen(Course.course_uuid, User)
        .join(User, User.id == ResourceAuthor.user_id)
        .where(Course.org_id == org_id)
    )


async def leitende_unter(db: AsyncSession, org_id: int, user_ids: Collection[int]) -> set[int]:
    """Those of the accounts that lead a course of the provider."""
    zeilen = await db.execute(
        _leitungen(ResourceAuthor.user_id).where(
            Course.org_id == org_id, ResourceAuthor.user_id.in_(list(user_ids))
        )
    )
    return set(zeilen.scalars().all())


async def leitet(db: AsyncSession, user_id: int, course_uuid: str) -> bool:
    eintrag = await db.execute(
        _leitungen(ResourceAuthor.id)
        .where(ResourceAuthor.user_id == user_id, ResourceAuthor.resource_uuid == course_uuid)
        .limit(1)
    )
    return eintrag.first() is not None


async def darf_leitung_vergeben(db: AsyncSession, user_id: int, org_id: int) -> bool:
    """Root and the provider's Admins. The provider's sign-in rules are the caller's check."""
    return await _rolle_nach_id(db, user_id, org_id) in (Rolle.ROOT, Rolle.ADMIN)


async def darf_kurs_einstellen(db: AsyncSession, user_id: int, course: Course) -> bool:
    """Whether the person may choose the course's visibility: Root, the provider's Admins, its lead.

    Whoever may must also meet the provider's two-factor and sign-in rules (403 as on the course page)."""
    org_id = course.org_id
    if not (
        await darf_leitung_vergeben(db, user_id, org_id) or await leitet(db, user_id, course.course_uuid)
    ):
        return False
    await enforce_org_mfa(user_id, org_id, db)
    return True


async def _vergeben_beginnen(db: AsyncSession, akteur_id: int, org_id: int) -> None:
    """``Verweigert`` unless the person may give and take leads here; locks the provider."""
    from src.services.learning.austritt import anbieter_sperren  # imports this module

    if not await darf_leitung_vergeben(db, akteur_id, org_id):
        raise Verweigert()
    await enforce_org_mfa(akteur_id, org_id, db)
    await anbieter_sperren(db, org_id)
    if not await darf_leitung_vergeben(db, akteur_id, org_id):
        raise Verweigert()


async def _eintraege(db: AsyncSession, user_id: int, course_uuid: str) -> list[ResourceAuthor]:
    """Usually one; nothing in the database rules out a second."""
    return list(
        (
            await db.execute(
                select(ResourceAuthor)
                .where(ResourceAuthor.resource_uuid == course_uuid, ResourceAuthor.user_id == user_id)
                .order_by(ResourceAuthor.id)
            )
        ).scalars().all()
    )


def leitung_vermerken(
    db: AsyncSession, course_id: int, person_id: int, alt: str | None, neu: str | None, akteur_id: int | None
) -> None:
    """Log a change of lead (values of ``leitungsart``); the caller commits."""
    if alt != neu:
        db.add(
            LearningKursProtokoll(
                course_id=course_id, art="leitung", person_id=person_id, alt=alt, neu=neu, akteur_id=akteur_id
            )
        )


async def leitung_geben(db: AsyncSession, akteur: Person, course: Course, user_id: int) -> None:
    """Make a member of the course's provider its lead; an entry she already has is raised.

    If that was the creator's, the log keeps it as ``alt``: ``leitung_nehmen`` reads it there."""
    akteur_id, course_uuid = akteur.id, course.course_uuid
    await _vergeben_beginnen(db, akteur_id, course.org_id)
    if not await mitglieder_unter(db, course.org_id, [user_id]):
        raise Verweigert(NUR_MITGLIEDER)
    if await leitet(db, user_id, course_uuid):
        return
    jetzt_text = str(datetime.now())
    eintraege = await _eintraege(db, user_id, course_uuid)
    ersteller = any(e.authorship == ResourceAuthorshipEnum.CREATOR for e in eintraege)
    if not eintraege:
        eintraege = [
            ResourceAuthor(
                resource_uuid=course_uuid, user_id=user_id, authorship=ResourceAuthorshipEnum.MAINTAINER,
                authorship_status=ResourceAuthorshipStatusEnum.ACTIVE, creation_date=jetzt_text,
            )
        ]
        db.add(eintraege[0])
    for eintrag in eintraege:
        eintrag.authorship = ResourceAuthorshipEnum.MAINTAINER
        eintrag.authorship_status = ResourceAuthorshipStatusEnum.ACTIVE
        eintrag.update_date = jetzt_text
    alt = ResourceAuthorshipEnum.CREATOR.value if ersteller else None
    leitung_vermerken(db, course.id, user_id, alt, ResourceAuthorshipEnum.MAINTAINER.value, akteur_id)
    await db.commit()


async def fruehere_ersteller(db: AsyncSession, course_id: int, user_ids: Collection[int]) -> set[int]:
    """Those of the accounts whose entry as the course's creator a change of lead has ever replaced."""
    zeilen = await db.execute(
        select(LearningKursProtokoll.person_id).where(
            LearningKursProtokoll.course_id == course_id,
            LearningKursProtokoll.art == "leitung",
            LearningKursProtokoll.person_id.in_(list(user_ids)),
            LearningKursProtokoll.alt == ResourceAuthorshipEnum.CREATOR.value,
        )
    )
    return set(zeilen.scalars().all())


async def eintrag_beenden(db: AsyncSession, eintrag: ResourceAuthor, war_ersteller: bool) -> None:
    """End a member's entry at a course. The creator's stays without rights, so the course keeps its origin.

    ``war_ersteller``: see ``fruehere_ersteller``. The caller commits."""
    if war_ersteller or eintrag.authorship == ResourceAuthorshipEnum.CREATOR:
        eintrag.authorship = ResourceAuthorshipEnum.CONTRIBUTOR
        eintrag.authorship_status = ResourceAuthorshipStatusEnum.INACTIVE
        eintrag.update_date = str(datetime.now())
    else:
        await db.delete(eintrag)


async def leitung_nehmen(db: AsyncSession, akteur: Person, course: Course, user_id: int) -> None:
    """End the person's lead, her entry by ``eintrag_beenden``."""
    akteur_id = akteur.id
    await _vergeben_beginnen(db, akteur_id, course.org_id)
    dienstkonto = not await ohne_dienstkonto(db, [user_id])
    war_ersteller = user_id in await fruehere_ersteller(db, course.id, [user_id])
    alt = None
    for eintrag in await _eintraege(db, user_id, course.course_uuid):
        art = leitungsart(eintrag)
        if art is None or (dienstkonto and art == ResourceAuthorshipEnum.CREATOR.value):
            continue
        alt = alt or art
        await eintrag_beenden(db, eintrag, war_ersteller)
    if alt is None:
        return
    leitung_vermerken(db, course.id, user_id, alt, None, akteur_id)
    await db.commit()


async def beteiligungen_beenden(db: AsyncSession, user_id: int, org_id: int, akteur_id: int | None) -> int:
    """Delete the person's entries, of whatever kind, at everything of this provider that carries
    authors (``TRAEGER``), and return how many. Course leads that end are logged for ``akteur_id``.

    Part of ``mitgliedschaft_beenden``. Rejoining does not bring the entries back. Flushes, the
    caller commits."""
    eintraege = (
        await db.execute(
            select(ResourceAuthor, Course.id)
            .outerjoin(Course, Course.course_uuid == ResourceAuthor.resource_uuid)
            .where(
                ResourceAuthor.user_id == user_id,
                or_(*(
                    ResourceAuthor.resource_uuid.in_(select(uuid).where(uuid.class_.org_id == org_id))
                    for uuid in TRAEGER
                )),
            )
            .order_by(ResourceAuthor.id)
        )
    ).all()
    dienstkonto = not await ohne_dienstkonto(db, [user_id])
    geleitet: dict[int, str] = {}
    for eintrag, course_id in eintraege:
        art = leitungsart(eintrag)
        if course_id is not None and art and not (dienstkonto and art == ResourceAuthorshipEnum.CREATOR.value):
            geleitet.setdefault(course_id, art)
        await db.delete(eintrag)
    for course_id, art in geleitet.items():
        leitung_vermerken(db, course_id, user_id, art, None, akteur_id)
    await db.flush()
    return len(eintraege)
