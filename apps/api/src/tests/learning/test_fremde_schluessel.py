"""Who takes over or changes another person's API key: it acts with what its creator may do."""

from __future__ import annotations

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from src.db.api_tokens import APIToken, APITokenCreate, APITokenUpdate
from src.services.api_tokens.api_tokens import (
    create_api_token,
    regenerate_api_token,
    update_api_token,
    validate_api_token_for_auth,
)
from src.tests.learning.test_adminrolle import ALLES, _eigene_rolle
from src.tests.learning.test_kursleitung import _konto, _ohne_nebenwirkungen, leute  # noqa: F401  (fixtures)
from src.tests.learning.test_sichtbarkeit import _ohne_sitzungsherkunft, _request, kurs  # noqa: F401  (fixtures)


@pytest.fixture
async def schluessel(db, leute) -> dict:  # noqa: F811
    """A key made by the Admin of A, and accounts whose own role lets them handle keys."""
    await _eigene_rolle(db, 70, 1, 4, roles=ALLES)
    leute["erstellerin"] = await _konto(db, 60, "schluessel-eins", (1, 70))
    leute["andere"] = await _konto(db, 61, "schluessel-zwei", (1, 70))
    leute["admin_zwei"] = await _konto(db, 62, "admin-zwei", (1, 1))
    return {
        wer: await create_api_token(_request(), db, APITokenCreate(name=f"Von {wer}"), 1, leute[wer])
        for wer in ("admin", "erstellerin")
    }


async def _ersteller(db, token_uuid: str) -> int:
    return (await db.execute(
        select(APIToken.created_by_user_id).where(APIToken.token_uuid == token_uuid))).scalar_one()


@pytest.mark.parametrize("wer, von", [("andere", "admin"), ("andere", "erstellerin"), ("erstellerin", "admin")])
async def test_fremder_schluessel_bleibt_unangetastet(db, leute, schluessel, wer, von) -> None:  # noqa: F811
    token = schluessel[von]
    for weg in (regenerate_api_token(_request(), db, 1, token.token_uuid, leute[wer]),
                update_api_token(_request(), db, 1, token.token_uuid, APITokenUpdate(name="Anders"), leute[wer])):
        with pytest.raises(HTTPException) as fehler:
            await weg
        assert fehler.value.status_code == 403
    gueltig = await validate_api_token_for_auth(token.token, db)
    assert gueltig is not None and gueltig.name == f"Von {von}"
    assert await _ersteller(db, token.token_uuid) == leute[von].id


@pytest.mark.parametrize("wer, von", [("erstellerin", "erstellerin"), ("admin", "erstellerin"), ("admin_zwei", "admin"),
                                      ("root", "admin")])
async def test_ersteller_admins_und_root(db, leute, schluessel, wer, von) -> None:  # noqa: F811
    """Whoever makes the new secret answers for the key from then on."""
    token = schluessel[von]
    neu = await update_api_token(_request(), db, 1, token.token_uuid, APITokenUpdate(name="Anders"), leute[wer])
    assert (neu.name, neu.created_by_user_id) == ("Anders", leute[von].id)

    neu = await regenerate_api_token(_request(), db, 1, token.token_uuid, leute[wer])
    assert neu.created_by_user_id == await _ersteller(db, token.token_uuid) == leute[wer].id
    assert await validate_api_token_for_auth(token.token, db) is None
    assert await validate_api_token_for_auth(neu.token, db) is not None
