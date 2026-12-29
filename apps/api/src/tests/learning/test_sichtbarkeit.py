"""Visibility per course in the shared access check, and the tables behind it."""

from __future__ import annotations

from datetime import datetime

import pytest
from fastapi import HTTPException, Request
from sqlalchemy import select, update

from src.db.courses.chapters import Chapter
from src.db.courses.courses import Course
from src.db.learning.kurse import LearningKursProtokoll, LearningKursSicht
from src.db.organization_config import OrganizationConfig
from src.db.organizations import Organization
from src.db.user_organizations import UserOrganization
from src.db.usergroup_resources import UserGroupResource
from src.db.usergroups import UserGroup
from src.db.users import AnonymousUser, PublicUser, User
from src.security.rbac.rbac import authorization_verify_based_on_roles_and_authorship
from src.security.rbac.resource_access import check_resource_access
from src.security.rbac.types import AccessAction, AccessContext, AccessDecision
from src.security.session_context import SessionProvenance, set_session_provenance
from src.services.learning.sichtbarkeit import (
    SICHT_ALLE,
    SICHT_BESTIMMTE,
    fuer_alle_lesbar,
    ist_irgendwo_mitglied,
    sicht_setzen,
    sicht_von,
    sichten_von,
)

KURS = "course_00000000-0000-4000-8000-000000000001"
ZWEI_FAKTOR = {"require_2fa": True, "require_2fa_grace_days": 0, "require_2fa_enabled_at": "2026-01-01T00:00:00"}
NUR_SSO = {"allowed_auth_methods": ["sso"]}


@pytest.fixture(autouse=True)
def _ohne_sitzungsherkunft():
    set_session_provenance(None)
    yield
    set_session_provenance(None)


def _request() -> Request:
    """A request of its own, so no answer of the access check carries over."""
    return Request({"type": "http", "method": "GET", "path": "/", "headers": [], "query_string": b""})


async def _konto(db, user_id: int, name: str, org_id: int | None) -> PublicUser:
    now = str(datetime.now())
    db.add(User(id=user_id, username=name, first_name=name, last_name="Test", email=f"{name}@example.com",
                password="hashed_password", user_uuid=f"user_{name}", creation_date=now, update_date=now))
    await db.commit()
    if org_id is not None:
        db.add(UserOrganization(user_id=user_id, org_id=org_id, role_id=4, creation_date=now, update_date=now))
        await db.commit()
    return PublicUser(id=user_id, username=name, first_name=name, last_name="Test",
                      email=f"{name}@example.com", user_uuid=f"user_{name}")


@pytest.fixture
async def leute(db, org, other_org, user_role) -> dict[str, PublicUser | AnonymousUser]:
    return {
        "teilnehmend_a": await _konto(db, 11, "teilnehmend-a", org.id),
        "teilnehmend_b": await _konto(db, 12, "teilnehmend-b", other_org.id),
        "ohne_mitgliedschaft": await _konto(db, 13, "ohne-mitgliedschaft", None),
        "anonym": AnonymousUser(),
    }


@pytest.fixture
async def kurs(db, org) -> Course:
    """A published, private course of provider A."""
    now = str(datetime.now())
    kurs = Course(id=101, name="Kurs A", public=False, published=True, open_to_contributors=False,
                  org_id=org.id, course_uuid=KURS, creation_date=now, update_date=now)
    db.add(kurs)
    await db.commit()
    return kurs


async def _fremde_gruppe(db, kurs: Course) -> None:
    """Link the course to a group none of the test persons belongs to."""
    now = str(datetime.now())
    gruppe = UserGroup(id=1, name="Fremde Gruppe", description="", org_id=kurs.org_id,
                       usergroup_uuid="usergroup_fremd", creation_date=now, update_date=now)
    db.add(gruppe)
    await db.commit()
    db.add(UserGroupResource(usergroup_id=1, resource_uuid=kurs.course_uuid, org_id=kurs.org_id,
                             creation_date=now, update_date=now))
    await db.commit()


async def _pruefen(db, user, uuid: str, action=AccessAction.READ,
                   context=AccessContext.PUBLIC_VIEW) -> AccessDecision:
    return await check_resource_access(_request(), db, user, uuid, action, context=context, raise_on_deny=False)


async def _regel(db, org_id: int, security: dict = ZWEI_FAKTOR) -> None:
    now = str(datetime.now())
    db.add(OrganizationConfig(
        org_id=org_id, config={"config_version": "2.0", "admin_toggles": {"security": security}},
        creation_date=now, update_date=now,
    ))
    await db.commit()


@pytest.mark.parametrize("wer, sicht, veroeffentlicht, fremde_gruppe, erlaubt", [
    ("teilnehmend_b", SICHT_ALLE, True, False, True),
    ("teilnehmend_b", SICHT_ALLE, False, False, False),
    ("teilnehmend_b", SICHT_BESTIMMTE, True, False, False),
    ("teilnehmend_b", None, True, False, False),
    ("ohne_mitgliedschaft", SICHT_ALLE, True, False, False),
    ("anonym", SICHT_ALLE, True, False, False),
    ("teilnehmend_a", SICHT_ALLE, True, True, True),
    ("teilnehmend_a", SICHT_BESTIMMTE, True, True, False),
    ("teilnehmend_a", None, True, True, False),
    ("teilnehmend_a", SICHT_BESTIMMTE, True, False, True),
    ("teilnehmend_a", None, True, False, True),
])
async def test_lesen_nach_person_und_sicht(
    db, leute, kurs, wer, sicht, veroeffentlicht, fremde_gruppe, erlaubt
) -> None:
    kurs.published = veroeffentlicht
    if sicht is not None:
        await sicht_setzen(db, kurs.id, sicht, None)
    await db.commit()
    if fremde_gruppe:
        await _fremde_gruppe(db, kurs)

    for context in (AccessContext.PUBLIC_VIEW, AccessContext.DASHBOARD):
        entscheidung = await _pruefen(db, leute[wer], KURS, context=context)
        assert entscheidung.allowed is erlaubt, (context, entscheidung.reason)
    assert await fuer_alle_lesbar(db, KURS, leute[wer].id) is (sicht == SICHT_ALLE and erlaubt)


async def test_alle_gibt_kein_schreibrecht(db, leute, kurs) -> None:
    await sicht_setzen(db, kurs.id, SICHT_ALLE, None)
    await db.commit()

    for action in (AccessAction.UPDATE, AccessAction.DELETE, AccessAction.CREATE):
        assert not (await _pruefen(db, leute["teilnehmend_b"], KURS, action)).allowed, action


async def test_kapitel_erbt_vom_kurs(db, org, leute, kurs) -> None:
    now = str(datetime.now())
    db.add(Chapter(id=1, name="Kapitel", description="", org_id=org.id, course_id=kurs.id,
                   chapter_uuid="chapter_a", creation_date=now, update_date=now))
    await db.commit()

    assert not (await _pruefen(db, leute["teilnehmend_b"], "chapter_a")).allowed
    await sicht_setzen(db, kurs.id, SICHT_ALLE, None)
    await db.commit()
    assert (await _pruefen(db, leute["teilnehmend_b"], "chapter_a")).allowed


async def test_zwei_faktor_regel_des_kursanbieters_gilt(db, org, leute, kurs) -> None:
    await sicht_setzen(db, kurs.id, SICHT_ALLE, None)
    await db.commit()
    await _regel(db, org.id)

    with pytest.raises(HTTPException) as fehler:
        await _pruefen(db, leute["teilnehmend_b"], KURS)
    assert fehler.value.status_code == 403
    assert fehler.value.detail["code"] == "MFA_REQUIRED_BY_ORG"


async def _alter_leseweg(db, user) -> bool:
    """The older check, still used to read a course's exercise database (``code_execution``)."""
    return await authorization_verify_based_on_roles_and_authorship(_request(), user.id, "read", KURS, db)


async def test_alter_leseweg_folgt_der_sicht(db, leute, kurs) -> None:
    await _fremde_gruppe(db, kurs)
    for sicht in (None, SICHT_BESTIMMTE):
        if sicht is not None:
            await sicht_setzen(db, kurs.id, sicht, None)
        with pytest.raises(HTTPException) as fehler:
            await _alter_leseweg(db, leute["teilnehmend_b"])
        assert fehler.value.status_code == 403, sicht

    await sicht_setzen(db, kurs.id, SICHT_ALLE, None)
    assert await _alter_leseweg(db, leute["teilnehmend_b"]) is True
    with pytest.raises(HTTPException):
        await _alter_leseweg(db, leute["ohne_mitgliedschaft"])

    kurs.published = False
    await db.commit()
    with pytest.raises(HTTPException) as fehler:
        await _alter_leseweg(db, leute["teilnehmend_b"])
    assert fehler.value.status_code == 403


async def test_alter_leseweg_oeffnet_nicht_an_der_zwei_faktor_regel_vorbei(db, org, leute, kurs) -> None:
    await _fremde_gruppe(db, kurs)
    await sicht_setzen(db, kurs.id, SICHT_ALLE, None)
    await db.commit()
    await _regel(db, org.id)

    with pytest.raises(HTTPException) as fehler:
        await _alter_leseweg(db, leute["teilnehmend_b"])
    assert fehler.value.detail["code"] == "MFA_REQUIRED_BY_ORG"


@pytest.mark.parametrize("anmeldung, erlaubt", [("password", False), ("sso", True)])
@pytest.mark.parametrize("aelterer_weg", [False, True])
async def test_erlaubte_anmeldearten_des_kursanbieters_gelten(
    db, org, leute, kurs, anmeldung, erlaubt, aelterer_weg
) -> None:
    await _fremde_gruppe(db, kurs)
    await sicht_setzen(db, kurs.id, SICHT_ALLE, None)
    await db.commit()
    await _regel(db, org.id, NUR_SSO)
    set_session_provenance(SessionProvenance(amr=anmeldung, org_id=org.id))

    async def lesen() -> bool:
        if aelterer_weg:
            return await _alter_leseweg(db, leute["teilnehmend_b"])
        return (await _pruefen(db, leute["teilnehmend_b"], KURS)).allowed

    if erlaubt:
        assert await lesen() is True
        return
    with pytest.raises(HTTPException) as fehler:
        await lesen()
    assert fehler.value.status_code == 403
    assert fehler.value.detail["code"] == "AUTH_METHOD_NOT_ALLOWED"


async def test_sicht_setzen_protokolliert_einmal(db, leute, kurs) -> None:
    akteur = leute["teilnehmend_a"].id
    await sicht_setzen(db, kurs.id, SICHT_ALLE, akteur)
    await sicht_setzen(db, kurs.id, SICHT_ALLE, akteur)
    await db.commit()

    async def protokoll() -> list[tuple]:
        zeilen = (await db.execute(select(LearningKursProtokoll).order_by(LearningKursProtokoll.id))).scalars().all()
        return [(z.course_id, z.art, z.person_id, z.alt, z.neu, z.akteur_id) for z in zeilen]

    erste = (kurs.id, "sicht", None, None, SICHT_ALLE, akteur)
    assert await protokoll() == [erste]

    await sicht_setzen(db, kurs.id, SICHT_BESTIMMTE, None)
    assert await protokoll() == [erste, (kurs.id, "sicht", None, SICHT_ALLE, SICHT_BESTIMMTE, None)]
    zeile = await db.get(LearningKursSicht, kurs.id)
    assert (zeile.sicht, zeile.geaendert_von) == (SICHT_BESTIMMTE, None)


async def test_sicht_setzen_schreibt_erst_mit_dem_commit_des_aufrufers(db, kurs) -> None:
    await sicht_setzen(db, kurs.id, SICHT_ALLE, None)
    await db.rollback()

    assert await sicht_von(db, 101) is None
    assert (await db.execute(select(LearningKursProtokoll))).scalars().all() == []


async def test_sicht_setzen_lehnt_unbekannte_werte_ab(db, kurs) -> None:
    with pytest.raises(ValueError):
        await sicht_setzen(db, kurs.id, "oeffentlich", None)
    assert await sicht_von(db, kurs.id) is None


async def test_sichten_lesen(db, leute, kurs) -> None:
    await sicht_setzen(db, kurs.id, SICHT_ALLE, None)

    assert await sicht_von(db, kurs.id) == SICHT_ALLE
    assert await sicht_von(db, 999) is None
    assert await sichten_von(db, {kurs.id, 999}) == {kurs.id: SICHT_ALLE}
    assert await sichten_von(db, []) == {}
    assert await ist_irgendwo_mitglied(db, leute["teilnehmend_b"].id) is True
    assert await ist_irgendwo_mitglied(db, leute["ohne_mitgliedschaft"].id) is False


# --- The shared demo --------------------------------------------------------------------------


async def _zur_demo(db, org_id: int) -> None:
    await db.execute(update(Organization).where(Organization.id == org_id).values(is_demo=True))
    await db.commit()


async def test_besuch_der_demo_ist_keine_mitgliedschaft(db, org, other_org, leute, kurs) -> None:
    """Anyone gets into the demo; „alle“ means the members of real providers."""
    await sicht_setzen(db, kurs.id, SICHT_ALLE, None)
    await db.commit()
    wer = leute["teilnehmend_b"]
    assert (await _pruefen(db, wer, KURS)).allowed

    await _zur_demo(db, other_org.id)
    assert await ist_irgendwo_mitglied(db, wer.id) is False
    assert not await fuer_alle_lesbar(db, KURS, wer.id)
    assert not (await _pruefen(db, wer, KURS)).allowed
    # A visit takes nothing from whoever is a member elsewhere too.
    db.add(UserOrganization(user_id=leute["teilnehmend_a"].id, org_id=other_org.id, role_id=1,
                            creation_date="", update_date=""))
    await db.commit()
    assert await fuer_alle_lesbar(db, KURS, leute["teilnehmend_a"].id)


async def test_kurse_der_demo_sind_nie_fuer_alle(db, org, leute, kurs) -> None:
    await sicht_setzen(db, kurs.id, SICHT_ALLE, None)  # from before the provider became the demo
    await db.commit()
    await _zur_demo(db, org.id)
    assert not await fuer_alle_lesbar(db, KURS, leute["teilnehmend_b"].id)
    assert not (await _pruefen(db, leute["teilnehmend_b"], KURS)).allowed

    await sicht_setzen(db, kurs.id, SICHT_BESTIMMTE, None)
    with pytest.raises(HTTPException) as fehler:
        await sicht_setzen(db, kurs.id, SICHT_ALLE, None)
    assert fehler.value.status_code == 403
    assert await sicht_von(db, kurs.id) == SICHT_BESTIMMTE


def test_schema_passt_zur_ergaenzung() -> None:
    """The migration builds exactly what the models describe, and takes it away again."""
    from alembic.config import Config
    from alembic.operations import Operations
    from alembic.runtime.migration import MigrationContext
    from alembic.script import ScriptDirectory
    from sqlalchemy import create_engine, exc, inspect, text

    from scripts import runtime_schema

    tabellen = {t.__tablename__: t.__table__ for t in (LearningKursSicht, LearningKursProtokoll)}
    config = Config(str(runtime_schema.APP_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(runtime_schema.APP_ROOT / "migrations"))
    revision = ScriptDirectory.from_config(config).get_revision("c4a81f0e6b27")
    assert revision.down_revision == "bbfd7dc8ca72"

    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        for name in ('"user"', "course"):
            conn.execute(text(f"CREATE TABLE {name} (id INTEGER PRIMARY KEY)"))
        context = MigrationContext.configure(conn)
        with Operations.context(context):
            revision.module.upgrade()
            revision.module.upgrade()  # idempotent like the other learning migrations
        inspector = inspect(conn)
        for name, tabelle in tabellen.items():
            spalten = {c["name"]: (str(c["type"]), c["nullable"], c["default"] is not None)
                       for c in inspector.get_columns(name)}
            assert spalten == {
                c.name: (c.type.compile(engine.dialect), c.nullable, c.server_default is not None)
                for c in tabelle.columns
            }, name
            assert inspector.get_pk_constraint(name)["constrained_columns"] == [c.name for c in tabelle.primary_key]
            assert {(f["constrained_columns"][0], f["referred_table"], f["options"].get("ondelete"))
                    for f in inspector.get_foreign_keys(name)} == {
                (f.parent.name, f.column.table.name, f.ondelete) for f in tabelle.foreign_keys
            }, name

        sicht = "INSERT INTO learning_kurs_sicht (course_id, sicht) VALUES (:kurs, :wert)"
        protokoll = "INSERT INTO learning_kurs_protokoll (course_id, art) VALUES (1, :art)"
        conn.execute(text(sicht), {"kurs": 1, "wert": "alle"})
        conn.execute(text(sicht), {"kurs": 2, "wert": "bestimmte"})
        for art in ("sicht", "leitung"):
            conn.execute(text(protokoll), {"art": art})
        for statement, werte in (
            (sicht, {"kurs": 3, "wert": "public"}),
            (sicht, {"kurs": 1, "wert": "bestimmte"}),  # one entry per course
            (protokoll, {"art": "titel"}),
        ):
            with pytest.raises(exc.IntegrityError):
                conn.execute(text(statement), werte)
        with Operations.context(context):
            revision.module.downgrade()
        assert not set(tabellen) & set(inspect(conn).get_table_names())
