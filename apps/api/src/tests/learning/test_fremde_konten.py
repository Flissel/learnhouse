"""Who changes or deletes another person's account, with LearnHouse's own roles and their real rights.

An account is one across all providers: whoever sets its e-mail address can have its password reset."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from fastapi import HTTPException
from sqlalchemy import select, update

from src.db.organization_config import OrganizationConfig
from src.db.organizations import Organization
from src.db.resource_authors import ResourceAuthorshipEnum
from src.db.users import APITokenUser, PublicUser, User, UserUpdate
from src.routers.mfa import api_org_reset_member_mfa
from src.security.session_context import SessionProvenance, set_session_provenance
from src.services.admin.admin import anonymize_user, issue_magic_link, issue_user_token, update_user_profile
from src.services.users.users import delete_user_by_id, update_user
from src.tests.learning.test_adminrolle import ALLES, _eigene_rolle
from src.tests.learning.test_kursleitung import _beteiligt, _konto, _ohne_nebenwirkungen, leute  # noqa: F401
from src.tests.learning.test_sichtbarkeit import _ohne_sitzungsherkunft, _request, kurs  # noqa: F401  (fixtures)


@pytest.fixture(autouse=True)
def _ohne_post():
    with patch("src.services.users.emails.send_account_deleted_email"):
        yield


@pytest.fixture
async def ziele(db, leute) -> dict[str, PublicUser]:  # noqa: F811
    """Whom it may hit, by what the account is."""
    await _eigene_rolle(db, 70, 1, 4, roles=ALLES)
    ziele = {
        "admin": await _konto(db, 60, "admin-zwei", (1, 1)),
        "root": await _konto(db, 61, "root-mitglied", (1, 4), superadmin=True),
        "admin_in_b": await _konto(db, 62, "in-b-admin", (1, 4), (2, 1)),
        "auch_in_b": await _konto(db, 63, "in-b-mitglied", (1, 4), (2, 4)),
        "mehr_rechte": await _konto(db, 64, "eigene-rolle", (1, 70)),
        "leitend": await _konto(db, 65, "leitend", (1, 4)),
        "teilnehmend": await _konto(db, 66, "teilnehmend", (1, 4)),
    }
    await _beteiligt(db, ziele["leitend"].id, ResourceAuthorshipEnum.MAINTAINER)
    return ziele


async def _stand(db, wer: PublicUser) -> tuple | None:
    zeile = await db.execute(select(User.email, User.username, User.first_name, User.password).where(User.id == wer.id))
    return tuple(z) if (z := zeile.first()) else None


async def _status(weg) -> int:
    try:
        await weg
    except HTTPException as fehler:
        return fehler.status_code
    return 200


def _neu(ziel: PublicUser, **werte) -> UserUpdate:
    return UserUpdate(**{"email": ziel.email, "username": ziel.username, "first_name": ziel.first_name,
                         "last_name": ziel.last_name} | werte)


async def _aendern(db, wer: PublicUser, ziel: PublicUser, **werte) -> int:
    return await _status(update_user(_request(), db, ziel.id, wer, _neu(ziel, **werte)))


def _anmelden(schluessel: APITokenUser, ziel: PublicUser, db) -> list:
    """The ways in which an API key signs in as somebody."""
    return [issue_user_token(schluessel, ziel.id, db),
            issue_magic_link(schluessel, ziel.id, None, 300, "test-org", _request(), db)]


VERWEIGERT = [
    ("maintainer", "admin"), ("maintainer", "root"), ("maintainer", "admin_in_b"), ("maintainer", "auch_in_b"),
    ("maintainer", "mehr_rechte"), ("maintainer", "leitend"),
    ("admin", "root"), ("admin", "admin_in_b"), ("admin", "auch_in_b"),
]
ERLAUBT = [("maintainer", "teilnehmend"), ("admin", "teilnehmend"), ("admin", "admin"), ("admin", "leitend"),
           ("admin", "mehr_rechte"), ("root", "root"), ("root", "admin_in_b")]


@pytest.mark.parametrize("wer, wen", VERWEIGERT)
async def test_wer_weniger_darf_uebernimmt_kein_konto(db, leute, ziele, wer, wen) -> None:  # noqa: F811
    ziel, vorher = ziele[wen], await _stand(db, ziele[wen])
    assert await _aendern(db, leute[wer], ziel, email="uebernommen@example.com") == 403
    assert await _aendern(db, leute[wer], ziel, username="uebernommen") == 403
    assert await _status(delete_user_by_id(_request(), db, leute[wer], ziel.id)) == 403
    assert await _stand(db, ziel) == vorher


@pytest.mark.parametrize("wer, wen", ERLAUBT)
async def test_mit_mindestens_gleichen_rechten_wie_bisher(db, leute, ziele, wer, wen) -> None:  # noqa: F811
    ziel = ziele[wen]
    assert await _aendern(db, leute[wer], ziel, email="neu@example.com", username="neuer-name") == 200
    assert (await _stand(db, ziel))[:2] == ("neu@example.com", "neuer-name")
    # Deleting takes the right to it, which role 2 has never had.
    erwartet = 403 if wer == "maintainer" else 200
    assert await _status(delete_user_by_id(_request(), db, leute[wer], ziel.id)) == erwartet
    assert (await _stand(db, ziel) is None) == (erwartet == 200)


@pytest.mark.parametrize("wen", ["admin", "admin_in_b"])
async def test_name_und_bild_bleiben_aenderbar(db, leute, ziele, wen) -> None:  # noqa: F811
    ziel = ziele[wen]
    assert await _aendern(db, leute["maintainer"], ziel, first_name="Anders", avatar_image="bild.png") == 200
    assert (await _stand(db, ziel))[:3] == (ziel.email, ziel.username, "Anders")


@pytest.mark.parametrize("wer, erwartet", [("maintainer", 403), ("admin", 403), ("root", 200)])
async def test_ein_root_konto_aendert_nur_root(db, leute, ziele, wer, erwartet) -> None:  # noqa: F811
    """Not even its name: no provider renames whoever runs the platform."""
    ziel, vorher = ziele["root"], await _stand(db, ziele["root"])
    assert await _aendern(db, leute[wer], ziel, first_name="Anders", bio="Anders") == erwartet
    assert (await _stand(db, ziel) == vorher) == (erwartet == 403)


@pytest.mark.parametrize("wer", ["admin", "root", "admin_in_b", "teilnehmend"])
async def test_das_eigene_konto_bleibt_frei(db, ziele, wer) -> None:
    ich = ziele[wer]
    assert await _aendern(db, ich, ich, email="ich@example.com", username="ich") == 200
    assert (await _stand(db, ich))[:2] == ("ich@example.com", "ich")
    assert await _status(delete_user_by_id(_request(), db, ich, ich.id)) == 200


async def test_admin_auch_dort_darf(db, leute, ziele) -> None:  # noqa: F811
    """In every provider of the person, not in one of them."""
    beide = await _konto(db, 67, "admin-beide", (1, 1), (2, 1))
    a_admin_b_maintainer = await _konto(db, 68, "admin-a-maintainer-b", (1, 1), (2, 2))
    assert await _aendern(db, a_admin_b_maintainer, ziele["admin_in_b"], email="neu@example.com") == 403
    assert await _aendern(db, a_admin_b_maintainer, ziele["auch_in_b"], email="neu@example.com") == 200
    assert await _aendern(db, beide, ziele["admin_in_b"], email="neu-b@example.com") == 200


@pytest.mark.parametrize("ersteller, wen", [
    *(("admin", wen) for wen in ("admin", "root", "admin_in_b", "auch_in_b")),
    *(("maintainer", wen) for wen in ("mehr_rechte", "leitend")), ("root", "admin"), ("root", "auch_in_b"),
])
async def test_schluessel_uebernimmt_kein_konto(db, leute, ziele, ersteller, wen) -> None:  # noqa: F811
    schluessel = APITokenUser(org_id=1, created_by_user_id=leute[ersteller].id)
    ziel, vorher = ziele[wen], await _stand(db, ziele[wen])
    for feld in ({"email": "uebernommen@example.com"}, {"username": "uebernommen"}):
        assert await _status(update_user_profile(schluessel, ziel.id, feld, db)) == 403
    assert await _status(anonymize_user(schluessel, ziel.id, db)) == 403
    for weg in _anmelden(schluessel, ziel, db):
        assert await _status(weg) == 403
    assert await _stand(db, ziel) == vorher
    gleich = {"email": ziel.email, "username": ziel.username, "first_name": "Anders"}
    assert await _status(update_user_profile(schluessel, ziel.id, gleich, db)) == (403 if wen == "root" else 200)


async def test_schluessel_aendert_teilnehmende_des_anbieters(db, leute, ziele) -> None:  # noqa: F811
    schluessel = APITokenUser(org_id=1, created_by_user_id=leute["admin"].id)
    ziel = ziele["teilnehmend"]
    assert await _status(update_user_profile(schluessel, ziel.id, {"email": "neu@example.com"}, db)) == 200
    assert (await _stand(db, ziel))[0] == "neu@example.com"
    for weg in _anmelden(schluessel, ziel, db):
        assert await _status(weg) == 200
    with patch("src.services.admin.admin.dispatch_webhooks"):
        assert await _status(anonymize_user(schluessel, ziel.id, db)) == 200


@pytest.mark.parametrize("rechte, anmelden, loeschen", [
    ({}, 403, 403), ({"action_update": True}, 200, 403), ({"action_delete": True}, 403, 200),
])
async def test_schluessel_braucht_das_recht_des_erstellers(
    db, leute, ziele, rechte, anmelden, loeschen  # noqa: F811
) -> None:
    """A key takes ``roles.action_create`` to make, which says nothing about persons."""
    await _eigene_rolle(db, 71, 1, 4, roles={"action_create": True}, users=rechte)
    wer, ziel = await _konto(db, 69, "nur-schluessel", (1, 71)), ziele["teilnehmend"]
    schluessel, vorher = APITokenUser(org_id=1, created_by_user_id=wer.id), await _stand(db, ziel)
    for weg in _anmelden(schluessel, ziel, db):
        assert await _status(weg) == anmelden
    assert await _status(update_user_profile(schluessel, ziel.id, {"email": "neu@example.com"}, db)) == anmelden
    assert (await _stand(db, ziel) == vorher) == (anmelden == 403)
    with patch("src.services.admin.admin.dispatch_webhooks"):
        assert await _status(anonymize_user(schluessel, ziel.id, db)) == loeschen


@pytest.mark.parametrize("wer, wen, erwartet", [(*paar, 403) for paar in VERWEIGERT]
                         + [(*paar, 200) for paar in ERLAUBT if paar[0] != "root"])
async def test_zweiter_faktor_nach_derselben_regel(db, leute, ziele, wer, wen, erwartet) -> None:  # noqa: F811
    """It hangs on the account, not on the membership."""
    assert await _status(api_org_reset_member_mfa(1, ziele[wen].id, db, leute[wer])) == erwartet


# --- The shared demo: every visitor is an Admin there --------------------------------------------


@pytest.fixture
async def demo(db, other_org) -> int:
    await db.execute(update(Organization).where(Organization.id == other_org.id).values(is_demo=True))
    await db.commit()
    return other_org.id


async def test_demo_gibt_kein_recht_an_fremden_konten(db, leute, demo) -> None:  # noqa: F811
    besuch = await _konto(db, 70, "besuch-eins", (demo, 1))
    anderer = await _konto(db, 71, "besuch-zwei", (demo, 1))
    lernend = await _konto(db, 72, "besuch-lernend", (demo, 4))
    auch_in_a = await _konto(db, 73, "besuch-aus-a", (1, 4), (demo, 1))
    for ziel in (anderer, lernend, auch_in_a):
        vorher = await _stand(db, ziel)
        assert await _aendern(db, besuch, ziel, email="uebernommen@example.com") == 403
        assert await _status(delete_user_by_id(_request(), db, besuch, ziel.id)) == 403
        schluessel = APITokenUser(org_id=demo, created_by_user_id=besuch.id)
        assert await _status(update_user_profile(schluessel, ziel.id, {"email": "neu@example.com"}, db)) == 403
        for weg in _anmelden(schluessel, ziel, db):
            assert await _status(weg) == 403
        assert await _stand(db, ziel) == vorher
    assert await _aendern(db, besuch, besuch, email="ich@example.com") == 200
    assert await _aendern(db, leute["root"], anderer, email="von-root@example.com") == 200


async def test_besuch_der_demo_steht_dem_eigenen_admin_nicht_im_weg(db, leute, demo) -> None:  # noqa: F811
    ziel = await _konto(db, 73, "besuch-aus-a", (1, 4), (demo, 1))
    schluessel = APITokenUser(org_id=1, created_by_user_id=leute["admin"].id)
    assert await _aendern(db, leute["admin"], ziel, email="neu@example.com") == 200
    assert await _status(update_user_profile(schluessel, ziel.id, {"email": "neuer@example.com"}, db)) == 200
    assert await _status(delete_user_by_id(_request(), db, leute["admin"], ziel.id)) == 200


# --- Sign-in rules of the providers whose role she acts on ----------------------------------------


@pytest.fixture
async def nur_sso_in_b(db, other_org):
    """B asks for single sign-on; the session at hand is one with a password."""
    db.add(OrganizationConfig(org_id=other_org.id, creation_date="", update_date="", config={
        "config_version": "2.0", "admin_toggles": {"security": {"allowed_auth_methods": ["sso"]}}}))
    await db.commit()
    set_session_provenance(SessionProvenance(amr="password", org_id=1))
    yield
    set_session_provenance(None)


async def test_anmelderegel_jedes_anbieters_gilt(db, leute, ziele, nur_sso_in_b) -> None:  # noqa: F811
    beide = await _konto(db, 67, "admin-beide", (1, 1), (2, 1))
    for wen in ("admin_in_b", "auch_in_b"):
        vorher = await _stand(db, ziele[wen])
        assert await _aendern(db, beide, ziele[wen], email="uebernommen@example.com") == 403
        assert await _status(delete_user_by_id(_request(), db, beide, ziele[wen].id)) == 403
        assert await _status(api_org_reset_member_mfa(1, ziele[wen].id, db, beide)) == 403
        assert await _stand(db, ziele[wen]) == vorher
    # Only in A: B's rule has no say. Her own account and Root are exempt.
    assert await _aendern(db, beide, ziele["teilnehmend"], email="neu@example.com") == 200
    assert await _aendern(db, beide, beide, email="ich@example.com") == 200
    assert await _aendern(db, leute["root"], ziele["admin_in_b"], email="von-root@example.com") == 200


async def test_schluessel_haengt_nicht_an_der_anmeldung_des_erstellers(db, leute, ziele) -> None:  # noqa: F811
    """The creator is not the one asking: a request by key has no session to judge."""
    db.add(OrganizationConfig(org_id=1, creation_date="", update_date="", config={
        "config_version": "2.0", "admin_toggles": {"security": {
            "require_2fa": True, "require_2fa_grace_days": 0, "require_2fa_enabled_at": "2026-01-01T00:00:00"}}}))
    await db.commit()
    schluessel = APITokenUser(org_id=1, created_by_user_id=leute["admin"].id)
    assert await _status(update_user_profile(schluessel, ziele["teilnehmend"].id, {"email": "n@example.com"}, db)) == 200
