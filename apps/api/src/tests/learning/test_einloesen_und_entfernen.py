"""Redeeming a link while the person is removed, demoted or raised by somebody else at that very moment."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlmodel.ext.asyncio.session import AsyncSession

from src.db.courses.courses import Course
from src.db.learning.teil_b import LearningEntfernung, LearningGruppe
from src.db.organizations import Organization
from src.db.user_organizations import UserOrganization
from src.db.usergroup_user import UserGroupUser
from src.services.learning import verwaltung
from src.services.learning.austritt import anbieter_sperren, mitgliedschaft_beenden
from src.services.learning.verwaltung import (
    LinkUngueltig,
    link_einloesen,
    link_erzeugen,
    link_zurueckziehen,
    person_entfernen,
)
from src.services.orgs import users as anbieter_personen
from src.services.orgs.users import leave_org, update_user_role
from src.services.setup.setup import install_default_elements
from src.tests.learning.test_adminrolle import USER, _ohne_post  # noqa: F401  (fixture)
from src.tests.learning.test_austritt import KURS, _gruppe
from src.tests.learning.test_kursleitung import _konto, _ohne_nebenwirkungen, leute  # noqa: F401  (fixtures)
from src.tests.learning.test_sichtbarkeit import _ohne_sitzungsherkunft, _request, kurs  # noqa: F401  (fixtures)


def _sitzungen(engine):
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def _stand(engine, user_id: int) -> tuple[list[int], int]:
    """Her roles in A and the number of her places in groups, read afresh."""
    async with _sitzungen(engine)() as db:
        rollen = (await db.execute(select(UserOrganization.role_id).where(
            UserOrganization.user_id == user_id, UserOrganization.org_id == 1))).scalars().all()
        plaetze = (await db.execute(select(UserGroupUser.id).where(UserGroupUser.user_id == user_id))).all()
    return list(rollen), len(plaetze)


async def _entfernen(db, leute, wer, _link_id) -> None:  # noqa: F811
    await person_entfernen(db, leute["admin"], 1, wer.id)


async def _herabstufen(db, leute, wer, _link_id) -> None:  # noqa: F811
    await update_user_role(_request(), 1, wer.id, USER, db, leute["admin"])


async def _zurueckziehen(db, leute, _wer, link_id) -> None:  # noqa: F811
    await link_zurueckziehen(db, leute["admin"], link_id)


async def _schliessen(db, _leute, _wer, _link_id) -> None:
    await db.execute(update(LearningGruppe).values(offen=False))
    await db.commit()


@pytest.mark.parametrize("ereignis, grund, danach", [
    (_entfernen, "zurueckgezogen", []),
    (_herabstufen, "zurueckgezogen", [4]),
    (_zurueckziehen, "zurueckgezogen", [3]),
    (_schliessen, "gruppe_geschlossen", [3]),
])
async def test_was_waehrend_der_platzpruefung_geschieht_zaehlt(
    db, engine, leute, ereignis, grund, danach  # noqa: F811
) -> None:
    wer = leute["kursleiter"]
    _, token = await _gruppe(db, leute["admin"], 1, KURS)
    link, _ = await verwaltung.gueltiger_link(db, token)
    link_id = link.id

    async def kapazitaet(_course_id: str) -> int:
        async with _sitzungen(engine)() as andere:
            await ereignis(andere, leute, wer, link_id)
        return 10

    with pytest.raises(LinkUngueltig) as fehler:
        await link_einloesen(db, token, wer, kapazitaet=kapazitaet)
    assert fehler.value.grund == grund
    await db.rollback()
    assert await _stand(engine, wer.id) == (danach, 0)


def _waehrend_der_platzpruefung(monkeypatch, engine, ereignis) -> None:
    async def platz_pruefen(*_args) -> None:
        async with _sitzungen(engine)() as andere:
            await ereignis(andere)

    monkeypatch.setattr(verwaltung, "platz_pruefen", platz_pruefen)


async def test_alter_leiterlink_nach_entfernen_waehrend_der_pruefung(
    db, engine, leute, monkeypatch  # noqa: F811
) -> None:
    wer = leute["mitglied"]
    _, token = await link_erzeugen(db, leute["admin"], "kursleiter", 1)
    _waehrend_der_platzpruefung(monkeypatch, engine, lambda andere: _entfernen(andere, leute, wer, None))
    with pytest.raises(LinkUngueltig):
        await link_einloesen(db, token, wer)
    await db.rollback()
    assert await _stand(engine, wer.id) == ([], 0)


async def test_link_nimmt_keine_eben_vergebene_rolle(db, engine, leute, monkeypatch) -> None:  # noqa: F811
    wer = leute["mitglied"]
    _, token = await link_erzeugen(db, leute["admin"], "kursleiter", 1)

    async def ereignis(andere) -> None:
        await update_user_role(_request(), 1, wer.id, "role_global_admin", andere, leute["admin"])

    _waehrend_der_platzpruefung(monkeypatch, engine, ereignis)
    await link_einloesen(db, token, wer)
    assert await _stand(engine, wer.id) == ([1], 0)


async def test_rolle_steigt_nur_nach_geprueften_anmelderegeln(db, engine, leute, monkeypatch) -> None:  # noqa: F811
    """She is Kursleiter already, so nothing is checked; then she leaves, and the link would raise her."""
    wer = leute["kursleiter"]
    _, token = await link_erzeugen(db, leute["admin"], "kursleiter", 1)
    _waehrend_der_platzpruefung(monkeypatch, engine, lambda andere: leave_org(_request(), 1, andere, wer))
    with pytest.raises(HTTPException) as fehler:
        await link_einloesen(db, token, wer)
    assert fehler.value.status_code == 409
    await db.rollback()
    assert await _stand(engine, wer.id) == ([], 0)

    monkeypatch.undo()
    await link_einloesen(db, token, wer)
    assert await _stand(engine, wer.id) == ([3], 0)


async def test_regeln_und_platz_kommen_vor_der_sperre(db, leute, monkeypatch) -> None:  # noqa: F811
    from src.services.learning import austritt

    _, token = await link_erzeugen(db, leute["admin"], "kursleiter", 1)
    reihenfolge = []

    def merken(name: str):
        async def aufruf(*_args, **_mehr) -> None:
            reihenfolge.append(name)
        return aufruf

    monkeypatch.setattr(verwaltung, "platz_pruefen", merken("platz"))
    monkeypatch.setattr(verwaltung, "enforce_org_mfa", merken("anmelderegel"))
    monkeypatch.setattr(austritt, "anbieter_sperren", merken("sperre"))
    await link_einloesen(db, token, leute["mitglied"])
    assert sorted(reihenfolge[:-1]) == ["anmelderegel", "platz"] and reihenfolge[-1] == "sperre"


async def test_herabstufung_sieht_die_eben_gehobene_rolle(db, engine, leute, monkeypatch) -> None:  # noqa: F811
    """While the change of role waits for the lock, a link has made her Kursleiter."""
    wer = leute["mitglied"]
    _, token = await link_erzeugen(db, leute["admin"], "kursleiter", 1)

    async def sperren(warten, org_id: int) -> None:
        async with _sitzungen(engine)() as andere:
            await andere.execute(update(UserOrganization).where(
                UserOrganization.user_id == wer.id, UserOrganization.org_id == org_id).values(role_id=3))
            await andere.commit()
        await anbieter_sperren(warten, org_id)

    monkeypatch.setattr(anbieter_personen, "anbieter_sperren", sperren)
    await update_user_role(_request(), 1, wer.id, USER, db, leute["admin"])
    monkeypatch.undo()

    assert await _stand(engine, wer.id) == ([4], 0)
    with pytest.raises(LinkUngueltig):
        await link_einloesen(db, token, wer)


async def test_einloesen_und_entfernen_warten_postgres(pg) -> None:
    """On PostgreSQL whichever comes second waits, and then goes by what the first one left."""
    sitzung = _sitzungen(pg)

    async def entfernen(db) -> None:
        await anbieter_sperren(db, 1)
        await mitgliedschaft_beenden(db, 1, 1, akteur_id=None, entfernt=True)

    async def wartet(aufgabe) -> None:
        await asyncio.sleep(0.5)
        assert not aufgabe.done()

    async with sitzung() as db:
        db.add(Organization(id=1, name="A", slug="a", email="a@example.com", org_uuid="org_a"))
        await db.flush()
        await install_default_elements(db)
        db.add(Course(id=1, name="Kurs", public=False, open_to_contributors=False, org_id=1, course_uuid=KURS))
        wer = await _konto(db, 1, "mitglied-a", (1, 4))
        admin = await _konto(db, 2, "admin-a", (1, 1))
        _, token = await _gruppe(db, admin, 1, KURS, datetime.now(timezone.utc) - timedelta(minutes=1))

    # The removal is first: the link, redeemed before its commit, is refused after it.
    async with sitzung() as gehen, sitzung() as kommen:
        await entfernen(gehen)
        aufgabe = asyncio.create_task(link_einloesen(kommen, token, wer))
        await wartet(aufgabe)
        await gehen.commit()
        with pytest.raises(LinkUngueltig):
            await aufgabe
    assert await _stand(pg, 1) == ([], 0)

    # The link is first: the removal ends what it wrote.
    async with sitzung() as kommen, sitzung() as gehen:
        await anbieter_sperren(kommen, 1)
        aufgabe = asyncio.create_task(entfernen(gehen))
        await wartet(aufgabe)
        kommen.add(UserOrganization(user_id=1, org_id=1, role_id=4, creation_date="", update_date=""))
        await kommen.commit()
        await aufgabe
        await gehen.commit()
    assert await _stand(pg, 1) == ([], 0)
    async with sitzung() as db:
        assert len((await db.execute(select(LearningEntfernung.user_id))).all()) == 1
