"""Course lead per course: who gives it, who may add contributors, and what leaving a provider ends."""

from __future__ import annotations

import asyncio
from datetime import datetime
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlmodel.ext.asyncio.session import AsyncSession

from src.core.learning_mode import LOCAL_LEARNING_OWNER_EMAIL, LOCAL_LEARNING_OWNER_USERNAME
from src.db.courses.courses import Course
from src.db.learning.kurse import LearningKursProtokoll
from src.db.organizations import Organization
from src.db.resource_authors import ResourceAuthor, ResourceAuthorshipEnum, ResourceAuthorshipStatusEnum
from src.db.user_organizations import UserOrganization
from src.db.users import APITokenUser, PublicUser, User
from src.security.rbac.types import AccessAction
from src.services.admin.admin import remove_user_from_org_admin
from src.services.courses.contributors import (
    add_bulk_course_contributors,
    apply_course_contributor,
    remove_bulk_course_contributors,
    update_course_contributor,
)
from src.services.courses.courses import get_course_user_rights
from src.services.learning.austritt import anbieter_sperren
from src.services.learning.kursleitung import (
    beteiligungen_beenden,
    darf_kurs_einstellen,
    darf_leitung_vergeben,
    geleitete_kurse,
    leitet,
    leitung_geben,
    leitung_nehmen,
    mitglieder_unter,
    ohne_dienstkonto,
)
from src.services.learning.verwaltung import Verweigert, person_entfernen
from src.services.orgs.users import (
    leave_org,
    remove_all_users_from_org,
    remove_batch_users_from_org,
    remove_user_from_org,
)
from src.services.setup.setup import install_default_elements
from src.tests.learning.test_sichtbarkeit import (  # noqa: F401  (fixtures)
    KURS,
    ZWEI_FAKTOR,
    _ohne_sitzungsherkunft,
    _pruefen,
    _regel,
    _request,
    kurs,
)

KURS_B = "course_00000000-0000-4000-8000-000000000002"
PODCAST = "podcast_00000000-0000-4000-8000-000000000003"

CREATOR = ResourceAuthorshipEnum.CREATOR
MAINTAINER = ResourceAuthorshipEnum.MAINTAINER
CONTRIBUTOR = ResourceAuthorshipEnum.CONTRIBUTOR
REPORTER = ResourceAuthorshipEnum.REPORTER
ACTIVE = ResourceAuthorshipStatusEnum.ACTIVE
PENDING = ResourceAuthorshipStatusEnum.PENDING
INACTIVE = ResourceAuthorshipStatusEnum.INACTIVE


@pytest.fixture(autouse=True)
def _ohne_nebenwirkungen():
    """Usage counting, webhooks and the session cache need Redis; all run after the writes tested here."""
    patches = [patch(f"src.services.{modul}.{name}", new_callable=AsyncMock) for modul, name in (
        ("orgs.users", "decrease_feature_usage"), ("orgs.users", "dispatch_webhooks"),
        ("admin.admin", "decrease_feature_usage"), ("admin.admin", "dispatch_webhooks"),
        ("courses.contributors", "dispatch_webhooks"),
    )]
    patches.append(patch("src.routers.users._invalidate_session_cache"))
    for p in patches:
        p.start()
    yield
    for p in patches:
        p.stop()


async def _konto(db, user_id: int, name: str, *mitglied: tuple[int, int], email: str | None = None,
                 superadmin: bool = False) -> PublicUser:
    """An account; ``mitglied`` holds pairs of provider id and role id."""
    now = str(datetime.now())
    email = email or f"{name}@example.com"
    db.add(User(id=user_id, username=name, first_name=name, last_name="Test", email=email, password="x",
                user_uuid=f"user_{name}", is_superadmin=superadmin, creation_date=now, update_date=now))
    await db.commit()
    for org_id, role_id in mitglied:
        db.add(UserOrganization(user_id=user_id, org_id=org_id, role_id=role_id, creation_date=now, update_date=now))
    await db.commit()
    return PublicUser(id=user_id, username=name, first_name=name, last_name="Test", email=email,
                      user_uuid=f"user_{name}", is_superadmin=superadmin)


async def _beteiligt(db, user_id: int, art=CONTRIBUTOR, stand=ACTIVE, uuid: str = KURS) -> None:
    now = str(datetime.now())
    db.add(ResourceAuthor(resource_uuid=uuid, user_id=user_id, authorship=art, authorship_status=stand,
                          creation_date=now, update_date=now))
    await db.commit()


@pytest.fixture
async def leute(db, org, other_org, kurs) -> dict[str, PublicUser]:  # noqa: F811
    """LearnHouse's own roles with their real rights; A (id 1) owns ``kurs``, B (id 2) ``KURS_B``."""
    await install_default_elements(db)
    now = str(datetime.now())
    db.add(Course(id=102, name="Kurs B", public=False, published=True, open_to_contributors=False,
                  org_id=other_org.id, course_uuid=KURS_B, creation_date=now, update_date=now))
    await db.commit()
    leute = {
        "root": await _konto(db, 21, "root-konto", superadmin=True),
        "admin": await _konto(db, 22, "admin-a", (1, 1)),
        "maintainer": await _konto(db, 23, "maintainer-a", (1, 2)),
        "kursleiter": await _konto(db, 24, "kursleiter-a", (1, 3)),
        "leitung": await _konto(db, 25, "leitung-a", (1, 4)),
        "mitwirkend": await _konto(db, 26, "mitwirkend-a", (1, 4)),
        "mitglied": await _konto(db, 27, "mitglied-a", (1, 4)),
        "fremd": await _konto(db, 28, "fremd-b", (2, 4)),
        "admin_b": await _konto(db, 29, "admin-b", (2, 1)),
    }
    await _beteiligt(db, leute["leitung"].id, MAINTAINER)
    await _beteiligt(db, leute["mitwirkend"].id)
    return leute


async def _eintraege(db, user_id: int, uuid: str = KURS) -> list[tuple]:
    zeilen = await db.execute(
        select(ResourceAuthor.authorship, ResourceAuthor.authorship_status)
        .where(ResourceAuthor.user_id == user_id, ResourceAuthor.resource_uuid == uuid)
        .order_by(ResourceAuthor.id)
    )
    return [tuple(z) for z in zeilen.all()]


async def _protokoll(db) -> list[tuple]:
    zeilen = (await db.execute(select(LearningKursProtokoll).order_by(LearningKursProtokoll.id))).scalars().all()
    return [(z.course_id, z.art, z.person_id, z.alt, z.neu, z.akteur_id) for z in zeilen]


async def _aendern(db, wer: PublicUser, ziel: PublicUser, art, stand) -> int:
    """Status of the LearnHouse way of changing a contributor."""
    try:
        await update_course_contributor(_request(), KURS, ziel.id, art, stand, wer, db)
    except HTTPException as fehler:
        return fehler.status_code
    return 200


# --- Giving and taking the lead ---------------------------------------------------------------


@pytest.mark.parametrize("akteur", ["root", "admin"])
async def test_admin_vergibt_an_mitglied(db, leute, kurs, akteur) -> None:  # noqa: F811
    ziel = leute["mitglied"]
    assert await darf_leitung_vergeben(db, leute[akteur].id, kurs.org_id)
    assert not await leitet(db, ziel.id, KURS)

    await leitung_geben(db, leute[akteur], kurs, ziel.id)

    assert await _eintraege(db, ziel.id) == [(MAINTAINER, ACTIVE)]
    assert await leitet(db, ziel.id, KURS)
    assert await geleitete_kurse(db, ziel.id) == {KURS}
    assert await darf_kurs_einstellen(db, ziel.id, kurs)
    assert (await _pruefen(db, ziel, KURS, AccessAction.UPDATE)).allowed

    await leitung_nehmen(db, leute[akteur], kurs, ziel.id)

    assert await _eintraege(db, ziel.id) == []
    assert not await leitet(db, ziel.id, KURS)
    assert not await darf_kurs_einstellen(db, ziel.id, kurs)


async def test_mitwirkende_werden_befoerdert_ohne_zweiten_eintrag(db, leute, kurs) -> None:  # noqa: F811
    await leitung_geben(db, leute["admin"], kurs, leute["mitwirkend"].id)
    assert await _eintraege(db, leute["mitwirkend"].id) == [(MAINTAINER, ACTIVE)]


async def test_ersteller_bleibt_als_herkunft_stehen(db, leute, kurs) -> None:  # noqa: F811
    ziel = leute["mitglied"]
    await _beteiligt(db, ziel.id, CREATOR)
    assert await leitet(db, ziel.id, KURS)

    await leitung_nehmen(db, leute["admin"], kurs, ziel.id)

    assert await _eintraege(db, ziel.id) == [(CONTRIBUTOR, INACTIVE)]
    assert not await leitet(db, ziel.id, KURS)
    assert not (await _pruefen(db, ziel, KURS, AccessAction.UPDATE)).allowed


async def test_herkunft_uebersteht_erneutes_geben_und_nehmen(db, leute, kurs) -> None:  # noqa: F811
    """Whoever created the course keeps an entry without rights; whoever only led it keeps none."""
    admin = leute["admin"]
    dienst = await _konto(db, 40, LOCAL_LEARNING_OWNER_USERNAME, (1, 1), email=LOCAL_LEARNING_OWNER_EMAIL,
                          superadmin=True)
    for wer in (leute["mitglied"], dienst):
        await _beteiligt(db, wer.id, CREATOR)
        await leitung_nehmen(db, admin, kurs, wer.id)
        for _ in range(2):
            await leitung_geben(db, admin, kurs, wer.id)
            assert await _eintraege(db, wer.id) == [(MAINTAINER, ACTIVE)]
            await leitung_nehmen(db, admin, kurs, wer.id)
            assert await _eintraege(db, wer.id) == [(CONTRIBUTOR, INACTIVE)]

    # The trace is that of this course and this person.
    zweiter = Course(id=103, name="Kurs 2", public=False, published=True, open_to_contributors=False, org_id=1,
                     course_uuid="course_00000000-0000-4000-8000-000000000005", creation_date="", update_date="")
    db.add(zweiter)
    await db.commit()
    for wer, wo in ((leute["mitglied"], zweiter), (leute["kursleiter"], kurs)):
        await leitung_geben(db, admin, wo, wer.id)
        await leitung_nehmen(db, admin, wo, wer.id)
        assert await _eintraege(db, wer.id, wo.course_uuid) == []


@pytest.mark.parametrize("zuletzt", ["leitend", "mitwirkend", "herkunft"])
async def test_herkunft_uebersteht_die_liste_der_mitwirkenden(db, leute, kurs, zuletzt) -> None:  # noqa: F811
    """LearnHouse's own list ends the entry of whoever created the course like ``leitung_nehmen`` does."""
    admin, wer = leute["admin"], leute["mitglied"]
    await _beteiligt(db, wer.id, CREATOR)
    await leitung_nehmen(db, admin, kurs, wer.id)
    if zuletzt == "leitend":
        await leitung_geben(db, admin, kurs, wer.id)
    elif zuletzt == "mitwirkend":
        assert await _aendern(db, admin, wer, CONTRIBUTOR, ACTIVE) == 200
    await leitung_geben(db, admin, kurs, leute["kursleiter"].id)
    vorher = len(await _protokoll(db))

    namen = [wer.username, "kursleiter-a", "mitwirkend-a"]
    antwort = await remove_bulk_course_contributors(_request(), KURS, namen, admin, db)

    enden = [leute["kursleiter"].id] if zuletzt != "leitend" else [wer.id, leute["kursleiter"].id]
    assert (await _protokoll(db))[vorher:] == [
        (kurs.id, "leitung", person, "MAINTAINER", None, admin.id) for person in enden
    ]
    assert [e["username"] for e in antwort["successful"]] == namen
    assert await _eintraege(db, wer.id) == [(CONTRIBUTOR, INACTIVE)]
    assert not (await _pruefen(db, wer, KURS, AccessAction.UPDATE)).allowed
    for anderer in ("kursleiter", "mitwirkend"):
        assert await _eintraege(db, leute[anderer].id) == []


async def test_nehmen_laesst_mitwirkende_in_ruhe(db, leute, kurs) -> None:  # noqa: F811
    await leitung_nehmen(db, leute["admin"], kurs, leute["mitwirkend"].id)
    assert await _eintraege(db, leute["mitwirkend"].id) == [(CONTRIBUTOR, ACTIVE)]
    assert await _protokoll(db) == []


async def test_nicht_an_fremde(db, leute, kurs) -> None:  # noqa: F811
    """Not through the service, and not by an Admin on LearnHouse's own way either."""
    fremd = leute["fremd"]
    with pytest.raises(Verweigert):
        await leitung_geben(db, leute["admin"], kurs, fremd.id)
    assert await _eintraege(db, fremd.id) == []

    await _beteiligt(db, fremd.id, stand=PENDING)
    for art in (MAINTAINER, CREATOR):
        assert await _aendern(db, leute["admin"], fremd, art, ACTIVE) == 403
    assert await _eintraege(db, fremd.id) == [(CONTRIBUTOR, PENDING)]


@pytest.mark.parametrize("akteur", ["maintainer", "kursleiter", "leitung", "mitwirkend", "mitglied", "admin_b"])
async def test_role_2_und_3_vergeben_nicht(db, leute, kurs, akteur) -> None:  # noqa: F811
    wer = leute[akteur]
    assert not await darf_leitung_vergeben(db, wer.id, kurs.org_id)
    assert await darf_kurs_einstellen(db, wer.id, kurs) is (akteur == "leitung")
    with pytest.raises(Verweigert):
        await leitung_geben(db, wer, kurs, leute["mitglied"].id)
    with pytest.raises(Verweigert):
        await leitung_nehmen(db, wer, kurs, leute["leitung"].id)
    assert await _eintraege(db, leute["mitglied"].id) == []
    assert await _eintraege(db, leute["leitung"].id) == [(MAINTAINER, ACTIVE)]
    assert await _protokoll(db) == []


async def test_anmelderegel_des_anbieters_gilt(db, leute, kurs) -> None:  # noqa: F811
    await _regel(db, kurs.org_id, ZWEI_FAKTOR)
    with pytest.raises(HTTPException) as fehler:
        await darf_kurs_einstellen(db, leute["leitung"].id, kurs)
    assert fehler.value.status_code == 403
    for aktion in (leitung_geben, leitung_nehmen):
        with pytest.raises(HTTPException) as fehler:
            await aktion(db, leute["admin"], kurs, leute["leitung"].id)
        assert fehler.value.status_code == 403
    assert await _eintraege(db, leute["leitung"].id) == [(MAINTAINER, ACTIVE)]


@pytest.mark.parametrize("art, stand, erwartet", [
    (CREATOR, ACTIVE, True), (MAINTAINER, ACTIVE, True), (CONTRIBUTOR, ACTIVE, False), (REPORTER, ACTIVE, False),
    (CREATOR, INACTIVE, False), (MAINTAINER, PENDING, False),
])
async def test_was_als_leitung_gilt(db, leute, art, stand, erwartet) -> None:
    """The same entry counts for a member only; a former member's left-over entry does not lead."""
    for wer, leitend in (("mitglied", erwartet), ("fremd", False)):
        await _beteiligt(db, leute[wer].id, art, stand)
        assert await leitet(db, leute[wer].id, KURS) is leitend
        assert await geleitete_kurse(db, leute[wer].id) == ({KURS} if leitend else set())


async def test_dienstkonto_ist_keine_leitung(db, leute, kurs) -> None:  # noqa: F811
    dienst = await _konto(db, 40, LOCAL_LEARNING_OWNER_USERNAME, (1, 1), email=LOCAL_LEARNING_OWNER_EMAIL,
                          superadmin=True)
    await _beteiligt(db, dienst.id, CREATOR)
    assert await ohne_dienstkonto(db, [dienst.id, leute["leitung"].id]) == {leute["leitung"].id}
    assert await ohne_dienstkonto(db, []) == set()
    assert not await leitet(db, dienst.id, KURS)
    assert await geleitete_kurse(db, dienst.id) == set()

    await leitung_nehmen(db, leute["admin"], kurs, dienst.id)  # nothing to take
    assert await _eintraege(db, dienst.id) == [(CREATOR, ACTIVE)]

    await leitung_geben(db, leute["admin"], kurs, dienst.id)
    assert await _eintraege(db, dienst.id) == [(MAINTAINER, ACTIVE)]
    assert await leitet(db, dienst.id, KURS)
    assert await geleitete_kurse(db, dienst.id) == {KURS}


async def test_vergeben_steht_im_protokoll(db, leute, kurs) -> None:  # noqa: F811
    """On both ways, and only when the lead really changes."""
    admin, ziel = leute["admin"], leute["mitglied"]
    await leitung_geben(db, admin, kurs, ziel.id)
    await leitung_geben(db, admin, kurs, ziel.id)
    await leitung_nehmen(db, admin, kurs, ziel.id)
    await leitung_nehmen(db, admin, kurs, ziel.id)
    gegeben = (kurs.id, "leitung", ziel.id, None, "MAINTAINER", admin.id)
    genommen = (kurs.id, "leitung", ziel.id, "MAINTAINER", None, admin.id)
    assert await _protokoll(db) == [gegeben, genommen]

    await _beteiligt(db, ziel.id, stand=PENDING)
    assert await _aendern(db, admin, ziel, CONTRIBUTOR, ACTIVE) == 200
    assert await _aendern(db, admin, ziel, MAINTAINER, ACTIVE) == 200
    await remove_bulk_course_contributors(_request(), KURS, [ziel.username], admin, db)
    assert await _protokoll(db) == [gegeben, genommen, gegeben, genommen]


# --- LearnHouse's own ways to a course's contributors -----------------------------------------


@pytest.mark.parametrize("akteur", ["leitung", "maintainer"])
async def test_leitung_gibt_recht_nicht_weiter(db, leute, akteur) -> None:
    wer = leute[akteur]
    for ziel, art, stand in (("mitwirkend", CONTRIBUTOR, ACTIVE), ("mitglied", MAINTAINER, PENDING)):
        if ziel == "mitglied":
            await _beteiligt(db, leute[ziel].id, art, stand)
        for neu, neuer_stand in ((MAINTAINER, ACTIVE), (MAINTAINER, PENDING), (CREATOR, ACTIVE)):
            assert await _aendern(db, wer, leute[ziel], neu, neuer_stand) == 403
        assert await _eintraege(db, leute[ziel].id) == [(art, stand)]

    # Nor may it be taken away.
    await _beteiligt(db, leute["kursleiter"].id, MAINTAINER)
    assert await _aendern(db, wer, leute["kursleiter"], CONTRIBUTOR, ACTIVE) == 403
    antwort = await remove_bulk_course_contributors(_request(), KURS, ["kursleiter-a"], wer, db)
    assert antwort["successful"] == [] and [f["username"] for f in antwort["failed"]] == ["kursleiter-a"]
    assert await _eintraege(db, leute["kursleiter"].id) == [(MAINTAINER, ACTIVE)]


@pytest.mark.parametrize("rolle", [3, 4])
async def test_mitwirkende_tragen_niemanden_ein(db, leute, rolle) -> None:
    """Role 3 may change „its own“ courses, and LearnHouse counts contributors as owners there."""
    wer = await _konto(db, 41, "mitwirkend-neu", (1, rolle))
    await _beteiligt(db, wer.id)
    assert (await _pruefen(db, wer, KURS, AccessAction.UPDATE)).allowed

    for weg in (add_bulk_course_contributors, remove_bulk_course_contributors):
        for name in ("mitglied-a", "mitwirkend-a", "mitwirkend-neu"):
            with pytest.raises(HTTPException) as fehler:
                await weg(_request(), KURS, [name], wer, db)
            assert fehler.value.status_code == 403
    for ziel in (leute["mitwirkend"], wer):
        assert await _aendern(db, wer, ziel, REPORTER, ACTIVE) == 403
    assert await _eintraege(db, leute["mitglied"].id) == []
    assert await _eintraege(db, leute["mitwirkend"].id) == [(CONTRIBUTOR, ACTIVE)]


async def test_rolle_traegt_auch_neben_einem_eintrag_als_mitwirkend(db, leute) -> None:
    """Whoever may change every course of the provider loses nothing by contributing to one."""
    await _beteiligt(db, leute["maintainer"].id)
    antwort = await add_bulk_course_contributors(_request(), KURS, ["mitglied-a"], leute["maintainer"], db)
    assert [e["username"] for e in antwort["successful"]] == ["mitglied-a"]


@pytest.mark.parametrize("art", [CREATOR, MAINTAINER])
async def test_leitung_traegt_nur_mitglieder_als_mitwirkende_ein(db, leute, art) -> None:
    """Existing authors keep this right as long as they are members."""
    wer = await _konto(db, 42, "autorin-a", (1, 4))
    await _beteiligt(db, wer.id, art)
    antwort = await add_bulk_course_contributors(_request(), KURS, ["mitglied-a", "fremd-b"], wer, db)
    assert [e["username"] for e in antwort["successful"]] == ["mitglied-a"]
    assert [e["username"] for e in antwort["failed"]] == ["fremd-b"]
    assert await _aendern(db, wer, leute["mitglied"], CONTRIBUTOR, ACTIVE) == 200
    assert await _eintraege(db, leute["mitglied"].id) == [(CONTRIBUTOR, ACTIVE)]

    # An application from outside cannot be let in either, only turned down.
    await apply_course_contributor(_request(), KURS, leute["fremd"], db)
    assert await _aendern(db, wer, leute["fremd"], CONTRIBUTOR, ACTIVE) == 403
    assert await _aendern(db, wer, leute["fremd"], CONTRIBUTOR, INACTIVE) == 200

    antwort = await remove_bulk_course_contributors(_request(), KURS, ["mitglied-a", "fremd-b"], wer, db)
    assert len(antwort["successful"]) == 2


async def test_alte_leitung_ohne_mitgliedschaft_traegt_niemanden_ein(db, leute) -> None:
    await _beteiligt(db, leute["fremd"].id, MAINTAINER)
    with pytest.raises(HTTPException) as fehler:
        await add_bulk_course_contributors(_request(), KURS, ["mitglied-a"], leute["fremd"], db)
    assert fehler.value.status_code == 403


@pytest.mark.parametrize("akteur", ["root", "admin"])
async def test_admin_kann_weiter_alles_an_beteiligten(db, leute, akteur) -> None:
    admin, ziel = leute[akteur], leute["mitglied"]
    antwort = await add_bulk_course_contributors(_request(), KURS, ["mitglied-a", "fremd-b"], admin, db)
    assert len(antwort["successful"]) == 2
    for art, stand in ((CONTRIBUTOR, ACTIVE), (MAINTAINER, ACTIVE), (REPORTER, INACTIVE), (MAINTAINER, PENDING)):
        assert await _aendern(db, admin, ziel, art, stand) == 200
        assert await _eintraege(db, ziel.id) == [(art, stand)]
    assert await _aendern(db, admin, leute["fremd"], CONTRIBUTOR, ACTIVE) == 200
    antwort = await remove_bulk_course_contributors(
        _request(), KURS, ["mitglied-a", "fremd-b", "leitung-a"], admin, db
    )
    assert len(antwort["successful"]) == 3


async def test_rechteauskunft_nennt_wer_beteiligte_verwaltet(db, leute) -> None:
    """``manage_contributors`` says what the ways above allow."""
    mit_rolle_3 = await _konto(db, 41, "mitwirkend-neu", (1, 3))
    await _beteiligt(db, mit_rolle_3.id)
    await _beteiligt(db, leute["maintainer"].id)
    await _beteiligt(db, leute["fremd"].id, MAINTAINER)
    leute |= {"mit_rolle_3": mit_rolle_3}
    for wer in ("root", "admin", "maintainer", "leitung", "mitwirkend", "mit_rolle_3", "kursleiter", "mitglied", "fremd"):
        rechte = (await get_course_user_rights(_request(), KURS, leute[wer], db))["permissions"]
        assert rechte["manage_contributors"] is (wer in ("root", "admin", "maintainer", "leitung")), wer
        assert rechte["update_content"] is (wer not in ("kursleiter", "mitglied")), wer  # as before


async def test_api_schluessel_einer_admin_vergibt_wie_sie(db, leute) -> None:
    """A key may what its rights say; the lead only if its maker may give it."""
    for wer, erwartet in (("maintainer", 403), ("admin", 200)):
        schluessel = APITokenUser(org_id=1, rights={"courses": {"action_update": True}},
                                  created_by_user_id=leute[wer].id)
        assert await _aendern(db, schluessel, leute["mitwirkend"], REPORTER, ACTIVE) == 200
        assert await _aendern(db, schluessel, leute["mitwirkend"], MAINTAINER, ACTIVE) == erwartet


# --- More than one entry of a person at a course ------------------------------------------------


@pytest.mark.parametrize("arten", [(CONTRIBUTOR, MAINTAINER), (MAINTAINER, CONTRIBUTOR)])
async def test_doppelte_eintraege_zaehlen_alle(db, leute, kurs, arten) -> None:  # noqa: F811
    """One lead among them is enough to need an Admin; a change reaches every entry and is logged once."""
    ziel, admin = leute["mitglied"], leute["admin"]
    for art in arten:
        await _beteiligt(db, ziel.id, art)

    assert await _aendern(db, leute["leitung"], ziel, CONTRIBUTOR, ACTIVE) == 403
    antwort = await remove_bulk_course_contributors(_request(), KURS, ["mitglied-a"], leute["leitung"], db)
    assert antwort["successful"] == []
    assert await _eintraege(db, ziel.id) == [(art, ACTIVE) for art in arten]

    assert await _aendern(db, admin, ziel, CONTRIBUTOR, INACTIVE) == 200
    assert await _eintraege(db, ziel.id) == [(CONTRIBUTOR, INACTIVE)] * 2
    genommen = (kurs.id, "leitung", ziel.id, "MAINTAINER", None, admin.id)
    assert await _protokoll(db) == [genommen]


@pytest.mark.parametrize("arten", [(CONTRIBUTOR, MAINTAINER), (MAINTAINER, CONTRIBUTOR), (MAINTAINER, MAINTAINER)])
async def test_doppelte_eintraege_gehen_alle(db, leute, kurs, arten) -> None:  # noqa: F811
    """Removed as a whole, however often the name is sent, and logged once."""
    ziel, admin = leute["mitglied"], leute["admin"]
    for art in arten:
        await _beteiligt(db, ziel.id, art)
    antwort = await remove_bulk_course_contributors(_request(), KURS, ["mitglied-a", "mitglied-a"], admin, db)
    assert antwort == {"successful": [{"username": "mitglied-a", "user_id": ziel.id}], "failed": []}
    assert await _eintraege(db, ziel.id) == []
    assert await _protokoll(db) == [(kurs.id, "leitung", ziel.id, "MAINTAINER", None, admin.id)]


@pytest.mark.parametrize("arten", [(CONTRIBUTOR, CREATOR), (CREATOR, CONTRIBUTOR)])
async def test_doppelter_eintrag_verdeckt_die_erstellerin_nicht(db, leute, arten) -> None:
    ziel = leute["mitglied"]
    for art in arten:
        await _beteiligt(db, ziel.id, art)
    assert await _aendern(db, leute["admin"], ziel, REPORTER, ACTIVE) == 400
    antwort = await remove_bulk_course_contributors(_request(), KURS, ["mitglied-a"], leute["admin"], db)
    assert antwort["successful"] == []
    assert await _eintraege(db, ziel.id) == [(art, ACTIVE) for art in arten]


async def test_leitung_geben_und_nehmen_mit_doppelten(db, leute, kurs) -> None:  # noqa: F811
    ziel = leute["mitglied"]
    for _ in range(2):
        await _beteiligt(db, ziel.id)
    await leitung_geben(db, leute["admin"], kurs, ziel.id)
    assert await _eintraege(db, ziel.id) == [(MAINTAINER, ACTIVE)] * 2
    await leitung_nehmen(db, leute["admin"], kurs, ziel.id)
    assert await _eintraege(db, ziel.id) == []
    assert [z[3:5] for z in await _protokoll(db)] == [(None, "MAINTAINER"), ("MAINTAINER", None)]


async def test_doppelter_name_wird_einmal_eingetragen(db, leute) -> None:
    antwort = await add_bulk_course_contributors(
        _request(), KURS, ["mitglied-a", "mitglied-a"], leute["admin"], db
    )
    assert antwort == {"successful": [{"username": "mitglied-a", "user_id": leute["mitglied"].id}], "failed": []}
    assert await _eintraege(db, leute["mitglied"].id) == [(CONTRIBUTOR, PENDING)]


# --- Leaving a provider -----------------------------------------------------------------------


def _schluessel(leute) -> APITokenUser:
    return APITokenUser(org_id=1, created_by_user_id=leute["admin"].id)


ENTFERNWEGE = {
    "verwaltung": lambda db, leute, wer: person_entfernen(db, leute["admin"], 1, wer.id),
    "einzeln": lambda db, leute, wer: remove_user_from_org(_request(), 1, wer.id, db, leute["admin"]),
    "selbst": lambda db, leute, wer: leave_org(_request(), 1, db, wer),
    "stapel": lambda db, leute, wer: remove_batch_users_from_org(_request(), 1, [wer.id], db, leute["admin"]),
    "alle": lambda db, leute, wer: remove_all_users_from_org(_request(), 1, db, leute["admin"]),
    "schluessel": lambda db, leute, wer: remove_user_from_org_admin(_schluessel(leute), wer.id, db),
}


async def _doppelmitglied(db, art=MAINTAINER) -> PublicUser:
    """Member of A and B, with an entry at a course of each and at a podcast that is not there (any more)."""
    wer = await _konto(db, 43, "doppelt", (1, 4), (2, 4))
    await _beteiligt(db, wer.id, art)
    await _beteiligt(db, wer.id, art, uuid=KURS_B)
    await _beteiligt(db, wer.id, art, uuid=PODCAST)
    return wer


@pytest.mark.parametrize("art", [CREATOR, CONTRIBUTOR])
@pytest.mark.parametrize("weg", ENTFERNWEGE)
async def test_entfernen_beendet_beteiligung(db, leute, monkeypatch, weg, art) -> None:
    wer = await _doppelmitglied(db, art)
    echt = db.commit
    staende = []

    async def commit() -> None:
        mitglied = (await db.execute(select(func.count()).select_from(UserOrganization).where(
            UserOrganization.user_id == wer.id, UserOrganization.org_id == 1))).scalar_one()
        staende.append((mitglied, len(await _eintraege(db, wer.id))))
        await echt()

    monkeypatch.setattr(db, "commit", commit)
    await ENTFERNWEGE[weg](db, leute, wer)

    assert staende and set(staende) == {(0, 0)}  # one transaction: no commit with only one of the two gone
    assert await _eintraege(db, wer.id, KURS_B) == [(art, ACTIVE)]
    assert await _eintraege(db, wer.id, PODCAST) == [(art, ACTIVE)]
    if weg != "alle":
        assert await _eintraege(db, leute["mitwirkend"].id) == [(CONTRIBUTOR, ACTIVE)]


async def test_wiedereintritt_stellt_nichts_her(db, leute) -> None:
    wer = leute["leitung"]
    await person_entfernen(db, leute["admin"], 1, wer.id)
    now = str(datetime.now())
    db.add(UserOrganization(user_id=wer.id, org_id=1, role_id=4, creation_date=now, update_date=now))
    await db.commit()
    assert not await leitet(db, wer.id, KURS)
    assert await geleitete_kurse(db, wer.id) == set()
    assert not (await _pruefen(db, wer, KURS, AccessAction.UPDATE)).allowed


async def test_andere_anbieter_bleiben(db, leute) -> None:
    wer = await _doppelmitglied(db)
    assert await beteiligungen_beenden(db, wer.id, 1, leute["admin"].id) == 1
    await db.commit()
    assert await geleitete_kurse(db, wer.id) == {KURS_B}
    assert await _eintraege(db, wer.id, PODCAST) == [(MAINTAINER, ACTIVE)]
    assert await _eintraege(db, leute["leitung"].id) == [(MAINTAINER, ACTIVE)]
    assert await beteiligungen_beenden(db, wer.id, 1, leute["admin"].id) == 0


async def test_stapel_beruehrt_nur_wer_wirklich_geht(db, leute) -> None:
    """An id in the batch that is no member is not removed, so its entries stay as they are."""
    await _beteiligt(db, leute["fremd"].id)
    await remove_batch_users_from_org(_request(), 1, [leute["leitung"].id, leute["fremd"].id], db, leute["admin"])
    assert await _eintraege(db, leute["leitung"].id) == []
    assert await _eintraege(db, leute["fremd"].id) == [(CONTRIBUTOR, ACTIVE)]


async def test_vergeben_waehrend_des_entfernens_postgres(pg) -> None:
    """On PostgreSQL the removal waits for a lead being given and then ends that entry too."""
    sitzung = async_sessionmaker(pg, class_=AsyncSession, expire_on_commit=False)

    async def entfernen(db) -> None:
        await anbieter_sperren(db, 1)
        await db.execute(delete(UserOrganization).where(UserOrganization.user_id == 1))
        await beteiligungen_beenden(db, 1, 1, None)
        await db.commit()

    async with sitzung() as db:
        db.add(Organization(id=1, name="A", slug="a", email="a@example.com", org_uuid="org_a"))
        await db.flush()
        await install_default_elements(db)
        db.add(Course(id=1, name="Kurs", public=False, open_to_contributors=False, org_id=1, course_uuid=KURS))
        await _konto(db, 1, "mitglied-a", (1, 4))

    async with sitzung() as geben, sitzung() as gehen:
        await anbieter_sperren(geben, 1)
        assert await mitglieder_unter(geben, 1, [1]) == {1}
        wartet = asyncio.create_task(entfernen(gehen))
        await asyncio.sleep(0.5)
        assert not wartet.done()
        await _beteiligt(geben, 1, MAINTAINER)
        await wartet

    async with sitzung() as db:
        assert await _eintraege(db, 1) == []
