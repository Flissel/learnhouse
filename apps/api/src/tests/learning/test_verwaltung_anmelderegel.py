"""Teil B administration under a provider's own two-factor and sign-in rules.

The rules are the real ones, stored in the provider's configuration, and the calls go through the
routes. A rule's answer is kept per database session (one request in production, one test here), so the
data is prepared by the Admin and only the Kursleiter under test acts once the rule stands.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select

from src.db.courses.courses import Course
from src.db.learning.teil_b import LearningEntfernung, LearningGruppe, LearningLink
from src.db.organization_config import OrganizationConfig
from src.db.user_mfa import UserMFA
from src.db.user_organizations import UserOrganization
from src.db.usergroup_user import UserGroupUser
from src.db.usergroups import UserGroup
from src.security.session_context import SessionProvenance, set_session_provenance
from src.services.learning.verwaltung import NICHT_ERLAUBT, gruppe_anlegen, link_erzeugen
from src.tests.learning.test_verwaltung import (  # noqa: F401  (fixtures)
    kurs_a,
    kurs_b,
    leute,
    org2,
    rollen,
)
from src.tests.learning.test_verwaltung_routen import _client, _Wer, lernmodus  # noqa: F401  (fixture)

pytestmark = pytest.mark.asyncio

BASIS = "/api/v1/learning/verwaltung"
ZWEI_FAKTOR = {"require_2fa": True, "require_2fa_grace_days": 0, "require_2fa_enabled_at": "2026-01-01T00:00:00"}
NUR_SSO = {"allowed_auth_methods": ["sso"]}
NUR_EIGENE_SITZUNG = {"allow_central_session_sharing": False}


@pytest.fixture(autouse=True)
def _ohne_sitzungsherkunft():
    set_session_provenance(None)
    yield
    set_session_provenance(None)


async def _regel(db, org_id: int, security: dict) -> None:
    now = str(datetime.now())
    db.add(OrganizationConfig(
        org_id=org_id, config={"config_version": "2.0", "admin_toggles": {"security": security}},
        creation_date=now, update_date=now,
    ))
    await db.commit()


async def _zweiter_faktor(db, user_id: int) -> None:
    now = str(datetime.now())
    db.add(UserMFA(user_id=user_id, secret_encrypted="ciphertext", confirmed_at=now,
                   creation_date=now, update_date=now))
    await db.commit()


@dataclass(frozen=True)
class _Bestand:
    org_id: int
    kurs_uuid: str
    gruppe_id: int
    link_id: int
    person_id: int


@pytest.fixture
async def bestand(db, org, leute, kurs_a: Course) -> _Bestand:
    gruppe, _ = await gruppe_anlegen(db, leute["admin_a"], org.id, kurs_a.course_uuid, "Montag")
    link, _ = await link_erzeugen(db, leute["admin_a"], "kursleiter", org.id)
    return _Bestand(org_id=org.id, kurs_uuid=kurs_a.course_uuid, gruppe_id=int(gruppe.id),
                    link_id=int(link.id), person_id=leute["person_a"].id)


async def _link_erzeugen(c: AsyncClient, b: _Bestand) -> Response:
    return await c.post(f"{BASIS}/links", json={"art": "kursleiter", "org_id": b.org_id})


async def _links_ansehen(c: AsyncClient, b: _Bestand) -> Response:
    return await c.get(f"{BASIS}/links", params={"org_id": b.org_id})


async def _link_zurueckziehen(c: AsyncClient, b: _Bestand) -> Response:
    return await c.delete(f"{BASIS}/links/{b.link_id}")


async def _gruppe_anlegen(c: AsyncClient, b: _Bestand) -> Response:
    return await c.post(f"{BASIS}/gruppen",
                        json={"org_id": b.org_id, "course_uuid": b.kurs_uuid, "name": "Dienstag"})


async def _gruppe_schliessen(c: AsyncClient, b: _Bestand) -> Response:
    return await c.post(f"{BASIS}/gruppen/{b.gruppe_id}/schliessen")


async def _personen_ansehen(c: AsyncClient, b: _Bestand) -> Response:
    return await c.get(f"{BASIS}/personen", params={"org_id": b.org_id})


async def _person_entfernen(c: AsyncClient, b: _Bestand) -> Response:
    return await c.delete(f"{BASIS}/personen/{b.person_id}", params={"org_id": b.org_id})


AKTIONEN = [
    _link_erzeugen, _links_ansehen, _link_zurueckziehen, _gruppe_anlegen, _gruppe_schliessen,
    _personen_ansehen, _person_entfernen,
]
jede_aktion = pytest.mark.parametrize("aktion", AKTIONEN, ids=lambda a: a.__name__.strip("_"))


async def _stand(db) -> dict[str, list[tuple]]:
    """Everything the administration writes, as stored now."""
    spalten = {
        "links": (LearningLink.id, LearningLink.zurueckgezogen_am),
        "gruppen": (LearningGruppe.id, LearningGruppe.offen),
        "usergroups": (UserGroup.id, UserGroup.name),
        "in_gruppen": (UserGroupUser.usergroup_id, UserGroupUser.user_id),
        "mitglieder": (UserOrganization.user_id, UserOrganization.org_id, UserOrganization.role_id),
        "entfernungen": (LearningEntfernung.user_id, LearningEntfernung.org_id),
    }
    return {name: sorted(tuple(z) for z in (await db.execute(select(*s))).all()) for name, s in spalten.items()}


@jede_aktion
@pytest.mark.parametrize("security, code", [
    pytest.param(ZWEI_FAKTOR, "MFA_REQUIRED_BY_ORG", id="zwei_faktor"),
    pytest.param(NUR_SSO, "AUTH_METHOD_NOT_ALLOWED", id="anmeldeweg"),
    pytest.param(NUR_EIGENE_SITZUNG, "SESSION_NOT_BOUND_TO_ORG", id="fremde_sitzung"),
])
async def test_regel_des_anbieters_sperrt_die_verwaltung(
    db, leute, org2, bestand, lernmodus, aktion, security, code
) -> None:
    await _regel(db, bestand.org_id, security)
    vorher = await _stand(db)
    set_session_provenance(SessionProvenance(amr="password", org_id=org2.id))
    wer = _Wer()
    wer.user = leute["leiter_a"]
    async with _client(db, wer) as client:
        antwort = await aktion(client, bestand)

    assert antwort.status_code == 403, antwort.text
    assert antwort.json()["detail"]["code"] == code
    assert await _stand(db) == vorher


@jede_aktion
@pytest.mark.parametrize("lage", ["ohne_regel", "zweiter_faktor", "frist_laeuft", "erlaubter_weg", "eigene_sitzung"])
async def test_verwaltung_bleibt_offen_wenn_keine_regel_greift(
    db, leute, bestand, lernmodus, aktion, lage
) -> None:
    leiter = leute["leiter_a"]
    if lage == "zweiter_faktor":
        await _regel(db, bestand.org_id, ZWEI_FAKTOR)
        await _zweiter_faktor(db, leiter.id)
    elif lage == "frist_laeuft":
        await _regel(db, bestand.org_id, {**ZWEI_FAKTOR, "require_2fa_grace_days": 7})
    elif lage == "erlaubter_weg":
        await _regel(db, bestand.org_id, {"allowed_auth_methods": ["password"]})
    elif lage == "eigene_sitzung":
        await _regel(db, bestand.org_id, NUR_EIGENE_SITZUNG)
    set_session_provenance(SessionProvenance(amr="password", org_id=bestand.org_id))
    wer = _Wer()
    wer.user = leiter
    async with _client(db, wer) as client:
        antwort = await aktion(client, bestand)

    assert antwort.status_code in (200, 204), antwort.text


@pytest.mark.parametrize("security", [ZWEI_FAKTOR, NUR_SSO], ids=["zwei_faktor", "anmeldeweg"])
async def test_kursuebersicht_nennt_nur_kurse_anderer_anbieter(
    db, org, org2, leute, kurs_a, kurs_b, lernmodus, security
) -> None:
    """One provider's rule takes only that provider's course titles; the overview itself stays."""
    leiter = leute["leiter_a"]
    now = str(datetime.now())
    db.add(UserOrganization(user_id=leiter.id, org_id=org2.id, role_id=3, creation_date=now, update_date=now))
    await db.commit()
    await _regel(db, org.id, security)
    set_session_provenance(SessionProvenance(amr="password", org_id=org.id))
    wer = _Wer()
    wer.user = leiter
    async with _client(db, wer) as client:
        uebersicht = await client.get(f"{BASIS}/kursuebersicht")

    assert uebersicht.status_code == 200, uebersicht.text
    assert uebersicht.json()["verwaltbare_kurse"] == [
        {"course_uuid": kurs_b.course_uuid, "titel": "Kurs B", "org_id": org2.id}]
    assert [k["titel"] for k in uebersicht.json()["kurse"]] == ["Kurs B"]
    # Her own memberships stay visible, so the page can say where the rule applies.
    assert {(r["org_id"], r["rolle"]) for r in uebersicht.json()["rollen"]} == {
        (org.id, "kursleiter"), (org2.id, "kursleiter")}


async def test_root_verwaltet_trotz_regel(db, leute, bestand, lernmodus) -> None:
    """Root is not bound by a provider's rule, as on the course page."""
    await _regel(db, bestand.org_id, {**ZWEI_FAKTOR, **NUR_SSO})
    set_session_provenance(SessionProvenance(amr="password"))
    wer = _Wer()
    wer.user = leute["root"]
    async with _client(db, wer) as client:
        antworten = [await aktion(client, bestand) for aktion in AKTIONEN]

    assert [a.status_code for a in antworten] == [200, 200, 204, 200, 204, 200, 204]


@jede_aktion
async def test_ohne_recht_bleibt_die_antwort_dieselbe(db, leute, bestand, lernmodus, aktion) -> None:
    """The role is checked first: whoever may not manage learns nothing about the provider's rules."""
    await _regel(db, bestand.org_id, ZWEI_FAKTOR)
    wer = _Wer()
    async with _client(db, wer) as client:
        for name in ("person_a", "leiter_b"):
            wer.user = leute[name]
            antwort = await aktion(client, bestand)
            assert (antwort.status_code, antwort.json()) == (403, {"detail": NICHT_ERLAUBT}), name
