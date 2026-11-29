"""VibeMind fork: the one narrow exception to the impersonation rule for magic links.

``LEARNHOUSE_MAGIC_LINK_ADMIN_AUSNAHME="<token_id>:<user_id>"`` lets exactly that org API token issue a
magic link for exactly that account, even if it is an org Admin. Unset = upstream rule. Never for a
superadmin, never for another token or account, never through ``issue_user_token``. Such a link lives
60 seconds, and each use leaves a warning line without the token. All data is invented.
"""

import logging
from datetime import datetime
from unittest.mock import patch

import pytest
from fastapi import HTTPException

from src.db.user_organizations import UserOrganization
from src.db.users import APITokenUser, SuperadminAPITokenUser, User
from src.security.rbac.constants import ADMIN_ROLE_ID, MAINTAINER_ROLE_ID
from src.services.admin.admin import (
    MAGIC_LINK_ADMIN_EXCEPTION_ENV,
    issue_magic_link,
    issue_user_token,
)

TOKEN_ID = 41
ADMIN_ID = 70
OTHER_ADMIN_ID = 71
SUPER_ID = 72
MEMBER_ROLE_ID = 4
BASE = "src.services.admin.admin.get_base_url_from_request"
JWT = "src.services.admin.admin.create_access_token"


def _token(org_id: int, token_id: int = TOKEN_ID) -> APITokenUser:
    return APITokenUser(
        id=token_id, user_uuid="apitoken_beispiel", username="api_token", org_id=org_id,
        rights=None, token_name="Beispiel", created_by_user_id=1,
    )


async def _member(db, org_id: int, *, user_id: int, role_id: int, is_superadmin: bool = False) -> User:
    u = User(
        id=user_id, username=f"person{user_id}", first_name="Bei", last_name="Spiel",
        email=f"person{user_id}@example.org", password="hashed", user_uuid=f"user_beispiel{user_id}",
        is_superadmin=is_superadmin, creation_date=str(datetime.now()), update_date=str(datetime.now()),
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    db.add(UserOrganization(user_id=u.id, org_id=org_id, role_id=role_id,
                            creation_date=str(datetime.now()), update_date=str(datetime.now())))
    await db.commit()
    return u


async def _link(token, user_id, mock_request, db, ttl_seconds=900):
    return await issue_magic_link(
        token_user=token, user_id=user_id, redirect_to="/kurse", ttl_seconds=ttl_seconds,
        org_slug="beispiel-org", request=mock_request, db_session=db,
    )


@pytest.fixture
def ausnahme(monkeypatch):
    monkeypatch.setenv(MAGIC_LINK_ADMIN_EXCEPTION_ENV, f"{TOKEN_ID}:{ADMIN_ID}")


class TestWithoutTheVariable:
    async def test_unset_or_empty_the_admin_stays_refused(self, db, org, mock_request, monkeypatch):
        await _member(db, org.id, user_id=ADMIN_ID, role_id=ADMIN_ROLE_ID)
        for value in (None, "", "   "):
            if value is None:
                monkeypatch.delenv(MAGIC_LINK_ADMIN_EXCEPTION_ENV, raising=False)
            else:
                monkeypatch.setenv(MAGIC_LINK_ADMIN_EXCEPTION_ENV, value)
            with pytest.raises(HTTPException) as exc:
                await _link(_token(org.id), ADMIN_ID, mock_request, db)
            assert exc.value.status_code == 403

    @pytest.mark.parametrize("value", ["41", "41:", ":70", "41:70,41:71", "41;70", "0:70", "41:0",
                                       "-41:70", "41 : 70", "abc:70", "41:70:1"])
    async def test_malformed_counts_as_none_and_warns(self, db, org, mock_request, monkeypatch, caplog, value):
        await _member(db, org.id, user_id=ADMIN_ID, role_id=ADMIN_ROLE_ID)
        monkeypatch.setenv(MAGIC_LINK_ADMIN_EXCEPTION_ENV, value)
        caplog.set_level(logging.WARNING)
        with pytest.raises(HTTPException) as exc:
            await _link(_token(org.id), ADMIN_ID, mock_request, db)
        assert exc.value.status_code == 403
        assert "malformed" in caplog.text


class TestTheOnePair:
    @patch(BASE, return_value="https://lernen.example.org")
    @patch(JWT, return_value="magic_jwt_beispiel")
    async def test_the_configured_pair_gets_a_60_second_link_and_a_warning(
        self, mock_create, mock_base, db, org, mock_request, ausnahme, caplog,
    ):
        await _member(db, org.id, user_id=ADMIN_ID, role_id=ADMIN_ROLE_ID)
        caplog.set_level(logging.WARNING)
        result = await _link(_token(org.id), ADMIN_ID, mock_request, db, ttl_seconds=900)
        assert result["token"] == "magic_jwt_beispiel"
        assert mock_create.call_args.kwargs["expires_delta"].total_seconds() == 60
        assert mock_create.call_args.kwargs["data"]["redirect_to"] == "/kurse"
        assert f"token_id={TOKEN_ID} user_id={ADMIN_ID}" in caplog.text
        assert "magic_jwt_beispiel" not in caplog.text

    @patch(BASE, return_value="https://lernen.example.org")
    @patch(JWT, return_value="magic_jwt_beispiel")
    async def test_a_maintainer_as_the_pair_works_too(self, mock_create, mock_base, db, org, mock_request, monkeypatch):
        await _member(db, org.id, user_id=ADMIN_ID, role_id=MAINTAINER_ROLE_ID)
        monkeypatch.setenv(MAGIC_LINK_ADMIN_EXCEPTION_ENV, f"{TOKEN_ID}:{ADMIN_ID}")
        await _link(_token(org.id), ADMIN_ID, mock_request, db)
        assert mock_create.call_args.kwargs["expires_delta"].total_seconds() == 60

    @patch(BASE, return_value="https://lernen.example.org")
    @patch(JWT, return_value="magic_jwt_beispiel")
    async def test_ordinary_members_keep_the_normal_ttl(self, mock_create, mock_base, db, org, mock_request, ausnahme):
        member = await _member(db, org.id, user_id=80, role_id=MEMBER_ROLE_ID)
        await _link(_token(org.id), member.id, mock_request, db, ttl_seconds=300)
        assert mock_create.call_args.kwargs["expires_delta"].total_seconds() == 300


class TestEverythingElseStaysRefused:
    async def test_another_token_of_the_same_org(self, db, org, mock_request, ausnahme):
        await _member(db, org.id, user_id=ADMIN_ID, role_id=ADMIN_ROLE_ID)
        with pytest.raises(HTTPException) as exc:
            await _link(_token(org.id, token_id=TOKEN_ID + 1), ADMIN_ID, mock_request, db)
        assert exc.value.status_code == 403

    async def test_another_admin_account(self, db, org, mock_request, ausnahme):
        await _member(db, org.id, user_id=ADMIN_ID, role_id=ADMIN_ROLE_ID)
        await _member(db, org.id, user_id=OTHER_ADMIN_ID, role_id=ADMIN_ROLE_ID)
        with pytest.raises(HTTPException) as exc:
            await _link(_token(org.id), OTHER_ADMIN_ID, mock_request, db)
        assert exc.value.status_code == 403

    async def test_a_superadmin_even_as_the_configured_account(self, db, org, mock_request, monkeypatch):
        await _member(db, org.id, user_id=SUPER_ID, role_id=ADMIN_ROLE_ID, is_superadmin=True)
        monkeypatch.setenv(MAGIC_LINK_ADMIN_EXCEPTION_ENV, f"{TOKEN_ID}:{SUPER_ID}")
        with pytest.raises(HTTPException) as exc:
            await _link(_token(org.id), SUPER_ID, mock_request, db)
        assert exc.value.status_code == 403
        assert "superadmin" in str(exc.value.detail)

    async def test_a_subclass_of_the_token_type_does_not_count(self, db, org, mock_request, ausnahme):
        class OtherToken(APITokenUser):
            pass

        await _member(db, org.id, user_id=ADMIN_ID, role_id=ADMIN_ROLE_ID)
        token = OtherToken(id=TOKEN_ID, org_id=org.id)
        with pytest.raises(HTTPException) as exc:
            await _link(token, ADMIN_ID, mock_request, db)
        assert exc.value.status_code == 403

    def test_a_superadmin_token_is_a_different_type(self):
        assert not issubclass(SuperadminAPITokenUser, APITokenUser)

    async def test_issue_user_token_ignores_the_exception(self, db, org, ausnahme):
        await _member(db, org.id, user_id=ADMIN_ID, role_id=ADMIN_ROLE_ID)
        with pytest.raises(HTTPException) as exc:
            await issue_user_token(_token(org.id), ADMIN_ID, db)
        assert exc.value.status_code == 403
