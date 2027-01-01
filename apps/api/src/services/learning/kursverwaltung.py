"""The administration's course list, and changing who sees and who leads a course.

Who sees which course here follows from ``verwaltung.Bereich``; the ``darf_*`` fields say what the ways to
change something then really allow. Every change checks for itself, whatever a list said before."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from typing import Literal

from fastapi import Request
from sqlalchemy import ColumnElement, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.courses.courses import Course
from src.db.courses.learning_state import LearningCourseState
from src.db.learning.kurse import LearningKursProtokoll
from src.db.resource_authors import ResourceAuthor, ResourceAuthorshipStatusEnum
from src.db.usergroup_resources import UserGroupResource
from src.db.usergroups import UserGroup
from src.db.users import PublicUser, User
from src.security.rbac import AccessAction, check_resource_access
from src.security.rbac.resource_access import AUTHOR_AUTHORSHIPS
from src.services.demo.guards import is_demo_org
from src.services.learning.austritt import anbieter_sperren
from src.services.learning.besuch import fremde_besuche
from src.services.learning.kunden import DESCRIPTION_PREFIX
from src.services.learning.kurs_kennung import kennung_oder_nichts
from src.services.learning.kursleitung import (
    darf_kurs_einstellen,
    leitung_geben,
    leitung_nehmen,
    leitungen_im_anbieter,
)
from src.services.learning.kursseite import person_fuer_learning, rolle_aendert
from src.services.learning.personen import KennungVergeben
from src.services.learning.sichtbarkeit import (
    NICHT_IN_DER_DEMO,
    SICHT_ALLE,
    SICHT_BESTIMMTE,
    Sicht,
    sicht_setzen,
    sicht_von,
    sichten_von,
)
from src.services.learning.uebungen import aus_werkstatt
from src.services.learning.verwaltung import (
    Bereich,
    Person,
    Rolle,
    Verweigert,
    _anzeigename,
    nach_name,
    nur_zeigbare,
    verwaltungsbereich,
)
from src.services.learning.werkstatt_client import bestand


OHNE_ANMELDUNG = "ohne_anmeldung"  # in the log of changes: what the course was until „bestimmte“ was chosen


class Konflikt(Exception):
    """The course cannot be opened to all (just like that); ``gruppen``: the customers it is restricted to.

    Shown as is (route: 409). With ``gruppen`` the person may confirm, without there is no way."""

    def __init__(self, text: str, gruppen: list[str]) -> None:
        super().__init__(text)
        self.text = text
        self.gruppen = gruppen


def bestaetigung_text(gruppen: list[str]) -> str:
    welche = "die Kundengruppe" if len(gruppen) == 1 else "die Kundengruppen"
    return (
        f"Dieser Kurs ist für {welche} {', '.join(gruppen)} beschränkt. "
        "Möchten Sie ihn trotzdem für alle in VibeMind öffnen?"
    )


@dataclass(frozen=True)
class SichtbarerKurs:
    kurs: Course
    darf_bearbeiten: bool
    darf_einstellen: bool


@dataclass(frozen=True)
class Leitende:
    user_id: int
    anzeigename: str


@dataclass(frozen=True)
class KursZeile:
    """A course as the administration lists it."""

    course_uuid: str
    course_id: str | None  # the Learning id; without one there are no learning groups
    titel: str
    veroeffentlicht: bool
    ohne_anmeldung: bool  # LearnHouse's „public“: anybody reads it, whatever the visibility says
    spaeter_ohne_anmeldung: bool  # „public“ on a draft: true as soon as it is published
    sichtbarkeit: str | None
    leitung: list[Leitende]
    kundengruppen: list[str]
    aus_werkstatt: bool
    darf_bearbeiten: bool
    darf_einstellen: bool
    darf_leitung: bool
    weitere_besuche: int
    # What the course page gives this person, as ``kurszugang`` has it.
    werkstatt: Literal["aendern", "ansehen"] | None = None  # null: no page, or the course is not in the Werkstatt
    uebernehmbar: bool = False  # not in the Werkstatt, but she may take it over


@dataclass(frozen=True)
class Sichtbar:
    """Who sees a course once it is released."""

    sichtbarkeit: str | None
    kundengruppen: list[str]
    # Linked groups that are no customers: their members read the course as well. Without any group at all,
    # every member of the provider does (``_check_usergroup_membership``).
    weitere_gruppen: list[str]
    ohne_anmeldung: bool  # LearnHouse's „public“, on a draft too
    veroeffentlicht: bool


async def _bearbeitbare(
    request: Request, db: AsyncSession, akteur_id: int, org_id: int, kurse: list[Course]
) -> set[str]:
    """Those of the provider's courses whose content the person may change, by the course page's check.

    That check goes by her entry as author, else by her role. Her role gives the same answer for every
    course of a provider, so one course without any entry of hers stands for all she is no author of. If
    she has an entry at every course, those where it gives her nothing are asked about one by one."""
    entscheidend: dict[str, bool] = {}  # of two entries the first counts
    for uuid, art, stand in (
        await db.execute(
            select(ResourceAuthor.resource_uuid, ResourceAuthor.authorship, ResourceAuthor.authorship_status)
            .join(Course, Course.course_uuid == ResourceAuthor.resource_uuid)
            .where(ResourceAuthor.user_id == akteur_id, Course.org_id == org_id)
            .order_by(ResourceAuthor.id)
        )
    ).all():
        entscheidend.setdefault(
            uuid, art in AUTHOR_AUTHORSHIPS and stand == ResourceAuthorshipStatusEnum.ACTIVE
        )
    eigene = {kurs.course_uuid for kurs in kurse if entscheidend.get(kurs.course_uuid)}
    uebrige = {kurs.course_uuid for kurs in kurse} - eigene
    if not uebrige:
        return eigene
    # Root counts only as stored in the database.
    konto = (await db.execute(select(User).where(User.id == akteur_id))).scalars().one()
    person = PublicUser(**konto.model_dump())

    async def darf(course_uuid: str) -> bool:
        entscheidung = await check_resource_access(
            request, db, person, course_uuid, AccessAction.UPDATE, raise_on_deny=False
        )
        return entscheidung.allowed

    ohne_eintrag = uebrige - set(entscheidend)
    if ohne_eintrag:
        return eigene | uebrige if await darf(min(ohne_eintrag)) else eigene
    return eigene | {course_uuid for course_uuid in uebrige if await darf(course_uuid)}


async def sichtbare_kurse(
    request: Request, db: AsyncSession, akteur_id: int, org_id: int, bereich: Bereich
) -> list[SichtbarerKurs]:
    """The provider's courses this person sees in the administration, by title.

    Without a role only those she leads; a draft only if she may edit it or set its visibility."""
    kurse = list(
        (
            await db.execute(select(Course).where(Course.org_id == org_id).order_by(Course.name, Course.id))
        ).scalars().all()
    )
    kurse = [kurs for kurs in kurse if bereich.umfasst(kurs.course_uuid)]
    bearbeitbar = await _bearbeitbare(request, db, akteur_id, org_id, kurse)
    sichtbar = [
        SichtbarerKurs(
            kurs=kurs, darf_bearbeiten=kurs.course_uuid in bearbeitbar,
            darf_einstellen=bereich.darf_einstellen(kurs.course_uuid),
        )
        for kurs in kurse
    ]
    return [k for k in sichtbar if k.kurs.published or k.darf_bearbeiten or k.darf_einstellen]


_IST_KUNDE = UserGroup.description.startswith(DESCRIPTION_PREFIX)


async def _kundengruppen(db: AsyncSession, *bedingungen: ColumnElement[bool]) -> dict[str, list[str]]:
    """The names of the customers per ``course_uuid``; ``bedingungen`` narrow down the courses."""
    return await _gruppen(db, _IST_KUNDE, *bedingungen)


async def _gruppen(db: AsyncSession, *bedingungen: ColumnElement[bool]) -> dict[str, list[str]]:
    """The names of the linked groups per ``course_uuid``; ``bedingungen`` narrow down groups and courses."""
    namen: dict[str, list[str]] = {}
    for uuid, name in (
        await db.execute(
            select(UserGroupResource.resource_uuid, UserGroup.name)
            .join(UserGroup, UserGroup.id == UserGroupResource.usergroup_id)
            .join(Course, Course.course_uuid == UserGroupResource.resource_uuid)
            .where(*bedingungen)
            .distinct()
            .order_by(UserGroup.name)
        )
    ).all():
        namen.setdefault(uuid, []).append(name)
    return namen


async def _mit_werkstatt(
    db: AsyncSession, akteur: Person, org_id: int, bereich: Bereich, zeilen: list[KursZeile]
) -> list[KursZeile]:
    """The rows with ``werkstatt`` and ``uebernehmbar``.

    Learning is asked once, about the courses whose page the person may open: whoever may set the visibility
    may also look at the page. Without an answer a released course counts as in the Werkstatt. Takes finished
    rows, because fixing her learner id may roll back and so expire what was loaded."""
    mit_seite = {z.course_id for z in zeilen if z.course_id is not None and bereich.darf_einstellen(z.course_uuid)}
    if not mit_seite:
        return zeilen
    aendert = await rolle_aendert(db, bereich.rolle, org_id)
    try:
        stand = await bestand(mit_seite, actor=await person_fuer_learning(db, akteur))
    except KennungVergeben:
        stand = None

    def ergaenzt(zeile: KursZeile) -> KursZeile:
        if zeile.course_id not in mit_seite:
            return zeile
        in_werkstatt = zeile.aus_werkstatt if stand is None else zeile.course_id in stand.werkstatt
        return replace(
            zeile,
            werkstatt=("aendern" if aendert else "ansehen") if in_werkstatt else None,
            uebernehmbar=aendert and stand is not None and zeile.course_id in stand.uebernehmbar,
        )

    return [ergaenzt(zeile) for zeile in zeilen]


async def kurse_der_verwaltung(
    request: Request, db: AsyncSession, akteur: Person, org_id: int
) -> list[KursZeile]:
    """The provider's courses with who sees and leads them, and what the person asking may change."""
    akteur_id = akteur.id
    bereich = await verwaltungsbereich(db, akteur_id, org_id)
    kurse = await sichtbare_kurse(request, db, akteur_id, org_id, bereich)

    leitung: dict[str, dict[int, User]] = {}
    leitungen = await nur_zeigbare(db, leitungen_im_anbieter(org_id), bereich, akteur_id, org_id)
    for uuid, konto in (await db.execute(leitungen)).all():
        leitung.setdefault(uuid, {})[int(konto.id)] = konto
    sichten = await sichten_von(db, [int(k.kurs.id) for k in kurse])
    kunden = await _kundengruppen(db, Course.org_id == org_id)
    werkstatt = set(
        (
            await db.execute(
                select(LearningCourseState.course_id)
                .join(Course, Course.id == LearningCourseState.course_id)
                .where(Course.org_id == org_id, aus_werkstatt())
            )
        ).scalars().all()
    )
    # Root gets these visitors by name, in ``personen_des_anbieters``.
    weitere = {} if bereich.rolle is Rolle.ROOT else await fremde_besuche(db, org_id)

    zeilen = [
        KursZeile(
            course_uuid=k.kurs.course_uuid,
            course_id=kennung_oder_nichts(k.kurs.course_uuid),
            titel=k.kurs.name,
            veroeffentlicht=bool(k.kurs.published),
            ohne_anmeldung=bool(k.kurs.public and k.kurs.published),
            spaeter_ohne_anmeldung=bool(k.kurs.public and not k.kurs.published),
            sichtbarkeit=sichten.get(k.kurs.id),
            leitung=[
                Leitende(user_id=int(konto.id), anzeigename=_anzeigename(konto))
                for konto in sorted(leitung.get(k.kurs.course_uuid, {}).values(), key=nach_name)
            ],
            kundengruppen=kunden.get(k.kurs.course_uuid, []),
            aus_werkstatt=k.kurs.id in werkstatt,
            darf_bearbeiten=k.darf_bearbeiten,
            darf_einstellen=k.darf_einstellen,
            darf_leitung=bereich.darf_leitung,
            weitere_besuche=weitere.get(k.kurs.id, 0),
        )
        for k in kurse
    ]
    return await _mit_werkstatt(db, akteur, org_id, bereich, zeilen)


async def _kurs(db: AsyncSession, course_uuid: str) -> Course:
    """An unknown course is refused like one of another provider."""
    kurs = (await db.execute(select(Course).where(Course.course_uuid == course_uuid))).scalars().first()
    if kurs is None:
        raise Verweigert()
    return kurs


async def wer_sieht(db: AsyncSession, course_uuid: str) -> Sichtbar:
    """Who sees this course, as the list has it. Whether the person asking may know is the caller's check."""
    kurs = await _kurs(db, course_uuid)
    kunden = await _kundengruppen(db, Course.id == kurs.id)
    weitere = await _gruppen(db, ~_IST_KUNDE, Course.id == kurs.id)
    return Sichtbar(
        sichtbarkeit=await sicht_von(db, int(kurs.id)),
        kundengruppen=kunden.get(course_uuid, []),
        weitere_gruppen=weitere.get(course_uuid, []),
        ohne_anmeldung=bool(kurs.public),
        veroeffentlicht=bool(kurs.published),
    )


async def _anmeldung_verlangen(db: AsyncSession, course_id: int, akteur_id: int) -> None:
    """End that the course is readable without signing in, and log it; the caller commits.

    Call with the course's entry locked (``sicht_setzen``). The change goes through the ORM, whose hooks
    clear the cached course after the commit (``core/events/database.py``)."""
    kurs = (
        await db.execute(
            select(Course)
            .where(Course.id == course_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalars().one()
    if not kurs.public:
        return
    kurs.public = False
    kurs.update_date = str(datetime.now())
    db.add(LearningKursProtokoll(
        course_id=course_id, art="sicht", alt=OHNE_ANMELDUNG, neu=SICHT_BESTIMMTE, akteur_id=akteur_id
    ))


async def sichtbarkeit_aendern(
    db: AsyncSession, akteur: Person, course_uuid: str, sicht: Sicht, bestaetigt: bool
) -> None:
    """Choose who sees the course. ``Konflikt`` if „alle“ would open a customer's course and nobody has
    confirmed that (``bestaetigt``), or if the course belongs to the demo.

    „bestimmte“ chosen here means it: the course is no longer readable without signing in either. Where
    „bestimmte“ merely follows from something else (linking a customer, a copy), that stays as it is."""
    akteur_id = akteur.id
    kurs = await _kurs(db, course_uuid)
    course_id, org_id = int(kurs.id), int(kurs.org_id)
    if not await darf_kurs_einstellen(db, akteur_id, kurs):
        raise Verweigert()
    if sicht == SICHT_ALLE and await is_demo_org(org_id, db):
        raise Konflikt(NICHT_IN_DER_DEMO, [])

    await anbieter_sperren(db, org_id)
    if not await darf_kurs_einstellen(db, akteur_id, kurs):
        raise Verweigert()
    geaendert = await sicht_setzen(db, course_id, sicht, akteur_id)
    if geaendert and sicht == SICHT_ALLE and not bestaetigt:
        # Only now, with the entry locked: a customer linked at the same moment is seen here.
        gruppen = (await _kundengruppen(db, Course.id == course_id)).get(course_uuid)
        if gruppen:
            await db.rollback()
            raise Konflikt(bestaetigung_text(gruppen), gruppen)
    if sicht == SICHT_BESTIMMTE:
        await _anmeldung_verlangen(db, course_id, akteur_id)
    await db.commit()


async def leitung_aendern(
    db: AsyncSession, akteur: Person, course_uuid: str, user_id: int, *, leitet: bool
) -> None:
    """Give the person the lead of the course or take it, by the rules of ``kursleitung``."""
    kurs = await _kurs(db, course_uuid)
    await (leitung_geben if leitet else leitung_nehmen)(db, akteur, kurs, user_id)
