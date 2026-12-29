"""Course packages are checked against the target provider; the playground reads only what its user may read."""

from __future__ import annotations

from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import UploadFile
from sqlalchemy import delete, select

from src.db.courses.activities import Activity
from src.db.playgrounds import Playground
from src.db.roles import Role
from src.db.user_organizations import UserOrganization
from src.db.users import APITokenUser, User
from src.routers.playgrounds import playgrounds_generator
from src.services.courses.transfer import import_service
from src.services.courses.transfer.models import ImportOptions
from src.services.learning.sichtbarkeit import SICHT_BESTIMMTE, sicht_setzen
from src.tests.learning.test_alle_nur_lesen import _status, bestand, kurs, leute  # noqa: F401  (fixtures)
from src.tests.learning.test_sichtbarkeit import KURS, _regel, _request
from src.tests.learning.test_sperre_aufgaben_chat import _sperren

SUCHE = "src.services.ai.rag.query_service.query_course_rag"


# Course packages ------------------------------------------------------------

ERLAUBT = (415, 400)  # past every permission: the file is no archive, the temp_id no uuid
VERBOTEN = (403, 403)


async def _einspielen(db, monkeypatch, tmp_path, org_id: int, user) -> tuple[int, int]:
    """Status of analyze and import."""
    monkeypatch.setattr(import_service, "TEMP_IMPORT_DIR", str(tmp_path))
    paket = UploadFile(filename="p.zip", file=BytesIO(b"kein zip"))
    return (
        await _status(import_service.analyze_import_package(_request(), paket, org_id, user, db)),
        await _status(import_service.import_courses(
            _request(), "keine-uuid", org_id, ImportOptions(course_uuids=[]), user, db)),
    )


@pytest.fixture
async def admin_b(db, org, other_org, bestand):  # noqa: F811
    """teilnehmend_b manages provider B, with the built-in role that belongs to no provider."""
    (await db.get(Role, 1)).org_id = None
    zeile = (await db.execute(select(UserOrganization).where(
        UserOrganization.user_id == bestand["teilnehmend_b"].id, UserOrganization.org_id == other_org.id
    ))).scalars().one()
    zeile.role_id = 1
    await db.commit()
    return bestand["teilnehmend_b"]


@pytest.mark.parametrize("mitglied_in_a", [False, True])
async def test_admin_eines_anderen_anbieters(
    db, org, other_org, admin_b, monkeypatch, tmp_path, mitglied_in_a
) -> None:
    if mitglied_in_a:
        db.add(UserOrganization(user_id=admin_b.id, org_id=org.id, role_id=4, creation_date="", update_date=""))
        await db.commit()
    assert await _einspielen(db, monkeypatch, tmp_path, org.id, admin_b) == VERBOTEN
    assert await _einspielen(db, monkeypatch, tmp_path, other_org.id, admin_b) == ERLAUBT


@pytest.mark.parametrize("wer, antwort", [
    ("admin_a", ERLAUBT), ("lehrkraft_fremd", ERLAUBT), ("teilnehmend_a", VERBOTEN), ("anonym", VERBOTEN),
])
async def test_eigener_anbieter_wie_bisher(db, org, bestand, monkeypatch, tmp_path, wer, antwort) -> None:  # noqa: F811
    assert await _einspielen(db, monkeypatch, tmp_path, org.id, bestand[wer]) == antwort


async def test_plattformverwaltung_spielt_ueberall_ein(db, org, bestand, monkeypatch, tmp_path) -> None:  # noqa: F811
    (await db.get(User, 13)).is_superadmin = True
    await db.commit()
    user = bestand["ohne_mitgliedschaft"].model_copy(update={"is_superadmin": True})
    assert await _einspielen(db, monkeypatch, tmp_path, org.id, user) == ERLAUBT


@pytest.mark.parametrize("ersteller", [22, 24])
async def test_schluessel_nur_beim_eigenen_anbieter(
    db, org, other_org, bestand, monkeypatch, tmp_path, ersteller  # noqa: F811
) -> None:
    schluessel = APITokenUser(org_id=org.id, token_name="t", created_by_user_id=ersteller,
                              rights={"courses": {"action_create": True}})
    assert await _einspielen(db, monkeypatch, tmp_path, org.id, schluessel) == ERLAUBT
    assert await _einspielen(db, monkeypatch, tmp_path, other_org.id, schluessel) == VERBOTEN
    ohne_recht = schluessel.model_copy(update={"rights": {"courses": {"action_read": True}}})
    assert await _einspielen(db, monkeypatch, tmp_path, org.id, ohne_recht) == VERBOTEN


@pytest.mark.parametrize("grund", ["entfernt", "zwei_faktor"])
async def test_schluessel_reicht_nicht_weiter_als_seine_person(
    db, org, bestand, monkeypatch, tmp_path, grund  # noqa: F811
) -> None:
    """Refused before the package is looked at, not only once its files are copied."""
    schluessel = APITokenUser(org_id=org.id, token_name="t", created_by_user_id=22,
                              rights={"courses": {"action_create": True}})
    if grund == "entfernt":
        await db.execute(delete(UserOrganization).where(UserOrganization.user_id == 22))
        await db.commit()
    else:
        await _regel(db, org.id)
    assert await _einspielen(db, monkeypatch, tmp_path, org.id, schluessel) == VERBOTEN


# Playgrounds ----------------------------------------------------------------


@pytest.fixture
async def spielfeld(db, org, bestand):  # noqa: F811
    """A playground of A, whose teachers may edit playgrounds; the course is kept to a group."""
    rolle = await db.get(Role, 3)
    rolle.rights = {**rolle.rights, "playgrounds": {"action_update": True}}
    db.add(Playground(id=1, org_id=org.id, name="P", description="", thumbnail_image="",
                      access_type="authenticated", published=False, course_uuid=None, html_content="",
                      playground_uuid="playground_a", course_id=None, created_by=22,
                      creation_date="", update_date=""))
    await sicht_setzen(db, 101, SICHT_BESTIMMTE, None)
    await db.commit()
    return bestand


async def _erzeugen(db, user, kurs_uuid: str = KURS) -> list[tuple[int, dict | None]]:
    """Start and iterate: status and the scope of the search. Model, search and credit are replaced."""
    sitzung = SimpleNamespace(session_uuid="s", iteration_count=0, max_iterations=3, current_html="",
                              playground_uuid="playground_a", context=SimpleNamespace(course_uuid=kurs_uuid))
    ergebnis = []
    for aufruf, eingabe in (
        (playgrounds_generator.start_playground_session, playgrounds_generator.StartPlaygroundSession(
            playground_uuid="playground_a", prompt="?",
            context={"playground_name": "P", "playground_description": "", "course_uuid": kurs_uuid})),
        (playgrounds_generator.iterate_playground_session, playgrounds_generator.SendPlaygroundMessage(
            session_uuid="s", playground_uuid="playground_a", message="?")),
    ):
        with patch.object(playgrounds_generator, "reserve_ai_credit", new_callable=AsyncMock) as guthaben, \
             patch("src.services.security.rate_limiting.enforce_ai_rate_limit"), \
             patch.object(playgrounds_generator, "get_playground_session", return_value=sitzung), \
             patch.object(playgrounds_generator, "create_playground_session", return_value=sitzung), \
             patch.object(playgrounds_generator, "generate_playground_stream"), \
             patch(SUCHE, new=AsyncMock(return_value={"context": "k"})) as suche:
            status = await _status(aufruf(_request(), eingabe, user, db))
        assert guthaben.called is (status == 200)
        ergebnis.append((status, dict(suche.call_args.kwargs) if suche.called else None))
    return ergebnis


async def test_playground_verlangt_zugang_zum_kurs(db, spielfeld) -> None:
    assert await _erzeugen(db, spielfeld["lehrkraft_fremd"]) == [(403, None)] * 2
    for status, suche in await _erzeugen(db, spielfeld["lehrkraft_gruppe"]):
        assert (status, suche["course_id"], suche["activity_ids"]) == (200, 101, {1})


async def test_playground_sucht_nur_in_lesbaren_lektionen(db, org, kurs, spielfeld) -> None:  # noqa: F811
    db.add(Activity(id=2, name="Offen", activity_type="TYPE_DYNAMIC", activity_sub_type="SUBTYPE_DYNAMIC_PAGE",
                    content={}, published=True, org_id=org.id, course_id=kurs.id, activity_uuid="activity_offen",
                    creation_date="", update_date=""))
    await _sperren(db, org.id, await db.get(Activity, 1))
    for wer, lesbar, vorenthalten in (("lehrkraft_fremd", {2}, {1}), ("admin_a", {1, 2}, set())):
        for status, suche in await _erzeugen(db, spielfeld[wer]):
            assert (status, suche["activity_ids"], suche["withheld_activity_ids"]) == (200, lesbar, vorenthalten), wer


async def test_playground_anmelderegel_des_anbieters(db, org, spielfeld) -> None:
    await _regel(db, org.id)
    assert await _erzeugen(db, spielfeld["lehrkraft_gruppe"]) == [(403, None)] * 2


@pytest.mark.parametrize("kurs_uuid", ["", "course_gibt_es_nicht", "fremd"])
async def test_playground_ohne_passenden_kurs_wie_bisher(db, other_org, kurs, spielfeld, kurs_uuid) -> None:  # noqa: F811
    if kurs_uuid == "fremd":
        kurs.org_id, kurs_uuid = other_org.id, KURS
        await db.commit()
    assert await _erzeugen(db, spielfeld["admin_a"], kurs_uuid) == [(200, None)] * 2


async def test_entfernte_person_sucht_nicht_mehr(db, spielfeld) -> None:
    await db.execute(delete(UserOrganization).where(UserOrganization.user_id == 23))
    await db.commit()
    assert await _erzeugen(db, spielfeld["lehrkraft_gruppe"]) == [(403, None)] * 2
