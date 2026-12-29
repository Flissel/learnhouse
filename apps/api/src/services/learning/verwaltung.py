"""Teil B administration: roles, protection rules, invitation links, groups and people.

Roles map onto what LearnHouse already has: Root is ``user.is_superadmin`` (read from the
database), Admin is ``role_id 1``, Kursleiter ``role_id 3`` and Teilnehmende ``role_id 4`` in
``userorganization``. Rights hold only inside the own provider; Root may act everywhere. Whoever leads
a course without such a role manages this course only: its groups, and who visits it (``Bereich``).

The LearnHouse services for group members, group resources and org removal
(``add_users_to_usergroup``, ``remove_users_from_usergroup``, ``add_resources_to_usergroup``,
``create_usergroup``, ``remove_user_from_org``) run their own request-bound RBAC, which
would refuse a Teilnehmende joining by link or a Kursleiter removing someone. This module
therefore writes the same tables through the same models, after its own rights check.

Only ``sha256(token)`` is stored; the plain token is returned once and never logged.

Group capacity: a group canvas holds only so many folders (Mappen). Joining a group by link is
refused once the group has as many members as the canvas of its course holds; the number comes
from learning-mcp through a ``Kapazitaet`` source the routes pass in. Unknown capacity lets the
person in (fail-open): the Lern-Hülle still refuses a folder that does not fit.
"""

from __future__ import annotations

import hashlib
import secrets
from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import IntEnum
from uuid import uuid4

from fastapi import HTTPException, Request
from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.courses.courses import Course
from src.db.learning.teil_b import LearningEntfernung, LearningGruppe, LearningLink
from src.db.organizations import Organization
from src.db.user_organizations import UserOrganization
from src.db.usergroup_resources import UserGroupResource
from src.db.usergroup_user import UserGroupUser
from src.db.usergroups import UserGroup
from src.db.users import PublicUser, User
from src.security.org_auth import enforce_org_mfa
from src.security.rbac import AccessAction, AccessContext, check_resource_access, preload_course_access
from src.services.demo.guards import hide_other_visitors, is_demo_org
from src.services.learning.besuch import besuche_im_anbieter, verlaeufe_von
from src.services.learning.kurs_kennung import _course_id, kennung_oder_nichts
from src.services.learning.sichtbarkeit import fuer_alle_lesbare, sichten_von
from src.services.learning.uebungen import kurse_mit_uebungen, uebungen_abfrage

LINK_ABGELAUFEN = "Dieser Einladungslink ist abgelaufen."
LINK_ZURUECKGEZOGEN = "Dieser Einladungslink wurde zurückgezogen."
LINK_UNBEKANNT = "Diesen Einladungslink gibt es nicht."
GRUPPE_GESCHLOSSEN = "Diese Gruppe ist geschlossen."
ROOT_BLEIBT = "Das Root-Konto kann nicht entfernt werden."
KEIN_ADMIN_ENTFERNEN = "Kursleiter können keine Admins entfernen."
LEITET_KURSE = "Diese Person leitet Kurse. Entfernen kann sie nur ein Admin."
LETZTER_ADMIN = "Der letzte Admin eines Anbieters kann nicht entfernt werden."
NICHT_ERLAUBT = "Nicht erlaubt."
GERADE_GEAENDERT = "Ihre Mitgliedschaft hat sich gerade geändert. Bitte öffnen Sie den Link noch einmal."


def gruppe_voll_text(hoechstens: int) -> str:
    personen = "Person" if hoechstens == 1 else "Personen"
    return f"Diese Gruppe ist voll (höchstens {hoechstens} {personen}). Bitte wenden Sie sich an Ihre Kursleitung."


# Learning ``course_id`` -> places of a new group canvas of that course; ``None``: unknown.
Kapazitaet = Callable[[str], Awaitable[int | None]]

LINK_GUELTIG = timedelta(days=7)

_LINK_TEXTE = {
    "abgelaufen": LINK_ABGELAUFEN,
    "zurueckgezogen": LINK_ZURUECKGEZOGEN,
    "unbekannt": LINK_UNBEKANNT,
    "gruppe_geschlossen": GRUPPE_GESCHLOSSEN,
}


class Rolle(IntEnum):
    """Value = LearnHouse ``role_id``; ``ROOT`` stands for ``is_superadmin``. Lower ranks higher."""

    ROOT = 0
    ADMIN = 1
    KURSLEITER = 3
    TEILNEHMEND = 4


# Maintainer (2) is elevated in LearnHouse and counts as Kursleiter here; any other role id
# gets the least rights.
_ROLLE_ZU_ROLE_ID = {1: Rolle.ADMIN, 2: Rolle.KURSLEITER, 3: Rolle.KURSLEITER, 4: Rolle.TEILNEHMEND}
_VERWALTEN = (Rolle.ROOT, Rolle.ADMIN, Rolle.KURSLEITER)
_LINK_ROLLE = {"admin": Rolle.ADMIN, "kursleiter": Rolle.KURSLEITER, "gruppe": Rolle.TEILNEHMEND}


class Verweigert(Exception):
    """The acting person may not do this; ``text`` is shown as is (route: 403)."""

    def __init__(self, text: str = NICHT_ERLAUBT) -> None:
        super().__init__(text)
        self.text = text


class LinkUngueltig(Exception):
    """The invitation link cannot be redeemed (route: 410). ``voll`` carries the group's limit."""

    def __init__(self, grund: str, *, hoechstens: int | None = None) -> None:
        self.grund = grund
        if grund == "voll":
            if hoechstens is None:
                raise ValueError("a full group names its limit")
            self.text = gruppe_voll_text(hoechstens)
        else:
            self.text = _LINK_TEXTE[grund]
        super().__init__(self.text)


@dataclass(frozen=True)
class Einloesung:
    org_id: int
    rolle: Rolle
    gruppe_id: int | None
    course_id: str | None


@dataclass(frozen=True)
class GruppeKurz:
    id: int
    name: str


@dataclass(frozen=True)
class KursEintrag:
    """A course the person may open, and what it is to her."""

    course_id: str | None  # the Learning id; without one there is no practice and no hand-over
    course_uuid: str
    titel: str
    beschreibung: str
    bild: str | None  # file name below the course's own provider (``org_uuid``)
    org_id: int
    org_uuid: str
    sichtbarkeit: str | None
    leitet: bool
    besucht_am: datetime | None
    zuletzt: datetime | None
    hat_uebungen: bool
    gruppen: list[GruppeKurz]


@dataclass(frozen=True)
class VerwaltbarerKurs:
    """A course the person may create groups for; it does not say that she may open it."""

    course_uuid: str
    titel: str
    org_id: int


@dataclass(frozen=True)
class GruppePerson:
    mitglied: bool
    offen: bool
    course_id: str
    gruppe_name: str
    anzeigename: str | None


Person = PublicUser | User


def _utc(zeit: datetime | None) -> datetime:
    """``now`` by default; naive times (SQLite drops the zone) count as UTC."""
    if zeit is None:
        return datetime.now(timezone.utc)
    return zeit if zeit.tzinfo is not None else zeit.replace(tzinfo=timezone.utc)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _invalidate_session(user_id: int) -> None:
    from src.routers.users import _invalidate_session_cache

    _invalidate_session_cache(user_id)


async def _ist_root(db: AsyncSession, user_id: int) -> bool:
    return bool(
        (await db.execute(select(User.is_superadmin).where(User.id == user_id))).scalars().first()
    )


async def _mitgliedschaften(db: AsyncSession, user_id: int, org_id: int) -> list[UserOrganization]:
    return list(
        (
            await db.execute(
                select(UserOrganization)
                .where(UserOrganization.user_id == user_id, UserOrganization.org_id == org_id)
                .order_by(UserOrganization.id)
            )
        ).scalars().all()
    )


def _rang(role_id: int | None) -> Rolle:
    return _ROLLE_ZU_ROLE_ID.get(role_id or 0, Rolle.TEILNEHMEND)


async def _rolle_nach_id(db: AsyncSession, user_id: int, org_id: int) -> Rolle | None:
    if await _ist_root(db, user_id):
        return Rolle.ROOT
    mitgliedschaften = await _mitgliedschaften(db, user_id, org_id)
    if not mitgliedschaften:
        return None
    return min(_rang(m.role_id) for m in mitgliedschaften)


async def rolle_von(db: AsyncSession, user: Person, org_id: int) -> Rolle | None:
    """The person's role in this provider; ``None`` means: not a member (and not Root)."""
    return await _rolle_nach_id(db, user.id, org_id)


async def _darf_verwalten(db: AsyncSession, akteur_id: int, org_id: int) -> Rolle:
    """The role with which the signed-in person manages this provider, else ``Verweigert``.

    The provider's two-factor and sign-in rules apply as on the course page: LearnHouse's own 403
    (``HTTPException``) with its machine-readable code. They judge the session of the current request,
    so ``akteur_id`` must be the person who sent it."""
    rolle = await _rolle_nach_id(db, akteur_id, org_id)
    if rolle not in _VERWALTEN:
        raise Verweigert()
    await enforce_org_mfa(akteur_id, org_id, db)  # despite its name: both rules; Root is exempt
    return rolle


@dataclass(frozen=True)
class Bereich:
    """What a person manages at a provider: everything by her role, or else the courses she leads."""

    rolle: Rolle
    geleitet: frozenset[str]  # ``course_uuid``

    @property
    def alles(self) -> bool:
        return self.rolle in _VERWALTEN

    @property
    def darf_leitung(self) -> bool:
        """Give and take leads, as ``leitung_geben`` has it."""
        return self.rolle in (Rolle.ROOT, Rolle.ADMIN)

    def umfasst(self, course_uuid: str) -> bool:
        return self.alles or course_uuid in self.geleitet

    def darf_einstellen(self, course_uuid: str) -> bool:
        """Choose the course's visibility, as ``darf_kurs_einstellen`` has it."""
        return self.darf_leitung or course_uuid in self.geleitet


async def verwaltungsbereich(db: AsyncSession, akteur_id: int, org_id: int) -> Bereich:
    """``_darf_verwalten`` that also admits whoever leads a course of the provider."""
    from src.services.learning.kursleitung import geleitete_kurse  # imports this module

    rolle = await _rolle_nach_id(db, akteur_id, org_id)
    if rolle is None:
        raise Verweigert()
    bereich = Bereich(rolle=rolle, geleitet=frozenset(await geleitete_kurse(db, akteur_id, org_id)))
    if not bereich.alles and not bereich.geleitet:
        raise Verweigert()
    await enforce_org_mfa(akteur_id, org_id, db)
    return bereich


async def _darf_kurs_verwalten(db: AsyncSession, akteur_id: int, org_id: int, course_uuid: str) -> None:
    if not (await verwaltungsbereich(db, akteur_id, org_id)).umfasst(course_uuid):
        raise Verweigert()


async def _verwalten_beginnen(db: AsyncSession, akteur_id: int, org_id: int) -> Rolle:
    """``_darf_verwalten`` for a change that depends on who is a member: locks the provider, then asks again."""
    from src.services.learning.austritt import anbieter_sperren  # imports this module

    await _darf_verwalten(db, akteur_id, org_id)
    await anbieter_sperren(db, org_id)
    return await _darf_verwalten(db, akteur_id, org_id)


def _neuer_link(
    *, art: str, org_id: int, akteur_id: int, jetzt: datetime, gruppe_id: int | None = None
) -> tuple[LearningLink, str]:
    token = secrets.token_urlsafe(32)
    link = LearningLink(
        token_sha256=_hash(token),
        art=art,
        org_id=org_id,
        gruppe_id=gruppe_id,
        erstellt_von=akteur_id,
        erstellt_am=jetzt,
        laeuft_ab=None if art == "gruppe" else jetzt + LINK_GUELTIG,
    )
    return link, token


async def link_erzeugen(
    db: AsyncSession,
    akteur: Person,
    art: str,
    org_id: int,
    gruppe_id: int | None = None,
    jetzt: datetime | None = None,
) -> tuple[LearningLink, str]:
    """A new admin link (Root only) or Kursleiter link (Admin, Kursleiter of the provider).

    Group links come only from ``gruppe_anlegen``. Returns the record and the plain token."""
    akteur_id = akteur.id
    if art not in _LINK_ROLLE:
        raise ValueError("unknown link type")
    if art == "gruppe" or gruppe_id is not None:
        raise Verweigert()
    rolle = await _verwalten_beginnen(db, akteur_id, org_id)
    jetzt = _utc(jetzt)
    if art == "admin" and rolle is not Rolle.ROOT:
        raise Verweigert()
    if await db.get(Organization, org_id) is None:
        raise Verweigert()
    link, token = _neuer_link(art=art, org_id=org_id, akteur_id=akteur_id, jetzt=jetzt)
    db.add(link)
    await db.commit()
    await db.refresh(link)
    return link, token


async def gueltiger_link(
    db: AsyncSession, token: str, jetzt: datetime | None = None, frisch: bool = False
) -> tuple[LearningLink, LearningGruppe | None]:
    """The link for this token if it can still be redeemed, else ``LinkUngueltig``.

    ``frisch``: as the database has it now, whatever this session read before."""
    jetzt = _utc(jetzt)
    link = (
        await db.execute(
            select(LearningLink)
            .where(LearningLink.token_sha256 == _hash(token))
            .execution_options(populate_existing=frisch)
        )
    ).scalars().first()
    if link is None:
        raise LinkUngueltig("unbekannt")
    if link.zurueckgezogen_am is not None:
        raise LinkUngueltig("zurueckgezogen")
    if link.laeuft_ab is not None and jetzt >= _utc(link.laeuft_ab):
        raise LinkUngueltig("abgelaufen")
    gruppe = None
    if link.art == "gruppe":
        if link.gruppe_id is not None:
            gruppe = await db.get(LearningGruppe, link.gruppe_id, populate_existing=frisch)
        if gruppe is None:
            raise LinkUngueltig("unbekannt")
        if not gruppe.offen:
            raise LinkUngueltig("gruppe_geschlossen")
    return link, gruppe


async def _link_fuer(
    db: AsyncSession, token: str, user_id: int, jetzt: datetime | None, frisch: bool = False
) -> tuple[LearningLink, LearningGruppe | None]:
    """``gueltiger_link`` for this person: once she was removed from the provider or lowered in it, no
    link created before counts for her."""
    link, gruppe = await gueltiger_link(db, token, jetzt, frisch)
    vermerk = await db.get(LearningEntfernung, (user_id, link.org_id), populate_existing=frisch)
    if vermerk is not None and _utc(vermerk.entfernt_am) >= _utc(link.erstellt_am):
        raise LinkUngueltig("zurueckgezogen")
    return link, gruppe


async def _in_gruppe(db: AsyncSession, gruppe: LearningGruppe, user_id: int) -> bool:
    return (
        await db.execute(
            select(UserGroupUser.id).where(
                UserGroupUser.usergroup_id == gruppe.usergroup_id, UserGroupUser.user_id == user_id
            ).limit(1)
        )
    ).scalars().first() is not None


async def mitglieder_zahlen(db: AsyncSession, usergroup_ids: Collection[int]) -> dict[int, int]:
    """Members per group as ``gruppe_person`` counts them: in its usergroup and in its provider.

    An empty group is missing from the result."""
    zeilen = await db.execute(
        select(UserGroupUser.usergroup_id, func.count(func.distinct(UserGroupUser.user_id)))
        .join(UserGroup, UserGroup.id == UserGroupUser.usergroup_id)
        .join(
            UserOrganization,
            (UserOrganization.user_id == UserGroupUser.user_id) & (UserOrganization.org_id == UserGroup.org_id),
        )
        .where(UserGroupUser.usergroup_id.in_(list(usergroup_ids)))
        .group_by(UserGroupUser.usergroup_id)
    )
    return {int(usergroup_id): int(zahl) for usergroup_id, zahl in zeilen.all()}


async def mitglieder_zahl(db: AsyncSession, gruppe: LearningGruppe) -> int:
    return (await mitglieder_zahlen(db, [gruppe.usergroup_id])).get(gruppe.usergroup_id, 0)


async def gruppen_kapazitaet(
    db: AsyncSession, gruppe: LearningGruppe, kapazitaet: Kapazitaet | None
) -> int | None:
    """Places of the group's canvas from ``kapazitaet``; ``None`` when unknown (no source, no Learning course)."""
    if kapazitaet is None:
        return None
    kurs = await db.get(Course, gruppe.course_id)
    if kurs is None:
        return None
    try:
        course_id = _course_id(kurs)
    except HTTPException:  # not a Learning course
        return None
    return await kapazitaet(course_id)


async def platz_pruefen(
    db: AsyncSession, gruppe: LearningGruppe | None, user_id: int | None, kapazitaet: Kapazitaet | None
) -> None:
    """``LinkUngueltig("voll")`` when a NEW member would join a group that already has as many members
    as its canvas holds. Members (``user_id`` in the group) are never refused; unknown capacity lets in."""
    if gruppe is None or kapazitaet is None:
        return
    if user_id is not None and await _in_gruppe(db, gruppe, user_id):
        return
    hoechstens = await gruppen_kapazitaet(db, gruppe, kapazitaet)
    if hoechstens is not None and await mitglieder_zahl(db, gruppe) >= hoechstens:
        raise LinkUngueltig("voll", hoechstens=hoechstens)


async def link_einloesen(
    db: AsyncSession,
    token: str,
    user: Person,
    jetzt: datetime | None = None,
    kapazitaet: Kapazitaet | None = None,
    neues_konto: bool = False,
) -> Einloesung:
    """Redeem a link: new members get the link's role, members are only ever upgraded.

    A group link also adds the person to the group's ``usergroup``, unless the group is full
    (``kapazitaet``, checked before anything is written).

    A role above Teilnehmende is gained only while the person meets the provider's two-factor and
    sign-in rules (403 as in ``_darf_verwalten``). Leaving and rejoining must not help: the rules hold
    without a membership too, and a fresh one starts no new grace period. Joining as Teilnehmende stays
    open. ``neues_konto``: the account was created for this very link and has neither session nor second
    factor yet, so the rules apply from its first use.

    The slow checks come first. Then the provider is locked, and whatever may have changed meanwhile is
    read again before anything is written."""
    from src.services.learning.austritt import anbieter_sperren  # imports this module

    user_id = user.id
    link, gruppe = await _link_fuer(db, token, user_id, jetzt)
    org_id = link.org_id
    neue_rolle = _LINK_ROLLE[link.art]

    def _hoechste(mitgliedschaften: list[UserOrganization]) -> Rolle:
        return min((_rang(m.role_id) for m in mitgliedschaften), default=Rolle.TEILNEHMEND)

    darf_steigen = neues_konto
    if not neues_konto and neue_rolle < _hoechste(await _mitgliedschaften(db, user_id, org_id)):
        await enforce_org_mfa(user_id, org_id, db, count_join_date=False)
        darf_steigen = True
    await platz_pruefen(db, gruppe, user_id, kapazitaet)

    await anbieter_sperren(db, org_id)
    link, gruppe = await _link_fuer(db, token, user_id, jetzt, frisch=True)
    mitgliedschaften = await _mitgliedschaften(db, user_id, org_id)
    bisher = _hoechste(mitgliedschaften)
    if neue_rolle < bisher and not darf_steigen:  # she left meanwhile; the rules were not checked
        raise HTTPException(status_code=409, detail=GERADE_GEAENDERT)
    jetzt_text = str(datetime.now())
    if not mitgliedschaften:
        db.add(
            UserOrganization(
                user_id=user_id, org_id=org_id, role_id=int(neue_rolle),
                creation_date=jetzt_text, update_date=jetzt_text,
            )
        )
    elif neue_rolle < bisher:
        for mitgliedschaft in mitgliedschaften:
            mitgliedschaft.role_id = int(neue_rolle)
            mitgliedschaft.update_date = jetzt_text

    gruppe_id = course_id = None
    if gruppe is not None:
        gruppe_id = gruppe.id
        usergroup_id = gruppe.usergroup_id
        schon_drin = (
            await db.execute(
                select(UserGroupUser.id).where(
                    UserGroupUser.usergroup_id == usergroup_id, UserGroupUser.user_id == user_id
                )
            )
        ).scalars().first()
        if schon_drin is None:
            db.add(
                UserGroupUser(
                    usergroup_id=usergroup_id, user_id=user_id, org_id=org_id,
                    creation_date=jetzt_text, update_date=jetzt_text,
                )
            )
        kurs = await db.get(Course, gruppe.course_id)
        course_id = _course_id(kurs) if kurs is not None else None

    await db.commit()
    _invalidate_session(user_id)
    rolle = await _rolle_nach_id(db, user_id, org_id)
    if rolle is None:  # cannot happen: the person is a member now (Rolle.ROOT is 0, so no `or`)
        rolle = neue_rolle
    return Einloesung(org_id=org_id, rolle=rolle, gruppe_id=gruppe_id, course_id=course_id)


async def link_zurueckziehen(
    db: AsyncSession, akteur: Person, link_id: int, jetzt: datetime | None = None
) -> None:
    """Withdraw a link (admin links: Root only; others: Admin, Kursleiter of the provider)."""
    akteur_id = akteur.id
    jetzt = _utc(jetzt)
    link = await db.get(LearningLink, link_id)
    if link is None:
        raise Verweigert()
    rolle = await _darf_verwalten(db, akteur_id, link.org_id)
    if link.art == "admin" and rolle is not Rolle.ROOT:
        raise Verweigert()
    if link.zurueckgezogen_am is None:
        link.zurueckgezogen_am = jetzt
        await db.commit()


async def gruppe_anlegen(
    db: AsyncSession,
    akteur: Person,
    org_id: int,
    course_uuid: str,
    name: str,
    jetzt: datetime | None = None,
) -> tuple[LearningGruppe, str]:
    """A group for one course of this provider: ``usergroup``, course resource, group link."""
    from src.services.learning.austritt import anbieter_sperren  # imports this module

    akteur_id = akteur.id
    await _darf_kurs_verwalten(db, akteur_id, org_id, course_uuid)
    await anbieter_sperren(db, org_id)
    await _darf_kurs_verwalten(db, akteur_id, org_id, course_uuid)
    jetzt = _utc(jetzt)
    kurs = (
        await db.execute(
            select(Course).where(Course.course_uuid == course_uuid, Course.org_id == org_id)
        )
    ).scalars().first()
    if kurs is None:
        raise Verweigert()
    try:
        _course_id(kurs)  # only courses with a stable Learning id; checked before any write
    except HTTPException:
        raise Verweigert() from None
    name = name.strip()
    if not name:
        raise ValueError("group name is empty")

    jetzt_text = str(datetime.now())
    usergroup = UserGroup(
        name=name, description="", org_id=org_id, usergroup_uuid=f"usergroup_{uuid4()}",
        creation_date=jetzt_text, update_date=jetzt_text,
    )
    db.add(usergroup)
    await db.flush()
    db.add(
        UserGroupResource(
            usergroup_id=usergroup.id, resource_uuid=kurs.course_uuid, org_id=org_id,
            creation_date=jetzt_text, update_date=jetzt_text,
        )
    )
    gruppe = LearningGruppe(
        usergroup_id=usergroup.id, course_id=kurs.id, offen=True, erstellt_von=akteur_id,
        erstellt_am=jetzt,
    )
    db.add(gruppe)
    await db.flush()
    link, token = _neuer_link(
        art="gruppe", org_id=org_id, akteur_id=akteur_id, jetzt=jetzt, gruppe_id=gruppe.id
    )
    db.add(link)
    await db.commit()
    await db.refresh(gruppe)
    return gruppe, token


async def _gruppe_mit_kurs(db: AsyncSession, gruppe_id: int) -> tuple[LearningGruppe, int, str]:
    """The group, its provider and the ``course_uuid`` of its course."""
    zeile = (
        await db.execute(
            select(LearningGruppe, UserGroup.org_id, Course.course_uuid)
            .join(UserGroup, UserGroup.id == LearningGruppe.usergroup_id)
            .join(Course, Course.id == LearningGruppe.course_id)
            .where(LearningGruppe.id == gruppe_id)
        )
    ).first()
    if zeile is None:
        raise Verweigert()
    return zeile[0], int(zeile[1]), zeile[2]


async def gruppe_schliessen(db: AsyncSession, akteur: Person, gruppe_id: int) -> None:
    """Close a group: its link no longer admits anyone; members keep access."""
    akteur_id = akteur.id
    gruppe, org_id, course_uuid = await _gruppe_mit_kurs(db, gruppe_id)
    await _darf_kurs_verwalten(db, akteur_id, org_id, course_uuid)
    if gruppe.offen:
        gruppe.offen = False
        await db.commit()


async def person_entfernen(
    db: AsyncSession, akteur: Person, org_id: int, user_id: int, jetzt: datetime | None = None
) -> None:
    """Remove a person from the provider, all its groups and courses (as author); ``learning_person`` stays.

    Protection rules: Root cannot be removed, a Kursleiter cannot remove an Admin or whoever leads
    a course of the provider, and the last Admin of a provider stays. A removal note
    (``learning_entfernung``) keeps links created before the removal from readmitting her; a link
    created afterwards does. Whoever removes herself leaves as by ``leave_org``: leading a course does
    not stop her, and there is no note."""
    from src.services.learning.austritt import entfernen_pruefen, mitgliedschaft_beenden  # imports this module

    akteur_id = akteur.id
    await _verwalten_beginnen(db, akteur_id, org_id)
    if await _rolle_nach_id(db, user_id, org_id) is None:
        raise Verweigert()
    selbst = user_id == akteur_id
    await entfernen_pruefen(db, akteur_id, org_id, [user_id], selbst=selbst)

    await mitgliedschaft_beenden(db, user_id, org_id, akteur_id=akteur_id, entfernt=not selbst, jetzt=jetzt)
    await db.commit()
    _invalidate_session(user_id)


@dataclass(frozen=True)
class AnbieterRolle:
    org_id: int
    org_name: str
    slug: str  # the provider's address in the web
    demo: bool  # its courses are never open to all
    rolle: Rolle
    darf_verwalten: bool  # by role or by leading a course there; the provider's sign-in rules aside


@dataclass(frozen=True)
class LinkEintrag:
    """An active link as the administration sees it; the token is never stored or shown."""

    link_id: int
    art: str
    gruppe_id: int | None
    gruppe: str | None
    erstellt_am: datetime
    laeuft_ab: datetime | None
    mitglieder: int | None = None  # group links: members now
    kapazitaet: int | None = None  # group links: places of the canvas, None when unknown


@dataclass(frozen=True)
class KursKurz:
    course_uuid: str
    titel: str


@dataclass(frozen=True)
class BesuchterKurs(KursKurz):
    begonnen_am: datetime


@dataclass(frozen=True)
class PersonEintrag:
    """A person at a provider and her courses there, without e-mail address."""

    user_id: int
    anzeigename: str
    rolle: Rolle | None  # None: visits a course without being a member
    gruppen: list[str]
    leitet: list[KursKurz]
    besucht: list[BesuchterKurs]  # the latest begin first


async def ist_root(db: AsyncSession, user: Person) -> bool:
    """``is_superadmin`` as stored in the database (never taken from a token or the browser)."""
    return await _ist_root(db, user.id)


def _anbieter_rolle(anbieter: Organization, rolle: Rolle, darf_verwalten: bool) -> AnbieterRolle:
    return AnbieterRolle(
        org_id=int(anbieter.id), org_name=anbieter.name, slug=anbieter.slug, demo=bool(anbieter.is_demo),
        rolle=rolle, darf_verwalten=darf_verwalten,
    )


async def rollen_der_person(db: AsyncSession, user: Person) -> list[AnbieterRolle]:
    """The person's role per provider; Root gets every provider as Root."""
    from src.services.learning.kursleitung import anbieter_mit_leitung  # imports this module

    user_id = user.id
    if await _ist_root(db, user_id):
        anbieter = (await db.execute(select(Organization).order_by(Organization.id))).scalars().all()
        return [_anbieter_rolle(o, Rolle.ROOT, True) for o in anbieter]
    rang: dict[int, Rolle] = {}
    anbieter_nach_id: dict[int, Organization] = {}
    for anbieter, role_id in (
        await db.execute(
            select(Organization, UserOrganization.role_id)
            .select_from(UserOrganization)
            .join(Organization, Organization.id == UserOrganization.org_id)
            .where(UserOrganization.user_id == user_id)
        )
    ).all():
        org_id = int(anbieter.id)
        rang[org_id] = min(rang.get(org_id, Rolle.TEILNEHMEND), _rang(role_id))
        anbieter_nach_id[org_id] = anbieter
    mit_leitung = await anbieter_mit_leitung(db, user_id)
    return [
        _anbieter_rolle(anbieter_nach_id[o], rang[o], rang[o] in _VERWALTEN or o in mit_leitung)
        for o in sorted(rang)
    ]


async def aktive_links(
    db: AsyncSession,
    akteur: Person,
    org_id: int,
    jetzt: datetime | None = None,
    kapazitaet: Kapazitaet | None = None,
) -> list[LinkEintrag]:
    """Links of the provider that still admit someone (admin links: shown to Root only; without a role
    at the provider: only the group links of the courses the person leads).

    Group links carry the number of members and, from ``kapazitaet``, how many the canvas holds."""
    akteur_id = akteur.id
    jetzt = _utc(jetzt)
    bereich = await verwaltungsbereich(db, akteur_id, org_id)
    zeilen = (
        await db.execute(
            # The course comes along for ``gruppen_kapazitaet``, which then finds it in the session.
            select(LearningLink, LearningGruppe, UserGroup.name, Course)
            .outerjoin(LearningGruppe, LearningGruppe.id == LearningLink.gruppe_id)
            .outerjoin(UserGroup, UserGroup.id == LearningGruppe.usergroup_id)
            .outerjoin(Course, Course.id == LearningGruppe.course_id)
            .where(LearningLink.org_id == org_id, LearningLink.zurueckgezogen_am.is_(None))
            .order_by(LearningLink.id)
        )
    ).all()
    zahlen = await mitglieder_zahlen(db, [gruppe.usergroup_id for _, gruppe, _, _ in zeilen if gruppe is not None])
    eintraege: list[LinkEintrag] = []
    plaetze: dict[int, int | None] = {}  # per course: one question to learning-mcp per listing
    for link, gruppe, gruppenname, kurs in zeilen:
        if link.laeuft_ab is not None and jetzt >= _utc(link.laeuft_ab):
            continue
        if link.art == "gruppe" and (gruppe is None or not gruppe.offen):
            continue
        if link.art == "admin" and bereich.rolle is not Rolle.ROOT:
            continue
        if not bereich.alles and (kurs is None or not bereich.umfasst(kurs.course_uuid)):
            continue
        mitglieder = hoechstens = None
        if gruppe is not None:
            mitglieder = zahlen.get(gruppe.usergroup_id, 0)
            if gruppe.course_id not in plaetze:
                plaetze[gruppe.course_id] = await gruppen_kapazitaet(db, gruppe, kapazitaet)
            hoechstens = plaetze[gruppe.course_id]
        eintraege.append(
            LinkEintrag(
                link_id=int(link.id), art=link.art, gruppe_id=link.gruppe_id, gruppe=gruppenname,
                erstellt_am=_utc(link.erstellt_am),
                laeuft_ab=_utc(link.laeuft_ab) if link.laeuft_ab is not None else None,
                mitglieder=mitglieder, kapazitaet=hoechstens,
            )
        )
    return eintraege


def _anzeigename(user: User) -> str:
    return f"{user.first_name or ''} {user.last_name or ''}".strip() or user.username


def nach_name(user: User) -> tuple[str, int]:
    return _anzeigename(user).casefold(), int(user.id)


async def nur_zeigbare(db: AsyncSession, abfrage: Select, bereich: Bereich, akteur_id: int, org_id: int) -> Select:
    """A query that returns accounts of the provider (``User``), without the demo's other visitors."""
    if bereich.rolle is not Rolle.ROOT and await is_demo_org(org_id, db):
        return hide_other_visitors(abfrage, akteur_id)
    return abfrage


async def personen_des_anbieters(
    request: Request, db: AsyncSession, akteur: Person, org_id: int
) -> list[PersonEintrag]:
    """Members of the provider with role, Teil-B groups and the courses they lead and visit.

    Courses are named only if the person asking has them in her own list (``sichtbare_kurse``). Without a
    role at the provider she gets those members who visit a course she leads or are in one of its groups,
    and nothing about any other course. Root also gets the visitors who are not members."""
    from src.services.learning.kursleitung import leitungen_im_anbieter  # imports this module
    from src.services.learning.kursverwaltung import sichtbare_kurse  # imports this module

    akteur_id = akteur.id
    bereich = await verwaltungsbereich(db, akteur_id, org_id)
    kurse = [k.kurs for k in await sichtbare_kurse(request, db, akteur_id, org_id, bereich)]
    rang: dict[int, Rolle] = {}
    konten: dict[int, User] = {}
    mitglieder = (
        select(User, UserOrganization.role_id)
        .join(UserOrganization, UserOrganization.user_id == User.id)
        .where(UserOrganization.org_id == org_id)
    )
    for konto, role_id in (
        await db.execute(await nur_zeigbare(db, mitglieder, bereich, akteur_id, org_id))
    ).all():
        konten[int(konto.id)] = konto
        rang[int(konto.id)] = min(rang.get(int(konto.id), Rolle.TEILNEHMEND), _rang(role_id))

    besucht: dict[int, list[BesuchterKurs]] = {}
    nach_id = {int(kurs.id): kurs for kurs in kurse}
    for user_id, course_pk, beginn in await besuche_im_anbieter(db, org_id):
        if (kurs := nach_id.get(course_pk)) is not None:
            besucht.setdefault(user_id, []).append(
                BesuchterKurs(course_uuid=kurs.course_uuid, titel=kurs.name, begonnen_am=beginn)
            )
    if bereich.rolle is Rolle.ROOT:
        fremde = await db.execute(select(User).where(User.id.in_(set(besucht) - set(konten))))
        konten.update({int(konto.id): konto for konto in fremde.scalars().all()})

    leitet: dict[int, set[str]] = {}
    if bereich.alles:
        for course_uuid, konto in (await db.execute(leitungen_im_anbieter(org_id))).all():
            leitet.setdefault(int(konto.id), set()).add(course_uuid)

    gruppen: dict[int, list[str]] = {}
    for user_id, course_pk, gruppenname in (
        await db.execute(
            select(UserGroupUser.user_id, LearningGruppe.course_id, UserGroup.name)
            .join(UserGroup, UserGroup.id == UserGroupUser.usergroup_id)
            .join(LearningGruppe, LearningGruppe.usergroup_id == UserGroup.id)
            .where(UserGroup.org_id == org_id)
        )
    ).all():
        if bereich.alles or course_pk in nach_id:
            gruppen.setdefault(int(user_id), []).append(gruppenname)

    return [
        PersonEintrag(
            user_id=i,
            anzeigename=_anzeigename(konto),
            rolle=Rolle.ROOT if konto.is_superadmin else rang.get(i),
            gruppen=sorted(gruppen.get(i, [])),
            leitet=[KursKurz(course_uuid=k.course_uuid, titel=k.name)
                    for k in kurse if k.course_uuid in leitet.get(i, ())],
            besucht=sorted(besucht.get(i, []), key=lambda b: b.begonnen_am, reverse=True),
        )
        for i, konto in sorted(konten.items(), key=lambda eintrag: nach_name(eintrag[1]))
        if bereich.alles or i in besucht or i in gruppen
    ]


async def _darf_kurs_oeffnen(request: Request, db: AsyncSession, person: PublicUser, course_uuid: str) -> bool:
    """The course page's own check (``get_course``). Only ``HTTPException`` means "no access", which
    includes a provider's sign-in and two-factor rules; any other error is an outage and passes through."""
    try:
        entscheidung = await check_resource_access(
            request, db, person, course_uuid, AccessAction.READ,
            context=AccessContext.DASHBOARD, raise_on_deny=False,
        )
    except HTTPException:
        return False
    return entscheidung.allowed


async def _anbieter_ids(db: AsyncSession, user_id: int) -> set[int]:
    return set(
        (
            await db.execute(select(UserOrganization.org_id).where(UserOrganization.user_id == user_id))
        ).scalars().all()
    )


async def _gruppen_je_kurs(db: AsyncSession, user_id: int, org_ids: set[int]) -> dict[int, list[GruppeKurz]]:
    """The person's learning groups at these providers, by the id of their course."""
    gruppen: dict[int, list[GruppeKurz]] = {}
    for course_pk, gruppe_id, gruppenname in (
        await db.execute(
            select(LearningGruppe.course_id, LearningGruppe.id, UserGroup.name)
            .join(UserGroup, UserGroup.id == LearningGruppe.usergroup_id)
            .join(UserGroupUser, UserGroupUser.usergroup_id == UserGroup.id)
            .where(UserGroupUser.user_id == user_id, UserGroup.org_id.in_(org_ids))
        )
    ).all():
        gruppen.setdefault(int(course_pk), []).append(GruppeKurz(id=int(gruppe_id), name=gruppenname))
    return {course_pk: sorted(liste, key=lambda g: (g.name, g.id)) for course_pk, liste in gruppen.items()}


async def kurse_der_person(
    request: Request, db: AsyncSession, user: Person, org_id: int | None = None
) -> list[KursEintrag]:
    """The one course list: „Kurse“, „Lernen“, the hand-over and the Lern-Hülle all take it from here.

    Candidates are the published courses of her providers and those open to all („alle“) of any provider
    (``org_id`` narrows both down); of these she gets the ones whose course page she may open. Drafts are
    missing for everybody, also for whoever may edit them. A course without a Learning id is listed, but
    hand-over and Hülle have to leave it out.
    ``user`` need not be the person of ``request`` (the Lern-Hülle asks through the service route)."""
    from src.services.learning.kursleitung import geleitete_kurse  # imports this module

    user_id = user.id
    org_ids = await _anbieter_ids(db, user_id)
    if not org_ids:
        return []
    konto = (await db.execute(select(User).where(User.id == user_id))).scalars().first()
    if konto is None:
        return []
    # Root counts only as stored in the database, and the check recognises it only on a ``PublicUser``.
    # One object for all courses: the check keeps its answers per request and per this very object.
    person = PublicUser(**konto.model_dump())

    nur_anbieter = [] if org_id is None else [Course.org_id == org_id]
    fuer_alle = await fuer_alle_lesbare(db, user_id, *nur_anbieter)
    kandidaten = (
        await db.execute(
            select(Course, Organization.org_uuid)
            .join(Organization, Organization.id == Course.org_id)
            .where(Course.published.is_(True), *nur_anbieter)
            .where(Course.org_id.in_(org_ids) | Course.course_uuid.in_(fuer_alle))
            .order_by(Course.name, Course.id)
        )
    ).all()
    await preload_course_access(request, db, person, [kurs for kurs, _ in kandidaten])
    kurse = [
        (kurs, org_uuid)
        for kurs, org_uuid in kandidaten
        if await _darf_kurs_oeffnen(request, db, person, kurs.course_uuid)
    ]
    if not kurse:
        return []

    course_ids = [int(kurs.id) for kurs, _ in kurse]
    sichten = await sichten_von(db, course_ids)
    geleitet = await geleitete_kurse(db, user_id)
    verlaeufe = await verlaeufe_von(db, user_id)
    mit_uebungen = kurse_mit_uebungen((await db.execute(uebungen_abfrage(Course.id.in_(course_ids)))).tuples())
    gruppen = await _gruppen_je_kurs(db, user_id, org_ids)

    eintraege: list[KursEintrag] = []
    for kurs, org_uuid in kurse:
        course_id = kennung_oder_nichts(kurs.course_uuid)
        besucht_am, zuletzt = verlaeufe.get(kurs.id, (None, None))
        eintraege.append(
            KursEintrag(
                course_id=course_id,
                course_uuid=kurs.course_uuid,
                titel=kurs.name,
                beschreibung=kurs.description or "",
                bild=kurs.thumbnail_image or None,
                org_id=int(kurs.org_id),
                org_uuid=org_uuid,
                sichtbarkeit=sichten.get(kurs.id),
                leitet=kurs.course_uuid in geleitet,
                besucht_am=besucht_am,
                zuletzt=zuletzt,
                hat_uebungen=kurs.id in mit_uebungen,
                gruppen=gruppen.get(kurs.id, []),
            )
        )
    return eintraege


async def verwaltbare_kurse(db: AsyncSession, user: Person) -> list[VerwaltbarerKurs]:
    """Courses the administration offers for a new group, by the rights check of ``gruppe_anlegen``.

    Learning courses that are published or assigned to one of the person's groups, without the course page's
    check: a Kursleiter may add a group to a private course she cannot open. Only providers the person
    belongs to, also for Root; where she has no role, only the courses she leads."""
    user_id = user.id
    bereiche: dict[int, Bereich] = {}
    for org_id in await _anbieter_ids(db, user_id):
        try:
            bereiche[org_id] = await verwaltungsbereich(db, user_id, org_id)
        except (Verweigert, HTTPException):  # no right, or this provider's sign-in rule: only its courses drop out
            continue
    in_gruppen = list(await _gruppen_je_kurs(db, user_id, set(bereiche)))
    kurse = (
        await db.execute(
            select(Course)
            .where(Course.org_id.in_(set(bereiche)))
            .where(Course.published.is_(True) | Course.id.in_(in_gruppen))
            .order_by(Course.name, Course.id)
        )
    ).scalars().all()
    return [
        VerwaltbarerKurs(course_uuid=kurs.course_uuid, titel=kurs.name, org_id=int(kurs.org_id))
        for kurs in kurse
        if bereiche[kurs.org_id].umfasst(kurs.course_uuid) and kennung_oder_nichts(kurs.course_uuid) is not None
    ]


async def gruppe_person(db: AsyncSession, gruppe_id: int, user: Person) -> GruppePerson | None:
    """Is ``user`` a member of the group? ``None`` for an unknown group.

    Member means a ``usergroup_user`` row plus a ``userorganization`` row in the group's provider,
    whether or not the group is still open."""
    zeile = (
        await db.execute(
            select(LearningGruppe, UserGroup.name, UserGroup.org_id)
            .join(UserGroup, UserGroup.id == LearningGruppe.usergroup_id)
            .where(LearningGruppe.id == gruppe_id)
        )
    ).first()
    if zeile is None:
        return None
    gruppe, gruppenname, org_id = zeile
    kurs = await db.get(Course, gruppe.course_id)
    if kurs is None:
        return None
    try:
        course_id = _course_id(kurs)
    except HTTPException:  # not a Learning course
        return None
    eintrag = (
        await db.execute(
            select(UserGroupUser.id)
            .where(UserGroupUser.usergroup_id == gruppe.usergroup_id, UserGroupUser.user_id == user.id)
            .limit(1)
        )
    ).scalars().first()
    # LearnHouse's own removal drops only the userorganization row: belonging to the provider counts too.
    im_anbieter = (
        await db.execute(
            select(UserOrganization.id)
            .where(UserOrganization.user_id == user.id, UserOrganization.org_id == org_id)
            .limit(1)
        )
    ).scalars().first()
    konto = await db.get(User, user.id)
    return GruppePerson(
        mitglied=eintrag is not None and im_anbieter is not None, offen=bool(gruppe.offen), course_id=course_id,
        gruppe_name=gruppenname, anzeigename=_anzeigename(konto) if konto is not None else None,
    )
