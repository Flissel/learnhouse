"""One change of memberships at a time per provider: whoever waited goes by what the one before left."""

from __future__ import annotations

import asyncio
import sys
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from sqlalchemy import select, update

from src.db.learning.teil_b import LearningEntfernung, LearningLink
from src.db.organizations import Organization
from src.db.resource_authors import ResourceAuthor, ResourceAuthorshipEnum, ResourceAuthorshipStatusEnum
from src.db.user_organizations import UserOrganization
from src.db.users import APITokenUser, PublicUser, User
from src.security.org_auth import get_user_org_role
from src.security.superadmin import is_user_superadmin
from src.services.admin.admin import change_user_role, provision_user, remove_user_from_org_admin
from src.services.courses.contributors import (
    add_bulk_course_contributors,
    remove_bulk_course_contributors,
    update_course_contributor,
)
from src.services.learning import austritt
from src.services.learning.kursleitung import leitung_geben, leitung_nehmen
from src.services.learning.verwaltung import (
    LinkUngueltig,
    Verweigert,
    gruppe_anlegen,
    link_einloesen,
    link_erzeugen,
    person_entfernen,
)
from src.services.orgs.users import (
    leave_org,
    remove_all_users_from_org,
    remove_batch_users_from_org,
    remove_user_from_org,
    update_user_role,
)
from src.services.setup.setup import install_default_elements
from src.services.users.users import delete_user_by_id
from src.tests.learning.test_adminrolle import USER, _eigene_rolle, _ohne_post  # noqa: F401  (fixture)
from src.tests.learning.test_austritt import KURS
from src.tests.learning.test_einloesen_und_entfernen import _sitzungen
from src.tests.learning.test_kursleitung import _konto, _ohne_nebenwirkungen, leute  # noqa: F401  (fixtures)
from src.tests.learning.test_sichtbarkeit import _ohne_sitzungsherkunft, _request, kurs  # noqa: F401  (fixtures)

SPERRE = "anbieter_sperren"


@pytest.fixture(autouse=True)
def _ohne_abschiedspost():
    with patch("src.services.users.emails.send_account_deleted_email"):
        yield


def _ersetzen(monkeypatch, vorher) -> None:
    """Run ``vorher(org_id)`` wherever a provider is locked, and lock then."""
    echt = getattr(austritt, SPERRE)

    async def sperren(db, org_id: int) -> None:
        await vorher(org_id)
        await echt(db, org_id)

    for modul in list(sys.modules.values()):
        if getattr(modul, "__dict__", {}).get(SPERRE) is echt:
            monkeypatch.setattr(modul, SPERRE, sperren)


def _an_der_sperre(monkeypatch, engine, ereignis) -> None:
    """Somebody else is first: ``ereignis`` is committed while the change waits."""
    offen = [ereignis]

    async def vorher(_org_id: int) -> None:
        if offen:
            async with _sitzungen(engine)() as andere:
                await offen.pop()(andere)

    _ersetzen(monkeypatch, vorher)


def _bekommt(user_id: int, role_id: int):
    async def ereignis(andere) -> None:
        await andere.execute(update(UserOrganization).where(
            UserOrganization.user_id == user_id, UserOrganization.org_id == 1).values(role_id=role_id))
        await andere.commit()
    return ereignis


async def _rolle_per_schluessel(db, wer: PublicUser, ziel: PublicUser) -> None:
    await change_user_role(APITokenUser(org_id=1, created_by_user_id=wer.id), ziel.id, 4, db)


ENTFERNEN = {
    "verwaltung": lambda db, wer, ziel: person_entfernen(db, wer, 1, ziel.id),
    "einzeln": lambda db, wer, ziel: remove_user_from_org(_request(), 1, ziel.id, db, wer),
    "stapel": lambda db, wer, ziel: remove_batch_users_from_org(_request(), 1, [ziel.id], db, wer),
    "schluessel": lambda db, wer, ziel: remove_user_from_org_admin(
        APITokenUser(org_id=1, created_by_user_id=wer.id), ziel.id, db),
}
ROLLE = {
    "rolle": lambda db, wer, ziel: update_user_role(_request(), 1, ziel.id, USER, db, wer),
    "rolle_schluessel": _rolle_per_schluessel,
}
ALLE = {"alle": lambda db, wer, _ziel: remove_all_users_from_org(_request(), 1, db, wer)}
KONTO = {"konto": lambda db, wer, ziel: delete_user_by_id(_request(), db, wer, ziel.id)}


async def _abgelehnt(weg, *status: int) -> bool:
    try:
        await weg
    except (HTTPException, Verweigert) as fehler:
        assert isinstance(fehler, Verweigert) or fehler.status_code in status, fehler.detail
        return True
    return False


async def _rollen(engine) -> dict[int, int]:
    async with _sitzungen(engine)() as db:
        zeilen = await db.execute(select(UserOrganization.user_id, UserOrganization.role_id).where(
            UserOrganization.org_id == 1))
        return {user_id: role_id for user_id, role_id in zeilen.all()}


@pytest.mark.parametrize("weg", ENTFERNEN | ROLLE | ALLE | KONTO)
async def test_wer_inzwischen_herabgestuft_ist_darf_nichts_mehr(
    db, engine, leute, monkeypatch, weg  # noqa: F811
) -> None:
    wer, ziel = [await _konto(db, 60 + n, f"admin-{n}", (1, 1)) for n in (0, 1)]
    vorher = await _rollen(engine)
    _an_der_sperre(monkeypatch, engine, _bekommt(wer.id, 4))
    assert await _abgelehnt((ENTFERNEN | ROLLE | ALLE | KONTO)[weg](db, wer, ziel), 403)
    await db.rollback()
    assert await _rollen(engine) == vorher | {wer.id: 4}


@pytest.mark.parametrize("weg", ENTFERNEN | ROLLE)
async def test_wer_inzwischen_admin_ist_bleibt_es(db, engine, leute, monkeypatch, weg) -> None:  # noqa: F811
    ziel = leute["mitglied"]
    vorher = await _rollen(engine)
    _an_der_sperre(monkeypatch, engine, _bekommt(ziel.id, 1))
    assert await _abgelehnt((ENTFERNEN | ROLLE)[weg](db, leute["maintainer"], ziel), 403)
    await db.rollback()
    assert await _rollen(engine) == vorher | {ziel.id: 1}


@pytest.mark.parametrize("weg", [*ENTFERNEN, "rolle", "verlassen"])
async def test_wer_inzwischen_der_letzte_admin_ist_bleibt_es(
    db, engine, leute, monkeypatch, weg  # noqa: F811
) -> None:
    ziel = await _konto(db, 60, "admin-zwei", (1, 1))
    wege = ENTFERNEN | ROLLE | {"verlassen": lambda db, _wer, ziel: leave_org(_request(), 1, db, ziel)}
    _an_der_sperre(monkeypatch, engine, _bekommt(leute["admin"].id, 4))
    assert await _abgelehnt(wege[weg](db, leute["root"], ziel), 400, 403)
    await db.rollback()
    assert (await _rollen(engine))[ziel.id] == 1


@pytest.mark.parametrize("weg", ENTFERNEN | ALLE)
async def test_link_aus_der_eigenen_entfernung_gilt_nicht(db, engine, leute, monkeypatch, weg) -> None:  # noqa: F811
    ziel = leute["kursleiter"]
    token = []

    async def ereignis(andere) -> None:
        token.append((await link_erzeugen(andere, ziel, "kursleiter", 1))[1])

    _an_der_sperre(monkeypatch, engine, ereignis)
    await (ENTFERNEN | ALLE)[weg](db, leute["admin"], ziel)
    monkeypatch.undo()
    with pytest.raises(LinkUngueltig):
        await link_einloesen(db, token[0], ziel)
    assert ziel.id not in await _rollen(engine)


@pytest.mark.parametrize("weg", [
    lambda db, wer, _kurs, _ziel: link_erzeugen(db, wer, "kursleiter", 1),
    lambda db, wer, _kurs, _ziel: gruppe_anlegen(db, wer, 1, KURS, "Montag"),
    lambda db, wer, kurs, ziel: leitung_geben(db, wer, kurs, ziel.id),  # noqa: F811
    lambda db, wer, kurs, ziel: leitung_nehmen(db, wer, kurs, ziel.id),  # noqa: F811
], ids=["link", "gruppe", "geben", "nehmen"])
async def test_wer_inzwischen_entfernt_ist_gibt_nichts_mehr(
    db, engine, leute, kurs, monkeypatch, weg  # noqa: F811
) -> None:
    wer = await _konto(db, 60, "admin-zwei", (1, 1))
    ziel = leute["mitglied"]
    _an_der_sperre(monkeypatch, engine, lambda andere: person_entfernen(andere, leute["admin"], 1, wer.id))
    assert await _abgelehnt(weg(db, wer, kurs, ziel), 403)
    await db.rollback()
    assert (await db.execute(select(LearningLink.id))).all() == []


async def test_leitung_nur_fuer_wen_noch_mitglied_ist(db, engine, leute, kurs, monkeypatch) -> None:  # noqa: F811
    ziel = leute["mitglied"]
    _an_der_sperre(monkeypatch, engine, lambda andere: person_entfernen(andere, leute["admin"], 1, ziel.id))
    assert await _abgelehnt(leitung_geben(db, leute["admin"], kurs, ziel.id))


MITWIRKENDE = {
    "aendern": lambda db, wer, ziel: update_course_contributor(
        _request(), KURS, ziel.id, ResourceAuthorshipEnum.REPORTER, ResourceAuthorshipStatusEnum.ACTIVE, wer, db),
    "eintragen": lambda db, wer, _ziel: add_bulk_course_contributors(_request(), KURS, ["mitglied-a"], wer, db),
    "austragen": lambda db, wer, _ziel: remove_bulk_course_contributors(_request(), KURS, ["mitwirkend-a"], wer, db),
}


async def _mitwirkende(engine) -> list[tuple]:
    async with _sitzungen(engine)() as db:
        zeilen = await db.execute(select(ResourceAuthor.user_id, ResourceAuthor.authorship)
                                  .where(ResourceAuthor.resource_uuid == KURS).order_by(ResourceAuthor.id))
        return [tuple(zeile) for zeile in zeilen.all()]


@pytest.mark.parametrize("weg", MITWIRKENDE)
@pytest.mark.parametrize("wer, danach, darf", [
    ("maintainer", 4, False), ("maintainer", 3, False), ("maintainer", None, False), ("maintainer", 2, True),
    ("eigene_rolle", 4, False), ("eigene_rolle", 70, True), ("leitung", 4, True), ("schluessel", 4, True),
])
async def test_mitwirkende_aendert_wer_es_nach_der_sperre_noch_darf(
    db, engine, leute, monkeypatch, weg, wer, danach, darf  # noqa: F811
) -> None:
    """Her role is asked again, whatever let her in; leading the course or the rights of a key do as before."""
    if wer == "eigene_rolle":
        await _eigene_rolle(db, 70, 1, 4, courses={"action_read": True, "action_update": True})
        person = await _konto(db, 60, "eigene-rolle", (1, 70))
    else:
        person = leute["maintainer" if wer == "schluessel" else wer]
    akteur = APITokenUser(org_id=1, created_by_user_id=person.id, rights={"courses": {"action_update": True}}) \
        if wer == "schluessel" else person
    vorher = await _mitwirkende(engine)
    _an_der_sperre(monkeypatch, engine, _bekommt(person.id, danach) if danach else
                   lambda andere: person_entfernen(andere, leute["admin"], 1, person.id))
    abgelehnt = await _abgelehnt(MITWIRKENDE[weg](db, akteur, leute["mitwirkend"]), 403)
    await db.rollback()
    assert abgelehnt is not darf
    assert (await _mitwirkende(engine) == vorher) is not darf


async def test_die_sperre_laesst_alles_gemerkte_vergessen(db, engine, leute) -> None:  # noqa: F811
    """What the session remembers of roles and of Root was true before it waited."""
    admin, root = leute["admin"], leute["root"]
    zeile = (await db.execute(select(UserOrganization).where(UserOrganization.user_id == admin.id))).scalar_one()
    assert (await get_user_org_role(admin.id, 1, db)).id == 1 and await is_user_superadmin(root.id, db)
    async with _sitzungen(engine)() as andere:
        await andere.execute(update(User).where(User.id == root.id).values(is_superadmin=False))
        await _bekommt(admin.id, 4)(andere)
    assert (await get_user_org_role(admin.id, 1, db)).id == 1 and await is_user_superadmin(root.id, db)

    await austritt.anbieter_sperren(db, 1)
    assert (await get_user_org_role(admin.id, 1, db)).id == 4
    assert not await is_user_superadmin(root.id, db)
    await db.execute(select(UserOrganization).where(UserOrganization.user_id == admin.id))
    assert zeile.role_id == 4


@pytest.mark.parametrize("danach", [4, None])
async def test_anlegen_fragt_nach_der_sperre_noch_einmal(db, engine, leute, monkeypatch, danach) -> None:  # noqa: F811
    wer = await _konto(db, 60, "admin-zwei", (1, 1))
    _an_der_sperre(monkeypatch, engine, _bekommt(wer.id, danach) if danach else
                   lambda andere: person_entfernen(andere, leute["admin"], 1, wer.id))
    with patch.multiple("src.services.admin.admin", check_limits_with_usage=AsyncMock(), track=AsyncMock(),
                        increase_feature_usage=AsyncMock(), notify_user_joined_org=AsyncMock()):
        assert await _abgelehnt(provision_user(
            APITokenUser(org_id=1, created_by_user_id=wer.id), email="neu@example.com", username="neu",
            first_name="", last_name="", password=None, role_id=4, request=_request(), db_session=db), 403)
    await db.rollback()
    assert (await db.execute(select(User.id).where(User.username == "neu"))).first() is None


async def test_vermerk_geht_nie_zurueck(db, leute) -> None:  # noqa: F811
    wer, spaet = leute["mitglied"], datetime.now(timezone.utc) + timedelta(hours=1)
    for zeit in (spaet, None, spaet - timedelta(hours=2)):
        await austritt.links_entwerten(db, wer.id, 1, zeit)
        await db.commit()
    vermerk = (await db.execute(select(LearningEntfernung.entfernt_am))).scalar_one()
    assert vermerk.replace(tzinfo=timezone.utc) == spaet


@pytest.mark.parametrize("weg", [*ENTFERNEN, *ROLLE, *ALLE, *KONTO, "verlassen", "geben", "link", "einloesen"])
async def test_erst_sperren_dann_ein_commit(db, engine, leute, kurs, monkeypatch, weg) -> None:  # noqa: F811
    """Nothing is committed between the lock and the last write; several providers in ascending order."""
    admin, ziel = leute["admin"], await _konto(db, 60, "in-beiden", (2, 4), (1, 4))
    _, token = await link_erzeugen(db, admin, "kursleiter", 1)
    wege = ENTFERNEN | ROLLE | ALLE | KONTO | {
        "verlassen": lambda db, _wer, ziel: leave_org(_request(), 1, db, ziel),
        "geben": lambda db, wer, ziel: leitung_geben(db, wer, kurs, ziel.id),
        "link": lambda db, wer, _ziel: link_erzeugen(db, wer, "kursleiter", 1),
        "einloesen": lambda db, _wer, ziel: link_einloesen(db, token, ziel),
    }
    schritte, echt = [], db.commit

    async def vorher(org_id: int) -> None:
        schritte.append(org_id)

    async def commit() -> None:
        schritte.append("commit")
        await echt()

    _ersetzen(monkeypatch, vorher)
    monkeypatch.setattr(db, "commit", commit)
    await wege[weg](db, leute["root"] if weg == "konto" else admin, ziel)
    erwartet = [1, 2, "commit"] if weg == "konto" else [1, "commit"]
    assert schritte[:len(erwartet)] == erwartet and not set(schritte[len(erwartet):]) - {"commit"}


async def test_einer_der_letzten_beiden_admins_bleibt_postgres(pg) -> None:
    """Both are removed at the same moment, by Root and by each other: one stays."""
    sitzung = _sitzungen(pg)

    async def entfernen(wer: PublicUser, ziel: PublicUser) -> bool:
        async with sitzung() as db:
            return not await _abgelehnt(person_entfernen(db, wer, 1, ziel.id))

    async with sitzung() as db:
        db.add(Organization(id=1, name="A", slug="a", email="a@example.com", org_uuid="org_a"))
        await db.flush()
        await install_default_elements(db)
        root = await _konto(db, 1, "root", superadmin=True)
        admins = [await _konto(db, 2, "admin-eins", (1, 1)), await _konto(db, 3, "admin-zwei", (1, 1))]

    assert sorted(await asyncio.gather(*(entfernen(root, admin) for admin in admins))) == [False, True]
    assert list((await _rollen(pg)).values()) == [1]

    async with sitzung() as db:
        await db.execute(update(UserOrganization).values(role_id=1))
        for admin in admins:
            if admin.id not in await _rollen(pg):
                db.add(UserOrganization(user_id=admin.id, org_id=1, role_id=1, creation_date="", update_date=""))
        await db.commit()
    assert sorted(await asyncio.gather(entfernen(*admins), entfernen(*reversed(admins)))) == [False, True]
    assert list((await _rollen(pg)).values()) == [1]
