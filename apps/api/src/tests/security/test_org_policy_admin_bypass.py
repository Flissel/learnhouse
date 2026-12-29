"""An org admin whom the org's own sign-in rules stop cannot administer the org.

Two gates used to look only at the admin role: ``rbac_check`` (members, roles, invites, every org
setting) and the org-policy routes in ``routers/mfa.py``. A blocked admin could therefore switch the
rule off, or keep managing members. The policies here are the real ones, stored in the org's config.
"""

from datetime import datetime

import pytest
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient
from sqlmodel import select

from src.core.events.database import get_db_session
from src.db.organization_config import OrganizationConfig
from src.db.roles import Role
from src.db.user_mfa import UserMFA
from src.db.user_organizations import UserOrganization
from src.db.users import APITokenUser, InternalUser, User, UserUpdate
from src.routers.analytics import _verify_org_admin
from src.routers.mfa import router as mfa_router
from src.security.auth import get_authenticated_user
from src.security.session_context import SessionProvenance, set_session_provenance
from src.services.auth.mfa import get_user_mfa
from src.services.orgs.orgs import rbac_check
from src.services.orgs.users import (
    remove_batch_users_from_org,
    remove_user_from_org,
    update_user_role,
)
from src.services.users.users import delete_user_by_id, update_user

pytestmark = pytest.mark.asyncio

REQUIRE_2FA = {"require_2fa": True, "require_2fa_grace_days": 0, "require_2fa_enabled_at": "2026-01-01T00:00:00"}
SSO_ONLY = {"allowed_auth_methods": ["sso"]}
OWN_SESSIONS_ONLY = {"allow_central_session_sharing": False}

blocked_by_each_policy = pytest.mark.parametrize("security, code", [
    pytest.param(REQUIRE_2FA, "MFA_REQUIRED_BY_ORG", id="two_factor"),
    pytest.param(SSO_ONLY, "AUTH_METHOD_NOT_ALLOWED", id="method"),
    pytest.param(OWN_SESSIONS_ONLY, "SESSION_NOT_BOUND_TO_ORG", id="foreign_session"),
])


@pytest.fixture(autouse=True)
def _foreign_password_session():
    """Signed in with a password, for another org: every policy above refuses this session."""
    set_session_provenance(SessionProvenance(amr="password", org_id=999))
    yield
    set_session_provenance(None)


async def _policy(db, org_id, security) -> None:
    now = str(datetime.now())
    db.add(OrganizationConfig(
        org_id=org_id, config={"config_version": "2.0", "admin_toggles": {"security": security}},
        creation_date=now, update_date=now,
    ))
    await db.commit()


async def _enroll(db, user_id) -> None:
    now = str(datetime.now())
    db.add(UserMFA(user_id=user_id, secret_encrypted="ciphertext", confirmed_at=now,
                   creation_date=now, update_date=now))
    await db.commit()


async def _make_superadmin(db, user_id) -> None:
    user = (await db.execute(select(User).where(User.id == user_id))).scalars().one()
    user.is_superadmin = True
    db.add(user)
    await db.commit()


async def _security(db, org_id) -> dict:
    config = (
        await db.execute(select(OrganizationConfig.config).where(OrganizationConfig.org_id == org_id))
    ).scalars().one()
    return config["admin_toggles"]["security"]


async def _members(db) -> list[tuple]:
    return sorted(
        tuple(row) for row in
        (await db.execute(select(UserOrganization.user_id, UserOrganization.org_id, UserOrganization.role_id))).all()
    )


# --- The policy routes ------------------------------------------------------------------------


@pytest.fixture
async def client(db, admin_user):
    app = FastAPI()
    app.include_router(mfa_router, prefix="/auth")
    app.dependency_overrides[get_db_session] = lambda: db
    app.dependency_overrides[get_authenticated_user] = lambda: admin_user
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@blocked_by_each_policy
async def test_blocked_admin_cannot_change_the_policy(client, db, org, security, code):
    await _policy(db, org.id, security)

    response = await client.put(f"/auth/mfa/org-policy/{org.id}", json={
        "require_2fa": False, "allowed_auth_methods": ["password", "magic_login", "google", "sso"],
        "allow_central_session_sharing": True,
    })

    assert response.status_code == 403, response.text
    assert response.json()["detail"]["code"] == code
    assert await _security(db, org.id) == security


@blocked_by_each_policy
async def test_blocked_admin_cannot_use_the_other_policy_routes(client, db, org, regular_user, security, code):
    await _policy(db, org.id, security)
    await _enroll(db, regular_user.id)

    responses = [
        await client.get(f"/auth/mfa/org-policy/{org.id}/settings"),
        await client.get(f"/auth/mfa/org-compliance/{org.id}"),
        await client.post(f"/auth/mfa/org-reset/{org.id}/{regular_user.id}"),
    ]

    assert [r.status_code for r in responses] == [403, 403, 403]
    assert [r.json()["detail"]["code"] for r in responses] == [code] * 3
    assert await get_user_mfa(db, regular_user.id) is not None


@pytest.mark.parametrize("security", [REQUIRE_2FA, SSO_ONLY, OWN_SESSIONS_ONLY],
                         ids=["two_factor", "method", "foreign_session"])
async def test_compliant_admin_can_relax_the_policy(client, db, org, admin_user, security):
    await _policy(db, org.id, security)
    await _enroll(db, admin_user.id)
    set_session_provenance(SessionProvenance(amr="sso", org_id=org.id))

    response = await client.put(f"/auth/mfa/org-policy/{org.id}", json={
        "require_2fa": False, "allowed_auth_methods": ["password", "magic_login", "google", "sso"],
        "allow_central_session_sharing": True,
    })

    assert response.status_code == 200, response.text
    assert response.json()["require_2fa"] is False
    assert response.json()["allow_central_session_sharing"] is True


async def test_superadmin_remains_the_way_out(client, db, org, admin_user):
    """With every admin blocked, the platform superadmin can still switch the policy off."""
    await _policy(db, org.id, {**REQUIRE_2FA, **SSO_ONLY, **OWN_SESSIONS_ONLY})
    await _make_superadmin(db, admin_user.id)

    response = await client.put(f"/auth/mfa/org-policy/{org.id}", json={"require_2fa": False})

    assert response.status_code == 200, response.text
    assert response.json()["require_2fa"] is False


# --- rbac_check and what it guards ------------------------------------------------------------


@blocked_by_each_policy
@pytest.mark.parametrize("action", ["create", "update", "delete"])
async def test_rbac_check_refuses_a_blocked_admin(db, org, admin_user, mock_request, security, code, action):
    await _policy(db, org.id, security)
    with pytest.raises(HTTPException) as exc:
        await rbac_check(mock_request, org.org_uuid, admin_user, action, db)
    assert exc.value.status_code == 403
    assert exc.value.detail["code"] == code


@blocked_by_each_policy
async def test_blocked_admin_cannot_manage_members(
    db, org, admin_user, regular_user, mock_request, security, code
):
    await _policy(db, org.id, security)
    before = await _members(db)

    for call in (
        lambda: remove_user_from_org(mock_request, org.id, regular_user.id, db, admin_user),
        lambda: remove_batch_users_from_org(mock_request, org.id, [regular_user.id], db, admin_user),
        lambda: update_user_role(mock_request, org.id, regular_user.id, "role_admin", db, admin_user),
    ):
        with pytest.raises(HTTPException) as exc:
            await call()
        assert (exc.value.status_code, exc.value.detail["code"]) == (403, code)

    assert await _members(db) == before


@pytest.mark.parametrize("situation", ["no_policy", "second_factor", "grace_period", "allowed_method", "own_session"])
@pytest.mark.parametrize("action", ["create", "update", "delete"])
async def test_rbac_check_unchanged_when_no_policy_applies(db, org, admin_user, mock_request, action, situation):
    if situation == "second_factor":
        await _policy(db, org.id, REQUIRE_2FA)
        await _enroll(db, admin_user.id)
    elif situation == "grace_period":
        now = datetime.now().isoformat()
        await _policy(db, org.id, {**REQUIRE_2FA, "require_2fa_grace_days": 7, "require_2fa_enabled_at": now})
    elif situation == "allowed_method":
        await _policy(db, org.id, {"allowed_auth_methods": ["password"]})
    elif situation == "own_session":
        await _policy(db, org.id, OWN_SESSIONS_ONLY)
        set_session_provenance(SessionProvenance(amr="password", org_id=org.id))
    await rbac_check(mock_request, org.org_uuid, admin_user, action, db)


async def test_rbac_check_exemptions_under_a_policy(db, org, admin_user, regular_user, mock_request):
    await _policy(db, org.id, {**REQUIRE_2FA, **SSO_ONLY, **OWN_SESSIONS_ONLY})

    # Reading an org is public and stays so; machine identities carry their own boundary.
    assert await rbac_check(mock_request, org.org_uuid, admin_user, "read", db) is True
    assert await rbac_check(mock_request, org.org_uuid, InternalUser(), "update", db) is True
    token = APITokenUser(id=7, org_id=org.id, rights={"organizations": {"action_update": True}},
                         created_by_user_id=admin_user.id)
    assert await rbac_check(mock_request, org.org_uuid, token, "update", db) is True

    # A plain member gets the role answer, not the org's policy.
    with pytest.raises(HTTPException) as exc:
        await rbac_check(mock_request, org.org_uuid, regular_user, "update", db)
    assert exc.value.status_code == 403 and "admin status" in exc.value.detail


async def test_rbac_check_superadmin_is_exempt(db, org, admin_user, mock_request):
    await _policy(db, org.id, {**REQUIRE_2FA, **SSO_ONLY, **OWN_SESSIONS_ONLY})
    await _make_superadmin(db, admin_user.id)
    await rbac_check(mock_request, org.org_uuid, admin_user, "delete", db)


# --- Other people's accounts, and the member data of the org -----------------------------------


def _new_email(user) -> UserUpdate:
    return UserUpdate(username=user.username, first_name="", last_name="", email="changed@example.com")


async def _email(db, user_id) -> str | None:
    return (await db.execute(select(User.email).where(User.id == user_id))).scalars().first()


@pytest.mark.parametrize("security", [REQUIRE_2FA, SSO_ONLY, OWN_SESSIONS_ONLY],
                         ids=["two_factor", "method", "foreign_session"])
async def test_blocked_admin_cannot_touch_a_members_account(
    db, org, admin_user, regular_user, mock_request, security
):
    """Changing a member's email is taking the account over; deleting it removes the member."""
    await _policy(db, org.id, security)

    for call in (
        lambda: update_user(mock_request, db, regular_user.id, admin_user, _new_email(regular_user)),
        lambda: delete_user_by_id(mock_request, db, admin_user, regular_user.id),
    ):
        with pytest.raises(HTTPException) as exc:
            await call()
        assert exc.value.status_code == 403

    assert await _email(db, regular_user.id) == regular_user.email


async def test_admin_without_policy_still_edits_a_members_account(db, org, admin_user, regular_user, mock_request):
    await update_user(mock_request, db, regular_user.id, admin_user, _new_email(regular_user))
    assert await _email(db, regular_user.id) == "changed@example.com"


async def test_another_shared_org_does_not_stand_in_for_the_blocked_one(
    db, org, other_org, admin_user, regular_user, mock_request
):
    """An account is one across orgs: taking it over needs the admin role of each, under that org's policy."""
    now = str(datetime.now())
    for user_id, role_id in ((admin_user.id, 1), (regular_user.id, 4)):
        db.add(UserOrganization(user_id=user_id, org_id=other_org.id, role_id=role_id,
                                creation_date=now, update_date=now))
    role = (await db.execute(select(Role).where(Role.id == 1))).scalars().one()
    role.org_id = None  # the built-in Admin role belongs to no org
    db.add(role)
    await db.commit()
    await _policy(db, org.id, SSO_ONLY)

    with pytest.raises(HTTPException) as exc:
        await update_user(mock_request, db, regular_user.id, admin_user, _new_email(regular_user))
    assert exc.value.status_code == 403
    assert await _email(db, regular_user.id) == regular_user.email

    # Her name is no way into the account: the org whose policy the admin meets still grants that.
    renamed = UserUpdate(username=regular_user.username, email=regular_user.email, first_name="Renamed", last_name="")
    assert (await update_user(mock_request, db, regular_user.id, admin_user, renamed)).first_name == "Renamed"


async def test_global_role_of_a_blocked_org_grants_nothing(
    db, org, other_org, admin_user, regular_user, mock_request
):
    """Admin only in the blocked org, plain member in the other shared one."""
    now = str(datetime.now())
    for user_id in (admin_user.id, regular_user.id):
        db.add(UserOrganization(user_id=user_id, org_id=other_org.id, role_id=4,
                                creation_date=now, update_date=now))
    role = (await db.execute(select(Role).where(Role.id == 1))).scalars().one()
    role.org_id = None
    db.add(role)
    await db.commit()
    await _policy(db, org.id, SSO_ONLY)

    with pytest.raises(HTTPException) as exc:
        await update_user(mock_request, db, regular_user.id, admin_user, _new_email(regular_user))
    assert exc.value.status_code == 403


@pytest.mark.parametrize("blocked_here", [True, False], ids=["blocked_admin_here", "plain_member_here"])
async def test_admin_role_of_an_unrelated_org_grants_nothing_here(
    db, org, other_org, admin_user, regular_user, mock_request, blocked_here
):
    """The target is no member of the org where the caller is admin and meets every rule."""
    now = str(datetime.now())
    db.add(UserOrganization(user_id=admin_user.id, org_id=other_org.id, role_id=1,
                            creation_date=now, update_date=now))
    role = (await db.execute(select(Role).where(Role.id == 1))).scalars().one()
    role.org_id = None
    db.add(role)
    if not blocked_here:
        here = (await db.execute(select(UserOrganization).where(
            UserOrganization.user_id == admin_user.id, UserOrganization.org_id == org.id
        ))).scalars().one()
        here.role_id = 4
        db.add(here)
    await db.commit()
    if blocked_here:
        await _policy(db, org.id, SSO_ONLY)

    for call in (
        lambda: update_user(mock_request, db, regular_user.id, admin_user, _new_email(regular_user)),
        lambda: delete_user_by_id(mock_request, db, admin_user, regular_user.id),
    ):
        with pytest.raises(HTTPException) as exc:
            await call()
        assert exc.value.status_code == 403


async def test_own_profile_stays_editable_under_a_policy(db, org, admin_user, mock_request):
    await _policy(db, org.id, REQUIRE_2FA)
    await update_user(mock_request, db, admin_user.id, admin_user, _new_email(admin_user))
    assert await _email(db, admin_user.id) == "changed@example.com"


@blocked_by_each_policy
async def test_blocked_admin_cannot_read_analytics_and_audit(db, org, admin_user, security, code):
    await _policy(db, org.id, security)
    with pytest.raises(HTTPException) as exc:
        await _verify_org_admin(admin_user.id, org.id, db)
    assert (exc.value.status_code, exc.value.detail["code"]) == (403, code)
