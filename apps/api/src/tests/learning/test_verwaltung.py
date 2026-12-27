"""Teil B: roles, protection rules, invitation links and groups (service layer)."""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException, Request
from sqlalchemy import func, select

from src.db.courses.courses import Course
from src.db.learning.teil_b import LearningGruppe, LearningLink, LearningPerson
from src.db.resource_authors import ResourceAuthor, ResourceAuthorshipEnum, ResourceAuthorshipStatusEnum
from src.db.roles import Role, RoleTypeEnum
from src.db.user_organizations import UserOrganization
from src.db.usergroup_resources import UserGroupResource
from src.db.usergroup_user import UserGroupUser
from src.db.usergroups import UserGroup
from src.db.users import PublicUser, User
from src.services.courses.courses import get_course
from src.services.learning.kurs_kennung import _course_id
from src.services.learning.personen import actor_von
from src.services.learning.verwaltung import (
    GRUPPE_GESCHLOSSEN,
    KEIN_ADMIN_ENTFERNEN,
    LETZTER_ADMIN,
    LINK_ABGELAUFEN,
    LINK_UNBEKANNT,
    LINK_ZURUECKGEZOGEN,
    NICHT_ERLAUBT,
    ROOT_BLEIBT,
    LinkUngueltig,
    Rolle,
    VerwaltbarerKurs,
    Verweigert,
    gruppe_anlegen,
    gruppe_schliessen,
    KursEintrag,
    kurse_der_person,
    link_einloesen,
    link_erzeugen,
    link_zurueckziehen,
    person_entfernen,
    rolle_von,
    verwaltbare_kurse,
)

pytestmark = pytest.mark.asyncio

T0 = datetime(2026, 11, 10, 12, 0, tzinfo=timezone.utc)


async def _rolle_anlegen(db, org, role_id: int, name: str) -> None:
    now = str(datetime.now())
    db.add(Role(id=role_id, name=name, org_id=org.id, role_type=RoleTypeEnum.TYPE_ORGANIZATION,
                role_uuid=f"role_{name.lower()}", rights={}, creation_date=now, update_date=now))
    await db.commit()


@pytest.fixture
async def rollen(db, org):
    await _rolle_anlegen(db, org, 1, "Admin")
    await _rolle_anlegen(db, org, 3, "Instructor")
    await _rolle_anlegen(db, org, 4, "User")


async def _konto(db, user_id: int, name: str, *, org_id: int | None = None, role_id: int | None = None,
                 superadmin: bool = False) -> PublicUser:
    now = str(datetime.now())
    db.add(User(id=user_id, username=name, first_name=name, last_name="Test", email=f"{name}@example.com",
                password="hashed_password", user_uuid=f"user_{name}", is_superadmin=superadmin,
                creation_date=now, update_date=now))
    await db.commit()
    if org_id is not None:
        db.add(UserOrganization(user_id=user_id, org_id=org_id, role_id=role_id,
                                creation_date=now, update_date=now))
        await db.commit()
    return PublicUser(id=user_id, username=name, first_name=name, last_name="Test",
                      email=f"{name}@example.com", user_uuid=f"user_{name}", is_superadmin=superadmin)


@pytest.fixture
async def org2(other_org):
    return other_org


@pytest.fixture
async def leute(db, org, org2, rollen) -> dict[str, PublicUser]:
    return {
        "root": await _konto(db, 21, "root-konto", superadmin=True),
        "admin_a": await _konto(db, 22, "admin-a", org_id=org.id, role_id=1),
        "admin_a2": await _konto(db, 23, "admin-a2", org_id=org.id, role_id=1),
        "leiter_a": await _konto(db, 24, "leiter-a", org_id=org.id, role_id=3),
        "person_a": await _konto(db, 25, "person-a", org_id=org.id, role_id=4),
        "leiter_b": await _konto(db, 26, "leiter-b", org_id=org2.id, role_id=3),
        "neu": await _konto(db, 30, "person-b"),
        "neu2": await _konto(db, 31, "person-c"),
    }


async def _kurs(db, course_id: int, org_id: int, name: str, nummer: int, *, published: bool,
                public: bool = False) -> Course:
    now = str(datetime.now())
    kurs = Course(id=course_id, name=name, public=public, published=published, open_to_contributors=False,
                  org_id=org_id, course_uuid=f"course_00000000-0000-4000-8000-{nummer:012d}",
                  creation_date=now, update_date=now)
    db.add(kurs)
    await db.commit()
    await db.refresh(kurs)
    return kurs


@pytest.fixture
async def kurs_a(db, org) -> Course:
    return await _kurs(db, 101, org.id, "Kurs A", 1, published=True)


@pytest.fixture
async def kurs_intern(db, org) -> Course:
    return await _kurs(db, 102, org.id, "Kurs Intern", 2, published=False)


@pytest.fixture
async def kurs_entwurf(db, org) -> Course:
    return await _kurs(db, 103, org.id, "Kurs Entwurf", 3, published=False)


@pytest.fixture
async def kurs_gruppe(db, org) -> Course:
    """Published but private: with a group, only its members may open the course page."""
    return await _kurs(db, 104, org.id, "Kurs Gruppe", 5, published=True)


@pytest.fixture
async def kurs_b(db, org2) -> Course:
    return await _kurs(db, 201, org2.id, "Kurs B", 4, published=True)


async def _anzahl(db, model) -> int:
    return (await db.execute(select(func.count()).select_from(model))).scalar_one()


async def _in_gruppe(db, user_id: int, gruppe: LearningGruppe) -> bool:
    return (await db.execute(select(UserGroupUser).where(
        UserGroupUser.user_id == user_id, UserGroupUser.usergroup_id == gruppe.usergroup_id
    ))).scalars().first() is not None


async def test_rolle_von(db, org, org2, leute) -> None:
    assert await rolle_von(db, leute["root"], org.id) is Rolle.ROOT
    assert await rolle_von(db, leute["root"], org2.id) is Rolle.ROOT
    assert await rolle_von(db, leute["admin_a"], org.id) is Rolle.ADMIN
    assert await rolle_von(db, leute["leiter_a"], org.id) is Rolle.KURSLEITER
    assert await rolle_von(db, leute["person_a"], org.id) is Rolle.TEILNEHMEND
    assert await rolle_von(db, leute["person_a"], org2.id) is None
    assert await rolle_von(db, leute["neu"], org.id) is None


async def test_schutzregeln(db, org, leute) -> None:
    root, admin_a, admin_a2, leiter_a = leute["root"], leute["admin_a"], leute["admin_a2"], leute["leiter_a"]

    with pytest.raises(Verweigert, match=ROOT_BLEIBT) as e:
        await person_entfernen(db, admin_a, org.id, root.id)
    assert e.value.text == "Das Root-Konto kann nicht entfernt werden."
    with pytest.raises(Verweigert) as e:
        await person_entfernen(db, leiter_a, org.id, admin_a.id)
    assert e.value.text == "Kursleiter können keine Admins entfernen."
    assert await rolle_von(db, admin_a, org.id) is Rolle.ADMIN

    await person_entfernen(db, admin_a, org.id, admin_a2.id)
    assert await rolle_von(db, admin_a2, org.id) is None

    with pytest.raises(Verweigert) as e:
        await person_entfernen(db, root, org.id, admin_a.id)
    assert e.value.text == "Der letzte Admin eines Anbieters kann nicht entfernt werden."
    with pytest.raises(Verweigert, match=LETZTER_ADMIN):
        await person_entfernen(db, admin_a, org.id, admin_a.id)
    assert await rolle_von(db, admin_a, org.id) is Rolle.ADMIN

    # A Kursleiter may remove Kursleiter and Teilnehmende of the own provider.
    await person_entfernen(db, leiter_a, org.id, leute["person_a"].id)
    assert await rolle_von(db, leute["person_a"], org.id) is None
    assert KEIN_ADMIN_ENTFERNEN == "Kursleiter können keine Admins entfernen."


async def test_teilnehmende_duerfen_nichts_verwalten(db, org, leute, kurs_a) -> None:
    person_a = leute["person_a"]
    for aufruf in (lambda: person_entfernen(db, person_a, org.id, leute["leiter_a"].id),
                   lambda: gruppe_anlegen(db, person_a, org.id, kurs_a.course_uuid, "G"),
                   lambda: link_erzeugen(db, person_a, "kursleiter", org.id),
                   lambda: person_entfernen(db, leute["neu"], org.id, person_a.id)):
        with pytest.raises(Verweigert) as e:
            await aufruf()
        assert e.value.text == NICHT_ERLAUBT == "Nicht erlaubt."
    assert await _anzahl(db, LearningLink) == await _anzahl(db, LearningGruppe) == 0
    assert await rolle_von(db, leute["leiter_a"], org.id) is Rolle.KURSLEITER


async def test_rechte_nur_im_eigenen_anbieter(db, org, org2, leute, kurs_a, kurs_b) -> None:
    leiter_a, leiter_b, person_a = leute["leiter_a"], leute["leiter_b"], leute["person_a"]
    gruppe, _ = await gruppe_anlegen(db, leiter_a, org.id, kurs_a.course_uuid, "Montag")
    link, _ = await link_erzeugen(db, leiter_a, "kursleiter", org.id, jetzt=T0)
    gruppen_vorher, links_vorher = await _anzahl(db, UserGroup), await _anzahl(db, LearningLink)

    for aufruf in (lambda: person_entfernen(db, leiter_b, org.id, person_a.id),
                   lambda: gruppe_anlegen(db, leiter_b, org.id, kurs_a.course_uuid, "G"),
                   lambda: gruppe_anlegen(db, leiter_a, org.id, kurs_b.course_uuid, "G"),
                   lambda: gruppe_anlegen(db, leiter_b, org2.id, kurs_a.course_uuid, "G"),
                   lambda: link_erzeugen(db, leiter_b, "kursleiter", org.id),
                   lambda: link_zurueckziehen(db, leiter_b, link.id),
                   lambda: gruppe_schliessen(db, leiter_b, gruppe.id)):
        with pytest.raises(Verweigert):
            await aufruf()

    assert await rolle_von(db, person_a, org.id) is Rolle.TEILNEHMEND
    assert await _anzahl(db, UserGroup) == gruppen_vorher
    assert await _anzahl(db, LearningLink) == links_vorher
    await db.refresh(link)
    await db.refresh(gruppe)
    assert link.zurueckgezogen_am is None and gruppe.offen is True


async def test_root_darf_in_jedem_anbieter(db, org2, leute, kurs_b) -> None:
    root = leute["root"]
    gruppe, _ = await gruppe_anlegen(db, root, org2.id, kurs_b.course_uuid, "Dienstag")
    link, _ = await link_erzeugen(db, root, "kursleiter", org2.id)
    await link_zurueckziehen(db, root, link.id)
    await gruppe_schliessen(db, root, gruppe.id)
    await person_entfernen(db, root, org2.id, leute["leiter_b"].id)

    assert await rolle_von(db, leute["leiter_b"], org2.id) is None
    await db.refresh(gruppe)
    assert gruppe.offen is False


async def test_link_einloesen_faelle(db, org, leute, kurs_a) -> None:
    admin_a, person_a, neu, neu2 = leute["admin_a"], leute["person_a"], leute["neu"], leute["neu2"]
    link, t = await link_erzeugen(db, admin_a, "kursleiter", org.id, jetzt=T0)

    eingeloest = await link_einloesen(db, t, neu, jetzt=T0 + timedelta(days=6, hours=23))
    assert eingeloest.rolle is Rolle.KURSLEITER
    assert (eingeloest.org_id, eingeloest.gruppe_id, eingeloest.course_id) == (org.id, None, None)
    assert await rolle_von(db, neu, org.id) is Rolle.KURSLEITER

    with pytest.raises(LinkUngueltig) as e:
        await link_einloesen(db, t, neu2, jetzt=T0 + timedelta(days=7, seconds=1))
    assert e.value.text == "Dieser Einladungslink ist abgelaufen." == LINK_ABGELAUFEN
    assert e.value.grund == "abgelaufen"
    assert await rolle_von(db, neu2, org.id) is None
    # Also an existing member: the expired link changes nothing.
    with pytest.raises(LinkUngueltig, match=LINK_ABGELAUFEN):
        await link_einloesen(db, t, person_a, jetzt=T0 + timedelta(days=8))
    assert await rolle_von(db, person_a, org.id) is Rolle.TEILNEHMEND

    # An admin is never downgraded by a Kursleiter link.
    assert (await link_einloesen(db, t, admin_a, jetzt=T0)).rolle is Rolle.ADMIN
    assert await rolle_von(db, admin_a, org.id) is Rolle.ADMIN

    # Withdrawn: own message, no membership, no change for members.
    await link_zurueckziehen(db, admin_a, link.id, jetzt=T0 + timedelta(hours=1))
    with pytest.raises(LinkUngueltig) as e:
        await link_einloesen(db, t, neu2, jetzt=T0 + timedelta(hours=2))
    assert (e.value.grund, e.value.text) == ("zurueckgezogen", "Dieser Einladungslink wurde zurückgezogen.")
    assert e.value.text == LINK_ZURUECKGEZOGEN
    with pytest.raises(LinkUngueltig, match=LINK_ZURUECKGEZOGEN):
        await link_einloesen(db, t, person_a, jetzt=T0 + timedelta(hours=2))
    assert await rolle_von(db, neu2, org.id) is None
    assert await rolle_von(db, person_a, org.id) is Rolle.TEILNEHMEND

    # Unknown token.
    with pytest.raises(LinkUngueltig) as e:
        await link_einloesen(db, "gibt-es-nicht", neu2, jetzt=T0)
    assert (e.value.grund, e.value.text) == ("unbekannt", "Diesen Einladungslink gibt es nicht.")
    assert e.value.text == LINK_UNBEKANNT
    assert await rolle_von(db, neu2, org.id) is None

    # Closed group.
    gruppe, gt = await gruppe_anlegen(db, admin_a, org.id, kurs_a.course_uuid, "Montag", jetzt=T0)
    await gruppe_schliessen(db, admin_a, gruppe.id)
    with pytest.raises(LinkUngueltig) as e:
        await link_einloesen(db, gt, neu2, jetzt=T0)
    assert (e.value.grund, e.value.text) == ("gruppe_geschlossen", "Diese Gruppe ist geschlossen.")
    assert e.value.text == GRUPPE_GESCHLOSSEN
    assert await rolle_von(db, neu2, org.id) is None
    assert not await _in_gruppe(db, neu2.id, gruppe)


async def test_root_bleibt_root_beim_einloesen(db, org, leute) -> None:
    _, t = await link_erzeugen(db, leute["admin_a"], "kursleiter", org.id, jetzt=T0)
    assert (await link_einloesen(db, t, leute["root"], jetzt=T0)).rolle is Rolle.ROOT


async def test_link_stuft_nur_herauf(db, org, leute) -> None:
    person_a, leiter_a = leute["person_a"], leute["leiter_a"]
    _, t = await link_erzeugen(db, leiter_a, "kursleiter", org.id, jetzt=T0)

    assert (await link_einloesen(db, t, person_a, jetzt=T0)).rolle is Rolle.KURSLEITER
    assert await rolle_von(db, person_a, org.id) is Rolle.KURSLEITER
    mitgliedschaften = (await db.execute(select(UserOrganization).where(
        UserOrganization.user_id == person_a.id, UserOrganization.org_id == org.id))).scalars().all()
    assert [m.role_id for m in mitgliedschaften] == [3]


async def test_gruppen_link_macht_mitglied_und_nennt_kurs(db, org, leute, kurs_a) -> None:
    leiter_a, person_neu = leute["leiter_a"], leute["neu"]
    g, t = await gruppe_anlegen(db, leiter_a, org.id, kurs_a.course_uuid, "Montag", jetzt=T0)

    e = await link_einloesen(db, t, person_neu, jetzt=T0 + timedelta(days=30))
    assert e.gruppe_id == g.id and e.course_id == _course_id(kurs_a)
    assert e.course_id == kurs_a.course_uuid.removeprefix("course_")
    assert e.rolle is Rolle.TEILNEHMEND and e.org_id == org.id
    assert await _in_gruppe(db, person_neu.id, g)

    # Redeeming twice keeps one group membership; a Kursleiter keeps the role.
    await link_einloesen(db, t, person_neu, jetzt=T0)
    assert (await link_einloesen(db, t, leiter_a, jetzt=T0)).rolle is Rolle.KURSLEITER
    zeilen = (await db.execute(select(UserGroupUser).where(
        UserGroupUser.usergroup_id == g.usergroup_id))).scalars().all()
    assert sorted(z.user_id for z in zeilen) == [leiter_a.id, person_neu.id]

    usergroup = await db.get(UserGroup, g.usergroup_id)
    assert usergroup.name == "Montag" and usergroup.org_id == org.id
    ressourcen = (await db.execute(select(UserGroupResource.resource_uuid).where(
        UserGroupResource.usergroup_id == g.usergroup_id))).scalars().all()
    assert ressourcen == [kurs_a.course_uuid]
    assert g.course_id == kurs_a.id and g.offen is True and g.erstellt_von == leiter_a.id
    link = (await db.execute(select(LearningLink).where(LearningLink.gruppe_id == g.id))).scalars().one()
    assert (link.art, link.org_id, link.laeuft_ab) == ("gruppe", org.id, None)


async def test_nur_root_erzeugt_admin_links(db, org, leute) -> None:
    for akteur in (leute["admin_a"], leute["leiter_a"], leute["person_a"]):
        with pytest.raises(Verweigert):
            await link_erzeugen(db, akteur, "admin", org.id)
    with pytest.raises(Verweigert):
        await link_erzeugen(db, leute["admin_a"], "gruppe", org.id)
    assert await _anzahl(db, LearningLink) == 0

    link, t = await link_erzeugen(db, leute["root"], "admin", org.id, jetzt=T0)
    assert link.art == "admin" and link.erstellt_von == leute["root"].id
    assert link.laeuft_ab.replace(tzinfo=timezone.utc) == T0 + timedelta(days=7)
    with pytest.raises(Verweigert):
        await link_zurueckziehen(db, leute["admin_a"], link.id)
    assert (await link_einloesen(db, t, leute["neu"], jetzt=T0)).rolle is Rolle.ADMIN
    assert await rolle_von(db, leute["neu"], org.id) is Rolle.ADMIN


async def test_token_wird_nur_als_hash_gespeichert(db, org, leute) -> None:
    link, t = await link_erzeugen(db, leute["admin_a"], "kursleiter", org.id)
    assert link.token_sha256 == hashlib.sha256(t.encode()).hexdigest() and t not in repr(link.__dict__)
    assert len(t) >= 43
    gespeichert = (await db.execute(select(LearningLink))).scalars().one()
    assert t not in repr(gespeichert.__dict__)


def _titel(kurse: list[KursEintrag] | list[VerwaltbarerKurs]) -> list[str]:
    return [k.titel for k in kurse]


def _request() -> Request:
    """A request of its own, so no answer of the access check carries over."""
    return Request({"type": "http", "method": "GET", "path": "/", "headers": [], "query_string": b""})


async def _mitglied(db, user_id: int, org_id: int, role_id: int = 4) -> None:
    now = str(datetime.now())
    db.add(UserOrganization(user_id=user_id, org_id=org_id, role_id=role_id, creation_date=now, update_date=now))
    await db.commit()


async def test_kurse_der_person(
    db, org, org2, leute, kurs_a, kurs_gruppe, kurs_entwurf, kurs_b, mock_request
) -> None:
    person_a, leiter_a = leute["person_a"], leute["leiter_a"]
    g, t = await gruppe_anlegen(db, leiter_a, org.id, kurs_gruppe.course_uuid, "Montag")
    await link_einloesen(db, t, person_a)

    kurse = await kurse_der_person(mock_request, db, person_a)
    assert [(k.course_id, k.course_uuid, k.titel, [(x.id, x.name) for x in k.gruppen]) for k in kurse] == [
        (_course_id(kurs_a), kurs_a.course_uuid, "Kurs A", []),
        (_course_id(kurs_gruppe), kurs_gruppe.course_uuid, "Kurs Gruppe", [(g.id, "Montag")]),
    ]
    # Another provider's courses are never listed; without a group, unpublished stays hidden.
    assert [k.org_id for k in kurse] == [org.id, org.id]
    kurse_b = await kurse_der_person(mock_request, db, leute["leiter_b"])
    assert [(k.titel, k.org_id) for k in kurse_b] == [("Kurs B", org2.id)]
    # A Kursleiter outside the group may not open its course either, exactly like on the course page.
    assert _titel(await kurse_der_person(mock_request, db, leiter_a)) == ["Kurs A"]
    assert await kurse_der_person(mock_request, db, leute["neu"]) == []


async def test_privater_kurs_mit_gruppe_nur_fuer_mitglieder(db, org, leute, kurs_gruppe, mock_request) -> None:
    """One request throughout: no answer for one person, or from before joining, is reused."""
    person_a, admin_a, leiter_a = leute["person_a"], leute["admin_a"], leute["leiter_a"]
    assert _titel(await kurse_der_person(mock_request, db, person_a)) == ["Kurs Gruppe"]  # no group yet
    _, token = await gruppe_anlegen(db, leiter_a, org.id, kurs_gruppe.course_uuid, "Montag")
    assert await kurse_der_person(mock_request, db, person_a) == []
    assert _titel(await kurse_der_person(mock_request, db, admin_a)) == ["Kurs Gruppe"]
    assert await kurse_der_person(mock_request, db, person_a) == []
    await link_einloesen(db, token, person_a)
    assert _titel(await kurse_der_person(mock_request, db, person_a)) == ["Kurs Gruppe"]


async def test_unveroeffentlichter_kurs_mit_gruppe_wie_kursseite(db, org, leute, kurs_intern, mock_request) -> None:
    mitglied, admin_a = leute["person_a"], leute["admin_a"]
    _, token = await gruppe_anlegen(db, leute["leiter_a"], org.id, kurs_intern.course_uuid, "Montag")
    await link_einloesen(db, token, mitglied)
    await link_einloesen(db, token, admin_a)
    assert await kurse_der_person(mock_request, db, mitglied) == []
    assert _titel(await kurse_der_person(mock_request, db, admin_a)) == ["Kurs Intern"]


async def test_kursliste_entscheidet_wie_die_kursseite(db, org, leute) -> None:
    """Every candidate (published, or in one of her groups) is listed exactly if ``get_course`` opens it."""
    leiter_a = leute["leiter_a"]
    personen = {
        "root": leute["root"],
        "admin": leute["admin_a"],
        "kursleiter": leiter_a,
        "autor": await _konto(db, 40, "autor-a", org_id=org.id, role_id=4),
        "gruppenmitglied": leute["person_a"],
        "ausserhalb": await _konto(db, 41, "person-aussen", org_id=org.id, role_id=4),
    }
    await _mitglied(db, leute["root"].id, org.id)
    kurse = {
        "privat ohne Gruppe": await _kurs(db, 111, org.id, "Privat ohne Gruppe", 11, published=True),
        "privat mit Gruppe": await _kurs(db, 112, org.id, "Privat mit Gruppe", 12, published=True),
        "oeffentlich mit Gruppe": await _kurs(db, 113, org.id, "Oeffentlich mit Gruppe", 13, published=True,
                                              public=True),
        "unveroeffentlicht mit Gruppe": await _kurs(db, 114, org.id, "Unveroeffentlicht mit Gruppe", 14,
                                                    published=False),
    }
    now = str(datetime.now())
    for kurs in kurse.values():
        db.add(ResourceAuthor(resource_uuid=kurs.course_uuid, user_id=personen["autor"].id,
                              authorship=ResourceAuthorshipEnum.CREATOR,
                              authorship_status=ResourceAuthorshipStatusEnum.ACTIVE,
                              creation_date=now, update_date=now))
    await db.commit()
    # An unpublished course is a candidate only through a group: there everyone but the outsider is a member.
    in_gruppe = {"privat mit Gruppe": ["gruppenmitglied"], "oeffentlich mit Gruppe": ["gruppenmitglied"],
                 "unveroeffentlicht mit Gruppe": [p for p in personen if p != "ausserhalb"]}
    for kursname, mitglieder in in_gruppe.items():
        _, token = await gruppe_anlegen(db, leiter_a, org.id, kurse[kursname].course_uuid, "Montag")
        for name in mitglieder:
            await link_einloesen(db, token, personen[name])

    async def kursseite_offen(person: PublicUser, kurs: Course) -> bool:
        try:
            await get_course(_request(), kurs.course_uuid, person, db)
        except HTTPException:
            return False
        return True

    kandidaten = {(p, k) for p in personen for k, kurs in kurse.items()
                  if kurs.published or p in in_gruppe[k]}
    assert len(kandidaten) == len(personen) * 3 + 5  # all but (ausserhalb, unveroeffentlicht mit Gruppe)
    offen = {(p, k) for p, k in kandidaten if await kursseite_offen(personen[p], kurse[k])}
    namen = {kurs.course_uuid: k for k, kurs in kurse.items()}
    gelistet = {(p, namen[eintrag.course_uuid]) for p, person in personen.items()
                for eintrag in await kurse_der_person(_request(), db, person)}

    assert gelistet == offen
    # Both answers occur, so the comparison cannot hold by listing (or refusing) everything.
    assert kandidaten - offen == {
        ("kursleiter", "privat mit Gruppe"), ("ausserhalb", "privat mit Gruppe"),
        ("kursleiter", "unveroeffentlicht mit Gruppe"), ("gruppenmitglied", "unveroeffentlicht mit Gruppe"),
    }


async def test_verwaltbare_kurse_wie_gruppe_anlegen(
    db, org, org2, leute, kurs_a, kurs_gruppe, kurs_intern, kurs_b, mock_request
) -> None:
    """Whoever may create groups keeps the choice of courses, also of those she may not open herself."""
    root, admin_a, leiter_a, person_a = (leute[n] for n in ("root", "admin_a", "leiter_a", "person_a"))
    ohne_kennung = Course(id=105, name="Kurs ohne Kennung", public=False, published=True, open_to_contributors=False,
                          org_id=org.id, course_uuid="course_alt", creation_date="", update_date="")
    db.add(ohne_kennung)
    await db.commit()
    _, token = await gruppe_anlegen(db, leiter_a, org.id, kurs_gruppe.course_uuid, "Montag")
    await link_einloesen(db, token, person_a)
    _, token_intern = await gruppe_anlegen(db, leiter_a, org.id, kurs_intern.course_uuid, "Intern")

    assert _titel(await kurse_der_person(mock_request, db, leiter_a)) == ["Kurs A"]
    angeboten = await verwaltbare_kurse(db, leiter_a)
    assert [(k.course_uuid, k.titel, k.org_id) for k in angeboten] == [
        (kurs_a.course_uuid, "Kurs A", org.id), (kurs_gruppe.course_uuid, "Kurs Gruppe", org.id)]
    for kurs in angeboten:  # nothing offered that the server then refuses
        await gruppe_anlegen(db, leiter_a, kurs.org_id, kurs.course_uuid, "Dienstag")
    assert _titel(await verwaltbare_kurse(db, admin_a)) == ["Kurs A", "Kurs Gruppe"]
    assert _titel(await verwaltbare_kurse(db, leute["leiter_b"])) == ["Kurs B"]
    assert await verwaltbare_kurse(db, person_a) == await verwaltbare_kurse(db, leute["neu"]) == []

    # Root: the providers she belongs to, as before. An unpublished course only through an own group.
    assert await verwaltbare_kurse(db, root) == []
    await _mitglied(db, root.id, org.id)
    assert _titel(await verwaltbare_kurse(db, root)) == ["Kurs A", "Kurs Gruppe"]
    await link_einloesen(db, token_intern, leiter_a)
    assert _titel(await verwaltbare_kurse(db, leiter_a)) == ["Kurs A", "Kurs Gruppe", "Kurs Intern"]

    # Kursleiter here, Teilnehmende there: only the provider she manages.
    await _mitglied(db, leiter_a.id, org2.id)
    assert _titel(await verwaltbare_kurse(db, leiter_a)) == ["Kurs A", "Kurs Gruppe", "Kurs Intern"]


async def test_filter_nach_organisation(db, org, org2, leute, kurs_a, kurs_b, mock_request) -> None:
    person = leute["person_a"]
    await _mitglied(db, person.id, org2.id)
    assert _titel(await kurse_der_person(mock_request, db, person)) == ["Kurs A", "Kurs B"]
    assert _titel(await kurse_der_person(mock_request, db, person, org_id=org2.id)) == ["Kurs B"]
    assert await kurse_der_person(mock_request, db, person, org_id=9999) == []
    # The filter narrows; it never opens a provider the person does not belong to.
    assert await kurse_der_person(mock_request, db, leute["leiter_b"], org_id=org.id) == []


@pytest.mark.parametrize("regel", [
    "src.services.orgs.mfa_policy.enforce_org_mfa_policy",
    "src.services.orgs.auth_policy.enforce_org_auth_policy",
])
async def test_anmelderegel_eines_anbieters_nimmt_nur_dessen_kurse(
    db, org, org2, leute, kurs_a, kurs_b, mock_request, monkeypatch, regel
) -> None:
    person = leute["person_a"]
    await _mitglied(db, person.id, org2.id)

    async def nur_org2(db_session, user_id, org_id) -> None:
        if org_id == org2.id:
            raise HTTPException(status_code=403, detail={"code": "REGEL"})

    monkeypatch.setattr(regel, nur_org2)
    assert _titel(await kurse_der_person(mock_request, db, person)) == ["Kurs A"]


async def test_anderer_fehler_der_pruefung_laeuft_durch(db, org, leute, kurs_a, mock_request, monkeypatch) -> None:
    """An outage must not look like "no access" (the Lern-Hülle tells the two apart)."""
    async def kaputt(*_args) -> None:
        raise RuntimeError("Datenbank weg")

    monkeypatch.setattr("src.services.orgs.mfa_policy.enforce_org_mfa_policy", kaputt)
    with pytest.raises(RuntimeError):
        await kurse_der_person(mock_request, db, leute["person_a"])


async def test_root_gilt_nur_laut_datenbank(db, org, leute, kurs_gruppe, mock_request) -> None:
    root, person_a = leute["root"], leute["person_a"]
    await _mitglied(db, root.id, org.id)
    await gruppe_anlegen(db, leute["leiter_a"], org.id, kurs_gruppe.course_uuid, "Montag")
    veraltet = root.model_copy(update={"is_superadmin": False})
    behauptet = person_a.model_copy(update={"is_superadmin": True})
    assert _titel(await kurse_der_person(mock_request, db, veraltet)) == ["Kurs Gruppe"]
    assert await kurse_der_person(mock_request, db, behauptet) == []


async def test_entfernte_person_behaelt_zuordnung(db, org, leute, kurs_gruppe, mock_request) -> None:
    person_a, leiter_a = leute["person_a"], leute["leiter_a"]
    kennung = await actor_von(db, person_a)
    g, t = await gruppe_anlegen(db, leiter_a, org.id, kurs_gruppe.course_uuid, "Montag")
    await link_einloesen(db, t, person_a)
    assert await _in_gruppe(db, person_a.id, g)

    await person_entfernen(db, leiter_a, org.id, person_a.id)

    assert await rolle_von(db, person_a, org.id) is None
    assert not await _in_gruppe(db, person_a.id, g)
    assert await kurse_der_person(mock_request, db, person_a) == []
    assert (await db.get(LearningPerson, person_a.id)).actor_id == kennung
    assert await db.get(User, person_a.id) is not None


async def _zeilen(db) -> dict[str, int]:
    return {model.__name__: await _anzahl(db, model)
            for model in (UserOrganization, UserGroupUser, UserGroup, LearningGruppe, LearningLink)}


async def test_entfernte_person_kommt_mit_altem_link_nicht_zurueck(db, org, leute, kurs_intern) -> None:
    person_a, leiter_a, neu = leute["person_a"], leute["leiter_a"], leute["neu"]
    g, gruppen_token = await gruppe_anlegen(db, leiter_a, org.id, kurs_intern.course_uuid, "Montag", jetzt=T0)
    _, leiter_token = await link_erzeugen(db, leiter_a, "kursleiter", org.id, jetzt=T0)
    await link_einloesen(db, gruppen_token, person_a, jetzt=T0)

    await person_entfernen(db, leiter_a, org.id, person_a.id, jetzt=T0 + timedelta(hours=1))
    vorher = await _zeilen(db)

    for token in (gruppen_token, leiter_token):
        with pytest.raises(LinkUngueltig) as e:
            await link_einloesen(db, token, person_a, jetzt=T0 + timedelta(hours=2))
        assert (e.value.grund, e.value.text) == ("zurueckgezogen", LINK_ZURUECKGEZOGEN)
    assert await _zeilen(db) == vorher
    assert await rolle_von(db, person_a, org.id) is None
    assert not await _in_gruppe(db, person_a.id, g)

    # Everyone else keeps using the old group link.
    e = await link_einloesen(db, gruppen_token, neu, jetzt=T0 + timedelta(hours=2))
    assert e.rolle is Rolle.TEILNEHMEND and await _in_gruppe(db, neu.id, g)


async def test_neu_erstellter_link_holt_entfernte_person_zurueck(db, org, leute, kurs_intern) -> None:
    person_a, leiter_a = leute["person_a"], leute["leiter_a"]
    await person_entfernen(db, leiter_a, org.id, person_a.id, jetzt=T0)
    # A second removal only moves the note forward (one note per person and provider).
    _, t = await link_erzeugen(db, leiter_a, "kursleiter", org.id, jetzt=T0 + timedelta(hours=1))
    await link_einloesen(db, t, person_a, jetzt=T0 + timedelta(hours=1))
    await person_entfernen(db, leiter_a, org.id, person_a.id, jetzt=T0 + timedelta(hours=2))
    with pytest.raises(LinkUngueltig, match=LINK_ZURUECKGEZOGEN):
        await link_einloesen(db, t, person_a, jetzt=T0 + timedelta(hours=3))

    g, neuer_token = await gruppe_anlegen(db, leiter_a, org.id, kurs_intern.course_uuid, "Dienstag",
                                          jetzt=T0 + timedelta(hours=3))
    e = await link_einloesen(db, neuer_token, person_a, jetzt=T0 + timedelta(hours=4))
    assert e.rolle is Rolle.TEILNEHMEND and e.gruppe_id == g.id
    assert await rolle_von(db, person_a, org.id) is Rolle.TEILNEHMEND
    assert await _in_gruppe(db, person_a.id, g)


async def test_gruppe_nur_fuer_kurs_mit_learning_kennung(db, org, leute) -> None:
    now = str(datetime.now())
    kaputt = Course(id=104, name="Ohne Kennung", public=False, published=True, open_to_contributors=False,
                    org_id=org.id, course_uuid="course_keine-uuid", creation_date=now, update_date=now)
    db.add(kaputt)
    await db.commit()
    vorher = await _zeilen(db)

    with pytest.raises(Verweigert) as e:
        await gruppe_anlegen(db, leute["leiter_a"], org.id, "course_keine-uuid", "Montag")
    assert e.value.text == NICHT_ERLAUBT
    assert await _zeilen(db) == vorher
    assert await _anzahl(db, UserGroupResource) == 0
