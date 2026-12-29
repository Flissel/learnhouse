"""Who gives and takes the Admin role of a provider, with LearnHouse's own roles and their real rights."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from sqlalchemy import delete, func, select

from src.db.learning.teil_b import LearningEntfernung
from src.db.organizations import Organization, OrganizationUpdate
from src.db.roles import Role, RoleCreate, RoleTypeEnum, RoleUpdate
from src.db.user_organizations import UserOrganization
from src.db.usergroup_user import UserGroupUser
from src.db.users import AnonymousUser, APITokenUser, PublicUser, User, UserCreate
from src.services.admin.admin import change_user_role, provision_user, remove_user_from_org_admin
from src.services.learning.verwaltung import (
    KEIN_ADMIN_ENTFERNEN,
    LETZTER_ADMIN,
    NICHT_ERLAUBT,
    ROOT_BLEIBT,
    LinkUngueltig,
    Verweigert,
    link_einloesen,
    link_erzeugen,
    person_entfernen,
)
from src.services.orgs.orgs import update_org
from src.services.orgs.users import (
    leave_org,
    remove_all_users_from_org,
    remove_batch_users_from_org,
    remove_user_from_org,
    update_user_role,
)
from src.services.roles.roles import create_role, read_role, update_role
from src.services.users.users import create_user, delete_user_by_id
from src.tests.learning.test_austritt import KURS, _andere_wege, _gruppe
from src.tests.learning.test_kursleitung import _konto, _ohne_nebenwirkungen, leute  # noqa: F401  (fixtures)
from src.tests.learning.test_sichtbarkeit import _ohne_sitzungsherkunft, _request, kurs  # noqa: F401  (fixtures)

ADMIN, MAINTAINER, INSTRUCTOR, USER = (
    "role_global_admin", "role_global_maintainer", "role_global_instructor", "role_global_user"
)


@pytest.fixture(autouse=True)
def _ohne_post():
    with patch("src.services.orgs.users.send_role_changed_email"):
        yield


async def _rolle(db, wer: PublicUser, org_id: int = 1) -> int:
    return (await db.execute(select(UserOrganization.role_id).where(
        UserOrganization.user_id == wer.id, UserOrganization.org_id == org_id))).scalar_one()


async def _aendern(db, wer: PublicUser, ziel: PublicUser, rolle: str) -> int:
    try:
        await update_user_role(_request(), 1, ziel.id, rolle, db, wer)
    except HTTPException as fehler:
        return fehler.status_code
    return 200


async def _eigene_rolle(db, role_id: int, org_id: int, vorlage: int, **mehr) -> Role:
    """A role of the provider's own: the rights of a global one, with ``mehr`` replaced; ``None`` drops the key."""
    rechte = dict((await db.get(Role, vorlage)).rights) | mehr
    rolle = Role(id=role_id, name=f"Eigene {role_id}", org_id=org_id, role_type=RoleTypeEnum.TYPE_ORGANIZATION,
                 role_uuid=f"role_eigene_{role_id}", rights={k: v for k, v in rechte.items() if v is not None},
                 creation_date=str(datetime.now()), update_date=str(datetime.now()))
    db.add(rolle)
    await db.commit()
    return rolle


ALLES = {"action_create": True, "action_read": True, "action_update": True, "action_delete": True}


async def test_role_2_macht_niemanden_zum_admin(db, leute) -> None:  # noqa: F811
    wer = leute["maintainer"]
    for ziel in ("maintainer", "kursleiter", "mitglied"):
        vorher = await _rolle(db, leute[ziel])
        assert await _aendern(db, wer, leute[ziel], ADMIN) == 403
        assert await _rolle(db, leute[ziel]) == vorher


async def test_role_2_nimmt_keinem_admin_die_rolle(db, leute) -> None:  # noqa: F811
    zweiter = await _konto(db, 60, "admin-zwei", (1, 1))
    for rolle in (MAINTAINER, INSTRUCTOR, USER):
        assert await _aendern(db, leute["maintainer"], zweiter, rolle) == 403
    assert await _rolle(db, zweiter) == 1


@pytest.mark.parametrize("akteur", ["kursleiter", "maintainer"])
async def test_nur_admins_entfernen_admins(db, leute, akteur) -> None:  # noqa: F811
    zweiter = await _konto(db, 60, "admin-zwei", (1, 1))
    await person_entfernen(db, leute["admin"], 1, leute["leitung"].id)  # her lead would refuse „all“ as well
    einzeln, stapel, alle, schluessel = _andere_wege(db, leute[akteur], zweiter)
    ohne_recht = akteur == "kursleiter"  # turned away by LearnHouse's own check before
    for weg, text in ((einzeln, KEIN_ADMIN_ENTFERNEN), (stapel, KEIN_ADMIN_ENTFERNEN), (alle, NICHT_ERLAUBT)):
        with pytest.raises(HTTPException) as fehler:
            await weg()
        assert fehler.value.status_code == 403
        assert ohne_recht or fehler.value.detail == text
    with pytest.raises(HTTPException) as fehler:
        await schluessel()
    assert fehler.value.status_code == 403
    assert ohne_recht or fehler.value.detail == KEIN_ADMIN_ENTFERNEN
    with pytest.raises(Verweigert) as verweigert:
        await person_entfernen(db, leute[akteur], 1, zweiter.id)
    assert verweigert.value.text == KEIN_ADMIN_ENTFERNEN
    assert await _rolle(db, zweiter) == 1


@pytest.mark.parametrize("akteur", ["root", "admin"])
async def test_root_wird_auf_keinem_weg_entfernt(db, leute, akteur) -> None:  # noqa: F811
    """Whatever role the account holds here; emptying the provider leaves it a member."""
    ziele = [await _konto(db, 63 + role_id, f"root-{role_id}", (1, role_id), superadmin=True) for role_id in (1, 4)]
    for ziel in ziele:
        einzeln, stapel, _, schluessel = _andere_wege(db, leute[akteur], ziel)
        for weg in (einzeln, stapel, schluessel):
            with pytest.raises(HTTPException) as fehler:
                await weg()
            assert (fehler.value.status_code, fehler.value.detail) == (403, ROOT_BLEIBT)
        with pytest.raises(Verweigert) as verweigert:
            await person_entfernen(db, leute[akteur], 1, ziel.id)
        assert verweigert.value.text == ROOT_BLEIBT

    await remove_all_users_from_org(_request(), 1, db, leute[akteur])
    uebrig = set((await db.execute(select(UserOrganization.user_id).where(UserOrganization.org_id == 1))).scalars())
    assert uebrig == {z.id for z in ziele} | ({leute["admin"].id} if akteur == "admin" else set())


@pytest.mark.parametrize("geschuetzt, akteur", [("admin-zwei", "maintainer"), ("leitung-a", "maintainer"),
                                                ("root-mitglied", "admin")])
async def test_stapel_ganz_oder_gar_nicht(db, leute, geschuetzt, akteur) -> None:  # noqa: F811
    ziele = {"admin-zwei": await _konto(db, 60, "admin-zwei", (1, 1)), "leitung-a": leute["leitung"],
             "root-mitglied": await _konto(db, 63, "root-mitglied", (1, 4), superadmin=True)}
    liste = [leute["mitglied"].id, ziele[geschuetzt].id, leute["mitwirkend"].id]
    with pytest.raises(HTTPException) as fehler:
        await remove_batch_users_from_org(_request(), 1, liste, db, leute[akteur])
    assert fehler.value.status_code == 403
    da = set((await db.execute(select(UserOrganization.user_id).where(UserOrganization.org_id == 1))).scalars())
    assert set(liste) <= da


async def test_alle_entfernen_nur_admins_und_einer_bleibt(db, leute) -> None:  # noqa: F811
    """A Maintainer may not even where nobody is protected; Root alone would leave no Admin behind."""
    with pytest.raises(HTTPException) as fehler:
        await remove_all_users_from_org(_request(), 1, db, leute["root"])
    assert (fehler.value.status_code, fehler.value.detail) == (403, LETZTER_ADMIN)
    assert await _rolle(db, leute["mitglied"]) == 4

    wer = await _konto(db, 64, "maintainer-b", (2, 2))
    await db.execute(delete(UserOrganization).where(UserOrganization.user_id == leute["admin_b"].id))
    await db.commit()
    with pytest.raises(HTTPException) as fehler:
        await remove_all_users_from_org(_request(), 2, db, wer)
    assert (fehler.value.status_code, fehler.value.detail) == (403, NICHT_ERLAUBT)
    assert await _rolle(db, leute["fremd"], 2) == 4


async def test_letzter_admin_bleibt_auf_jedem_weg(db, leute) -> None:  # noqa: F811
    admin = leute["admin"]
    einzeln, stapel, _, schluessel = _andere_wege(db, leute["root"], admin)
    for weg in (einzeln, stapel, schluessel, lambda: leave_org(_request(), 1, db, admin)):
        with pytest.raises(HTTPException) as fehler:
            await weg()
        assert fehler.value.status_code == 400
    with pytest.raises(Verweigert) as verweigert:
        await person_entfernen(db, leute["root"], 1, admin.id)
    assert verweigert.value.text == LETZTER_ADMIN
    assert await _rolle(db, admin) == 1


@pytest.mark.parametrize("nummer", range(4))
async def test_admin_entfernt_admins_weiter(db, leute, nummer) -> None:  # noqa: F811
    zweiter = await _konto(db, 60, "admin-zwei", (1, 1))
    await _andere_wege(db, leute["admin"], zweiter)[nummer]()
    assert (await db.execute(select(UserOrganization).where(UserOrganization.user_id == zweiter.id))).first() is None


async def test_role_2_aendert_weiter_die_uebrigen_rollen(db, leute) -> None:  # noqa: F811
    ziel = leute["mitglied"]
    for rolle, erwartet in ((INSTRUCTOR, 3), (MAINTAINER, 2), (USER, 4)):
        assert await _aendern(db, leute["maintainer"], ziel, rolle) == 200
        assert await _rolle(db, ziel) == erwartet


@pytest.mark.parametrize("akteur", ["root", "admin"])
async def test_admin_und_root_wie_bisher(db, leute, akteur) -> None:  # noqa: F811
    ziel = leute["mitglied"]
    for rolle, erwartet in ((ADMIN, 1), (MAINTAINER, 2), (ADMIN, 1), (USER, 4)):
        assert await _aendern(db, leute[akteur], ziel, rolle) == 200
        assert await _rolle(db, ziel) == erwartet


async def test_admin_eines_anderen_anbieters_nicht(db, leute) -> None:  # noqa: F811
    """Admin in B and Maintainer in A: the rank of A counts in A."""
    wer = await _konto(db, 61, "admin-anderswo", (1, 2), (2, 1))
    assert await _aendern(db, wer, wer, ADMIN) == 403


async def test_eigene_rolle_mit_mehr_rechten(db, leute) -> None:  # noqa: F811
    mehr = await _eigene_rolle(db, 70, 1, 2, roles=ALLES)
    gleich = await _eigene_rolle(db, 71, 1, 3)
    fremd = await _eigene_rolle(db, 72, 2, 4)
    ziel = leute["mitglied"]
    assert await _aendern(db, leute["maintainer"], leute["maintainer"], mehr.role_uuid) == 403
    assert await _aendern(db, leute["maintainer"], ziel, mehr.role_uuid) == 403
    assert await _aendern(db, leute["maintainer"], ziel, gleich.role_uuid) == 200
    assert await _aendern(db, leute["admin"], ziel, mehr.role_uuid) == 200
    for wer in ("maintainer", "admin"):
        assert await _aendern(db, leute[wer], ziel, fremd.role_uuid) == 403
    assert await _rolle(db, ziel) == mehr.id


async def test_schluessel_reicht_nicht_weiter_als_wer_ihn_anlegte(db, leute) -> None:  # noqa: F811
    """A key is made with ``roles.action_create``, which a provider's own role may hold too."""
    await _eigene_rolle(db, 70, 1, 4, roles=ALLES)
    hoeher = await _eigene_rolle(db, 71, 1, 2, roles=ALLES)
    zweiter = await _konto(db, 60, "admin-zwei", (1, 1))
    wer = await _konto(db, 62, "eigene-rolle", (1, 70))
    schluessel = APITokenUser(org_id=1, created_by_user_id=wer.id)
    for ziel, role_id in ((zweiter, 4), (leute["mitglied"], hoeher.id), (leute["mitglied"], 3)):
        with pytest.raises(HTTPException) as fehler:
            await change_user_role(schluessel, ziel.id, role_id, db)
        assert fehler.value.status_code == 403
    with pytest.raises(HTTPException) as fehler:
        await provision_user(schluessel, email="neu@example.com", username="neu", first_name="", last_name="",
                             password=None, role_id=hoeher.id, request=_request(), db_session=db)
    assert fehler.value.status_code == 403
    assert (await _rolle(db, zweiter), await _rolle(db, leute["mitglied"])) == (1, 4)

    vom_admin = APITokenUser(org_id=1, created_by_user_id=leute["admin"].id)
    assert (await change_user_role(vom_admin, zweiter.id, 4, db))["role_id"] == 4
    assert (await change_user_role(vom_admin, leute["mitglied"].id, hoeher.id, db))["role_id"] == hoeher.id


async def test_neue_rolle_hat_nicht_mehr_rechte_als_wer_sie_anlegt(db, leute) -> None:  # noqa: F811
    """A right her own role does not even name is one she lacks; an Admin with an old role is not held up."""
    await _eigene_rolle(db, 70, 1, 4, roles=ALLES, assignments=None)
    wer = await _konto(db, 62, "eigene-rolle", (1, 70))
    rechte = dict((await db.get(Role, 4)).rights) | {"assignments": ALLES}
    with pytest.raises(HTTPException) as fehler:
        await create_role(_request(), db, RoleCreate(name="Mehr", org_id=1, rights=rechte), wer)
    assert fehler.value.status_code == 403

    admin_rolle = await db.get(Role, 1)
    admin_rolle.rights = {k: v for k, v in admin_rolle.rights.items() if k != "assignments"}
    db.add(admin_rolle)
    await db.commit()
    assert (await create_role(_request(), db, RoleCreate(name="Mehr", org_id=1, rights=rechte), leute["admin"])).id


async def _rolle_aendern(db, wer: PublicUser, role_id: int, **werte) -> int:
    try:
        await update_role(_request(), db, RoleUpdate(role_id=role_id, **werte), wer)
    except HTTPException as fehler:
        return fehler.status_code
    return 200


async def _rechte(db, role_id: int) -> dict:
    return (await db.execute(select(Role.rights).where(Role.id == role_id))).scalar_one()


async def test_niemand_gibt_der_eigenen_rolle_mehr_rechte(db, leute) -> None:  # noqa: F811
    """Her own role is the very row being changed: what she may grant is what it held before."""
    await _eigene_rolle(db, 70, 1, 4, roles=ALLES)
    wer = await _konto(db, 62, "eigene-rolle", (1, 70))
    vorher = await _rechte(db, 70)
    assert await _rolle_aendern(db, wer, 70, rights=vorher | {"users": ALLES}) == 403
    assert await _rechte(db, 70) == vorher

    weniger = vorher | {"usergroups": dict.fromkeys(ALLES, False)}
    assert await _rolle_aendern(db, wer, 70, rights=weniger) == 200
    assert await _rolle_aendern(db, wer, 70, name="Neuer Name") == 200
    assert await _rechte(db, 70) == weniger
    assert await _rolle_aendern(db, leute["admin"], 70, rights=vorher | {"users": ALLES}) == 200


@pytest.mark.parametrize("bereich, wert", [
    ("users", ALLES | {"action_delete": 1}), ("users", ALLES | {"action_delete": "true"}),
    ("assignments", ALLES | {"action_delete": 1}), ("podcasts", {"action_update": "true"}),
    ("users", ALLES | {"action_anders": 1}), ("assignments", True), ("erfunden", ALLES), ("erfunden", True),
])
async def test_rechtewerte_sind_wahr_oder_falsch(db, leute, bereich, wert) -> None:  # noqa: F811
    """In every area, on the way in; also for whoever may grant everything."""
    await _eigene_rolle(db, 70, 1, 4)
    vorher = await _rechte(db, 70)
    rechte = vorher | {bereich: wert}
    for wer in ("root", "admin"):
        with pytest.raises(HTTPException) as fehler:
            await create_role(_request(), db, RoleCreate(name="Neu", org_id=1, rights=rechte), leute[wer])
        assert fehler.value.status_code == 400
        assert await _rolle_aendern(db, leute[wer], 70, rights=rechte) == 400
    assert await _rechte(db, 70) == vorher


@pytest.mark.parametrize("wert", [1, "true"])
async def test_alte_rechtewerte_zaehlen_wie_beim_pruefen(db, leute, wert) -> None:  # noqa: F811
    """A role stored with such a value grants the right, so it is assigned as if it said ``true``."""
    alt = await _eigene_rolle(db, 70, 1, 2, roles=dict.fromkeys(ALLES, False) | {"action_create": wert})
    for ziel in ("maintainer", "mitglied"):
        assert await _aendern(db, leute["maintainer"], leute[ziel], alt.role_uuid) == 403
    assert (await read_role(_request(), db, 70, leute["admin"])).rights["roles"]["action_create"] == wert
    assert await _rolle_aendern(db, leute["admin"], 70, name="Umbenannt") == 200
    assert await _aendern(db, leute["admin"], leute["mitglied"], alt.role_uuid) == 200


async def test_admin_link_nur_von_root(db, leute) -> None:  # noqa: F811
    for wer in ("admin", "maintainer", "kursleiter"):
        with pytest.raises(Verweigert):
            await link_erzeugen(db, leute[wer], "admin", 1)
    assert await link_erzeugen(db, leute["root"], "admin", 1)


# --- Links from before a demotion ---------------------------------------------------------------


async def _per_schluessel(db, wer: PublicUser, ziel: PublicUser, rolle: str) -> int:
    role_id = (await db.execute(select(Role.id).where(Role.role_uuid == rolle))).scalar_one()
    await change_user_role(APITokenUser(org_id=1, created_by_user_id=wer.id), ziel.id, role_id, db)
    return 200


async def _abgelehnt(db, link: str, wer: PublicUser) -> bool:
    try:
        await link_einloesen(db, link, wer)
    except LinkUngueltig as fehler:
        assert fehler.grund == "zurueckgezogen"
        return True
    return False


def _vor(**dauer) -> datetime:
    return datetime.now(timezone.utc) - timedelta(**dauer)


@pytest.mark.parametrize("herabstufen", [_aendern, _per_schluessel])
async def test_alter_link_hebt_herabgestufte_nicht_an(db, leute, herabstufen) -> None:  # noqa: F811
    wer = leute["mitglied"]
    _, link = await link_erzeugen(db, leute["root"], "admin", 1, jetzt=_vor(hours=1))
    await link_einloesen(db, link, wer)
    assert await _rolle(db, wer) == 1

    assert await herabstufen(db, leute["admin"], wer, USER) == 200
    assert await _abgelehnt(db, link, wer) and await _rolle(db, wer) == 4
    # Leaving on her own and coming back by the link is no way around it.
    await leave_org(_request(), 1, db, wer)
    assert await _abgelehnt(db, link, wer)

    # Everybody else still uses the link, and she a newer one.
    await link_einloesen(db, link, leute["mitwirkend"])
    assert await _rolle(db, leute["mitwirkend"]) == 1
    _, neuer = await link_erzeugen(db, leute["root"], "admin", 1, jetzt=_vor(minutes=-1))
    await link_einloesen(db, neuer, wer)
    assert await _rolle(db, wer) == 1


@pytest.mark.parametrize("von, zu", [("kursleiter", USER), ("maintainer", USER), ("admin-zwei", INSTRUCTOR),
                                     ("maintainer", INSTRUCTOR), ("eigene", USER), ("kursleiter", "role_eigene_71")])
async def test_nach_jeder_herabstufung_gilt_kein_alter_link(db, leute, von, zu) -> None:  # noqa: F811
    """Role 71 has a Kursleiter's rights, but counts as Teilnehmende in Learning."""
    await _eigene_rolle(db, 70, 1, 4, assignments=ALLES)
    await _eigene_rolle(db, 71, 1, 3)
    wer = leute.get(von) or await _konto(db, 60, von, (1, 1 if von == "admin-zwei" else 70))
    _, admin_link = await link_erzeugen(db, leute["root"], "admin", 1, jetzt=_vor(hours=1))
    _, leiter_link = await link_erzeugen(db, leute["admin"], "kursleiter", 1, jetzt=_vor(hours=1))
    _, gruppen_link = await _gruppe(db, leute["admin"], 1, KURS, _vor(hours=1))

    assert await _aendern(db, leute["admin"], wer, zu) == 200
    danach = await _rolle(db, wer)
    for link in (admin_link, leiter_link, gruppen_link):
        assert await _abgelehnt(db, link, wer)
    assert (await db.execute(select(UserGroupUser.id).where(UserGroupUser.user_id == wer.id))).all() == []

    # A newer one works as ever.
    _, neuer = await _gruppe(db, leute["admin"], 1, KURS, _vor(minutes=-1))
    assert not await _abgelehnt(db, neuer, wer)
    assert await _rolle(db, wer) == danach


async def test_heraufstufen_entwertet_keinen_link(db, leute) -> None:  # noqa: F811
    wer = leute["mitglied"]
    _, link = await link_erzeugen(db, leute["root"], "admin", 1, jetzt=_vor(hours=1))
    for rolle in (INSTRUCTOR, INSTRUCTOR, MAINTAINER):
        assert await _aendern(db, leute["admin"], wer, rolle) == 200
    assert (await db.execute(select(LearningEntfernung.user_id))).all() == []
    await link_einloesen(db, link, wer)
    assert await _rolle(db, wer) == 1


async def test_nach_dem_entfernen_bleibt_der_alte_gruppenlink_zu(db, leute) -> None:  # noqa: F811
    """A member again by a newer link: what was refused after a removal stays refused."""
    wer = leute["mitglied"]
    _, alter = await _gruppe(db, leute["admin"], 1, KURS, _vor(hours=1))
    await person_entfernen(db, leute["admin"], 1, wer.id)
    _, neuer = await link_erzeugen(db, leute["admin"], "kursleiter", 1, jetzt=_vor(minutes=-1))
    await link_einloesen(db, neuer, wer)
    assert await _abgelehnt(db, alter, wer)
    # Nor does being lowered afterwards open it again.
    assert await _aendern(db, leute["admin"], wer, USER) == 200
    assert await _abgelehnt(db, alter, wer)


SKRIPT = {"scripts": [{"name": "zaehler", "content": "<script>1</script>"}]}


async def _anbieter_aendern(db, wer, **werte) -> int:
    try:
        await update_org(_request(), OrganizationUpdate(**werte), 1, wer, db)
    except HTTPException as fehler:
        return fehler.status_code
    return 200


async def _anbieter(db) -> tuple:
    return tuple((await db.execute(select(Organization.name, Organization.scripts).where(Organization.id == 1))).one())


async def test_skripte_setzen_nur_admins(db, leute) -> None:  # noqa: F811
    """They run in the browser of every visitor, an Admin's included. Everything else stays with role 2."""
    rechte = {"organizations": {"action_update": True}}
    schluessel = {wer: APITokenUser(org_id=1, created_by_user_id=leute[wer].id, rights=rechte)
                  for wer in ("admin", "maintainer")}
    for wer in (leute["maintainer"], schluessel["maintainer"]):
        name, _ = await _anbieter(db)
        assert await _anbieter_aendern(db, wer, name="Übernommen", scripts=SKRIPT) == 403
        await db.rollback()
        assert await _anbieter(db) == (name, {})
        assert await _anbieter_aendern(db, wer, name="Neuer Name", scripts={}) == 200
    for n, wer in enumerate((leute["admin"], leute["root"], schluessel["admin"])):
        neu = {"scripts": [*SKRIPT["scripts"], {"name": str(n), "content": ""}]}
        assert await _anbieter_aendern(db, wer, scripts=neu) == 200
        assert (await _anbieter(db))[1] == neu
        # The page sends the whole organization back: unchanged scripts do not stand in the way.
        assert await _anbieter_aendern(db, leute["maintainer"], name=f"Name {n}", scripts=neu) == 200
        assert await _anbieter(db) == (f"Name {n}", neu)
        assert await _anbieter_aendern(db, leute["maintainer"], scripts={}) == 403  # taking them away is a change
        await db.rollback()


# --- Nothing in the database limits a person to one membership per provider ----------------------


ROLLENWEGE = {
    "angemeldet": lambda db, wer, ziel: update_user_role(_request(), 1, ziel.id, USER, db, wer),
    "schluessel": lambda db, wer, ziel: change_user_role(
        APITokenUser(org_id=1, created_by_user_id=wer.id), ziel.id, 4, db),
}


async def _rollen(db, wer: PublicUser) -> list[int]:
    return sorted((await db.execute(select(UserOrganization.role_id).where(
        UserOrganization.user_id == wer.id, UserOrganization.org_id == 1))).scalars().all())


@pytest.mark.parametrize("rollen", [(4, 3), (3, 4), (4, 2), (4, 4)])
@pytest.mark.parametrize("weg", ROLLENWEGE)
async def test_rollenwechsel_aendert_jede_mitgliedschaft(db, leute, weg, rollen) -> None:  # noqa: F811
    """The highest role before is what she loses; links from before do not give it back."""
    ziel = await _konto(db, 60, "doppelt", *((1, rolle) for rolle in rollen), (2, 3))
    _, token = await link_erzeugen(db, leute["admin"], "kursleiter", 1)
    await ROLLENWEGE[weg](db, leute["admin"], ziel)
    assert await _rollen(db, ziel) == [4, 4] and await _rolle(db, ziel, 2) == 3
    if rollen == (4, 4):
        await link_einloesen(db, token, ziel)
    else:
        with pytest.raises(LinkUngueltig):
            await link_einloesen(db, token, ziel)


@pytest.mark.parametrize("weg", ROLLENWEGE)
async def test_admin_in_irgendeiner_mitgliedschaft_zaehlt(db, leute, weg) -> None:  # noqa: F811
    ziel = await _konto(db, 60, "doppelt", (1, 4), (1, 1), (1, 1))
    with pytest.raises(HTTPException) as fehler:
        await ROLLENWEGE[weg](db, leute["maintainer"], ziel)
    assert fehler.value.status_code == 403
    await update_user_role(_request(), 1, leute["admin"].id, USER, db, leute["root"])
    with pytest.raises(HTTPException) as fehler:  # the last Admin, however many rows she has
        await ROLLENWEGE[weg](db, ziel, ziel)
    assert fehler.value.status_code == 400
    assert await _rollen(db, ziel) == [1, 1, 4]


LETZTER = {
    "gehen": (lambda db, _root, wer: leave_org(_request(), 1, db, wer), 400),
    "einzeln": (lambda db, root, wer: remove_user_from_org(_request(), 1, wer.id, db, root), 400),
    "stapel": (lambda db, root, wer: remove_batch_users_from_org(_request(), 1, [wer.id], db, root), 400),
    "alle": (lambda db, root, _wer: remove_all_users_from_org(_request(), 1, db, root), LETZTER_ADMIN),
    "schluessel": (lambda db, root, wer: remove_user_from_org_admin(
        APITokenUser(org_id=1, created_by_user_id=root.id), wer.id, db), 400),
    "verwaltung": (lambda db, root, wer: person_entfernen(db, root, 1, wer.id), LETZTER_ADMIN),
    "selbst": (lambda db, _root, wer: person_entfernen(db, wer, 1, wer.id), LETZTER_ADMIN),
    "rolle": (lambda db, root, wer: update_user_role(_request(), 1, wer.id, USER, db, root), 400),
    "rolle_schluessel": (lambda db, _root, wer: change_user_role(
        APITokenUser(org_id=1, created_by_user_id=wer.id), wer.id, 4, db), 400),
}


async def _zweite_zeile(db, wer: PublicUser, org_id: int) -> None:
    db.add(UserOrganization(user_id=wer.id, org_id=org_id, role_id=1, creation_date="", update_date=""))
    await db.commit()


@pytest.mark.parametrize("zeilen", [1, 2])
@pytest.mark.parametrize("weg", LETZTER)
async def test_der_letzte_admin_bleibt(db, leute, weg, zeilen) -> None:  # noqa: F811
    """Persons count, not rows; each way answers as it does with one row."""
    wer = leute["admin"]
    if zeilen == 2:
        await _zweite_zeile(db, wer, 1)
    aufruf, erwartet = LETZTER[weg]
    with pytest.raises((HTTPException, Verweigert)) as fehler:
        await aufruf(db, leute["root"], wer)
    antwort = getattr(fehler.value, "text", None) or fehler.value.detail
    assert erwartet in (antwort, getattr(fehler.value, "status_code", None)), antwort
    await db.rollback()
    assert await _rollen(db, wer) == [1] * zeilen


@pytest.mark.parametrize("weg", [weg for weg in LETZTER if weg != "alle"])
async def test_mit_einem_zweiten_admin_geht_es(db, leute, weg) -> None:  # noqa: F811
    await _konto(db, 60, "admin-zwei", (1, 1))
    await _zweite_zeile(db, leute["admin"], 1)
    await LETZTER[weg][0](db, leute["root"], leute["admin"])
    assert 1 not in await _rollen(db, leute["admin"])


@pytest.mark.parametrize("zweiter", [False, True])
async def test_konto_loeschen_zaehlt_admins_als_personen(db, leute, zweiter) -> None:  # noqa: F811
    """A provider goes with its only Admin, and stays if there is another."""
    await _zweite_zeile(db, leute["admin_b"], 2)
    if zweiter:
        await _konto(db, 60, "admin-zwei", (2, 1))
    with patch("src.services.users.emails.send_account_deleted_email"):
        await delete_user_by_id(_request(), db, leute["root"], leute["admin_b"].id)
    assert ((await db.execute(select(Organization.id).where(Organization.id == 2))).first() is not None) is zweiter


@pytest.mark.parametrize("vorhanden, neu", [("Schon@Example.com", "schon@example.com"),
                                            ("schon@example.com", "SCHON@example.com")])
async def test_gross_und_klein_macht_kein_zweites_konto(db, leute, vorhanden, neu) -> None:  # noqa: F811
    await _konto(db, 60, "schon-da", (2, 4), email=vorhanden)
    with pytest.raises(HTTPException) as fehler, \
         patch("src.services.admin.admin.check_limits_with_usage", new_callable=AsyncMock):
        await provision_user(APITokenUser(org_id=1, created_by_user_id=leute["admin"].id), email=neu, username="neu",
                             first_name="", last_name="", password=None, role_id=4, request=_request(), db_session=db)
    assert fehler.value.status_code == 409
    with pytest.raises(HTTPException) as fehler, \
         patch("src.services.users.users.check_limits_with_usage", new_callable=AsyncMock):
        await create_user(_request(), db, AnonymousUser(), UserCreate(
            email=neu, username="neu", password="Lang-genug-1234!", first_name="", last_name=""), 1)
    assert (fehler.value.status_code, fehler.value.detail) == (400, "Email or username is already in use")
    emails = (await db.execute(select(User.email).where(func.lower(User.email) == "schon@example.com"))).scalars().all()
    assert emails == [vorhanden]
