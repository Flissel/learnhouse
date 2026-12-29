"""An API key does to persons, memberships and groups only what whoever made it may still do in person."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from src.db.usergroup_resources import UserGroupResource
from src.db.usergroup_user import UserGroupUser
from src.db.usergroups import UserGroup, UserGroupCreate, UserGroupUpdate
from src.db.user_organizations import UserOrganization
from src.db.users import APITokenUser, PublicUser, User
from src.services.admin import admin
from src.services.learning.verwaltung import person_entfernen
from src.services.users import usergroups
from src.tests.learning.test_adminrolle import ALLES, _eigene_rolle
from src.tests.learning.test_anbieter_sperre import _an_der_sperre, _bekommt
from src.tests.learning.test_austritt import KURS
from src.tests.learning.test_kursleitung import _konto, _ohne_nebenwirkungen, leute  # noqa: F401  (fixtures)
from src.tests.learning.test_sichtbarkeit import _ohne_sitzungsherkunft, _request, kurs  # noqa: F401  (fixtures)

GRUPPE, LEERE = 501, 502  # with a member and the course; with neither


@pytest.fixture(autouse=True)
def _ohne_netz():
    with patch.multiple("src.services.admin.admin", check_limits_with_usage=AsyncMock(),
                        increase_feature_usage=AsyncMock(), notify_user_joined_org=AsyncMock(), track=AsyncMock()), \
         patch.multiple("src.services.users.usergroups", check_limits_with_usage=AsyncMock(),
                        increase_feature_usage=AsyncMock(), decrease_feature_usage=AsyncMock(),
                        dispatch_webhooks=AsyncMock()):
        yield


def _schluessel(wer: PublicUser) -> APITokenUser:
    return APITokenUser(org_id=1, created_by_user_id=wer.id, rights={"usergroups": ALLES, "users": ALLES})


async def _bringt_mit(db, art: str, leute) -> PublicUser:  # noqa: F811
    """Whoever made the key, as she is now."""
    if art in ("admin", "maintainer"):
        return leute[art]
    if art == "entfernt":
        wer = await _konto(db, 60, "ersteller", (1, 1))
        await person_entfernen(db, leute["admin"], 1, wer.id)
        return wer
    if art.startswith("rolle_"):
        return await _konto(db, 60, "ersteller", (1, int(art[-1])))
    rechte = {"nur_schluessel": {"roles": {"action_create": True}},
              "personenrecht": {"users": ALLES}, "gruppenrecht": {"usergroups": ALLES}}[art]
    await _eigene_rolle(db, 80, 1, 4, **rechte)
    return await _konto(db, 60, "ersteller", (1, 80))


PERSONEN = {
    "entfernen": lambda db, s, ziel: admin.remove_user_from_org_admin(s, ziel.id, db),
    "rolle": lambda db, s, ziel: admin.change_user_role(s, ziel.id, 4, db),
    "name": lambda db, s, ziel: admin.update_user_profile(s, ziel.id, {"first_name": "Anders"}, db),
    "anlegen": lambda db, s, _ziel: admin.provision_user(
        s, email="neu@example.com", username="neu", first_name="", last_name="", password=None, role_id=4,
        request=_request(), db_session=db),
}
GRUPPEN = {
    "gruppe_anlegen": lambda db, s, _ziel: admin.create_usergroup(s, "Neu", "", db),
    "gruppe_loeschen": lambda db, s, _ziel: admin.delete_usergroup(s, "usergroup_voll", db),
    "platz_geben": lambda db, s, ziel: admin.add_usergroup_member(s, "usergroup_leer", ziel.id, db),
    "platz_nehmen": lambda db, s, ziel: admin.remove_usergroup_member(s, "usergroup_voll", ziel.id, db),
    "kurs_geben": lambda db, s, _ziel: admin.add_course_to_usergroup(s, "usergroup_leer", KURS, db),
    "kurs_nehmen": lambda db, s, _ziel: admin.remove_course_from_usergroup(s, "usergroup_voll", KURS, db),
    "seite_anlegen": lambda db, s, _ziel: usergroups.create_usergroup(
        _request(), db, s, UserGroupCreate(name="Neu", description="", org_id=1)),
    "seite_aendern": lambda db, s, _ziel: usergroups.update_usergroup_by_id(
        _request(), db, s, GRUPPE, UserGroupUpdate(name="Anders", description="")),
    "seite_loeschen": lambda db, s, _ziel: usergroups.delete_usergroup_by_id(_request(), db, s, GRUPPE),
    "seite_platz_geben": lambda db, s, ziel: usergroups.add_users_to_usergroup(
        _request(), db, s, LEERE, str(ziel.id)),
    "seite_platz_nehmen": lambda db, s, ziel: usergroups.remove_users_from_usergroup(
        _request(), db, s, GRUPPE, str(ziel.id)),
    "seite_kurs_geben": lambda db, s, _ziel: usergroups.add_resources_to_usergroup(_request(), db, s, LEERE, KURS),
    "seite_kurs_nehmen": lambda db, s, _ziel: usergroups.remove_resources_from_usergroup(
        _request(), db, s, GRUPPE, KURS),
}


async def _gruppen(db, ziel: PublicUser) -> None:
    for nummer, name in ((GRUPPE, "voll"), (LEERE, "leer")):
        db.add(UserGroup(id=nummer, name=name, description="", org_id=1, usergroup_uuid=f"usergroup_{name}",
                         creation_date="", update_date=""))
    await db.commit()
    db.add(UserGroupUser(usergroup_id=GRUPPE, user_id=ziel.id, org_id=1, creation_date="", update_date=""))
    db.add(UserGroupResource(usergroup_id=GRUPPE, resource_uuid=KURS, org_id=1, creation_date="", update_date=""))
    await db.commit()


async def _stand(db) -> list:
    """Everything a key may write here."""
    return [sorted(map(repr, (await db.execute(select(*spalten))).all())) for spalten in (
        (User.id, User.first_name),
        (UserOrganization.user_id, UserOrganization.role_id, UserOrganization.update_date),
        (UserGroup.id, UserGroup.name), (UserGroupUser.usergroup_id, UserGroupUser.user_id),
        (UserGroupResource.usergroup_id, UserGroupResource.resource_uuid),
    )]


async def _status(weg) -> int:
    try:
        await weg
    except HTTPException as fehler:
        return fehler.status_code
    return 200


@pytest.mark.parametrize("ziel", ["mitglied", "kursleiter"])  # role 4 and role 3
@pytest.mark.parametrize("weg", PERSONEN | GRUPPEN)
@pytest.mark.parametrize("ersteller", ["rolle_4", "rolle_3", "entfernt", "nur_schluessel"])
async def test_wer_es_nicht_mehr_darf_dessen_schluessel_auch_nicht(
    db, leute, ersteller, weg, ziel  # noqa: F811
) -> None:
    ziel = leute[ziel]
    await _gruppen(db, ziel)
    schluessel = _schluessel(await _bringt_mit(db, ersteller, leute))
    vorher = await _stand(db)
    assert await _status((PERSONEN | GRUPPEN)[weg](db, schluessel, ziel)) == 403
    await db.rollback()
    assert await _stand(db) == vorher


@pytest.mark.parametrize("ersteller, wege", [
    ("admin", PERSONEN | GRUPPEN), ("maintainer", PERSONEN | GRUPPEN),
    ("personenrecht", PERSONEN), ("gruppenrecht", GRUPPEN),
], ids=lambda wert: wert if isinstance(wert, str) else "")
async def test_wer_es_darf_dessen_schluessel_auch(db, leute, ersteller, wege) -> None:  # noqa: F811
    ziel = leute["mitglied"]
    schluessel = _schluessel(await _bringt_mit(db, ersteller, leute))
    for name, weg in wege.items():
        await _gruppen(db, ziel)
        vorher = await _stand(db)
        assert await _status(weg(db, schluessel, ziel)) == 200, name
        assert await _stand(db) != vorher, name
        await _zuruecksetzen(db, ziel)


async def _zuruecksetzen(db, ziel: PublicUser) -> None:
    for modell in (UserGroupUser, UserGroupResource, UserGroup):
        for zeile in (await db.execute(select(modell))).scalars().all():
            await db.delete(zeile)
        await db.commit()
    if not (await db.execute(select(UserOrganization.id).where(UserOrganization.user_id == ziel.id))).first():
        db.add(UserOrganization(user_id=ziel.id, org_id=1, role_id=4, creation_date="", update_date=""))
        await db.commit()


@pytest.mark.parametrize("ziel", ["mitglied", "kursleiter"])
@pytest.mark.parametrize("weg", ["entfernen", "rolle"])
async def test_gefragt_wird_nach_der_sperre(db, engine, leute, monkeypatch, weg, ziel) -> None:  # noqa: F811
    wer, ziel = await _konto(db, 60, "ersteller", (1, 1)), leute[ziel]
    _an_der_sperre(monkeypatch, engine, _bekommt(wer.id, 4))
    assert await _status(PERSONEN[weg](db, _schluessel(wer), ziel)) == 403
