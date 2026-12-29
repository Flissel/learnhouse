"""A lesson withheld from a person cannot be reported as done; it would count towards the certificate."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import func, select

from src.db.courses.activities import Activity
from src.db.courses.chapters import Chapter
from src.db.trail_runs import TrailRun
from src.db.trail_steps import TrailStep
from src.db.trails import Trail
from src.db.users import AnonymousUser
from src.services.courses.activities import activities
from src.services.courses.courses import get_course_meta
from src.services.learning.sichtbarkeit import sicht_setzen
from src.services.trail import trail
from src.tests.learning.test_alle_nur_lesen import (  # noqa: F401  (fixtures)
    DARF_AENDERN,
    LEKTION,
    _status,
    bestand,
    kurs,
    leute,
)
from src.tests.learning.test_sichtbarkeit import KURS, _request
from src.tests.learning.test_sperre_aufgaben_chat import _sperren


@pytest.fixture(autouse=True)
def _ohne_nebenwege():
    """No analytics, webhooks or audit rows (they open a session of their own)."""
    with patch.object(trail, "track", new_callable=AsyncMock), \
         patch.object(trail, "dispatch_webhooks", new_callable=AsyncMock), \
         patch.object(trail, "record_audit_event", new_callable=AsyncMock):
        yield


async def _melden(db, user) -> int:
    return await _status(trail.add_activity_to_trail(_request(), user, LEKTION, db))


async def _zeilen(db, user_id: int) -> tuple[int, ...]:
    return tuple([
        (await db.execute(select(func.count()).select_from(modell).where(modell.user_id == user_id))).scalar_one()
        for modell in (Trail, TrailRun, TrailStep)
    ])


async def _entwurf(db) -> None:
    (await db.get(Activity, 1)).published = False
    await db.commit()


@pytest.mark.parametrize("gesperrt", [Chapter, Activity])
async def test_gesperrte_lektion_nicht_als_erledigt_meldbar(db, org, bestand, gesperrt) -> None:  # noqa: F811
    await _sperren(db, org.id, await db.get(gesperrt, 1))
    for wer in ("teilnehmend_a", "teilnehmend_b", "lehrkraft_fremd"):
        assert await _melden(db, bestand[wer]) == 403, wer
        assert await _zeilen(db, bestand[wer].id) == (0, 0, 0), wer
    for wer in ("lehrkraft_gruppe", *DARF_AENDERN):  # lehrkraft_gruppe is in the group of the lock
        assert await _melden(db, bestand[wer]) == 200, wer
        assert await _zeilen(db, bestand[wer].id) == (1, 1, 1), wer


async def test_entwurf_nicht_als_erledigt_meldbar(db, bestand) -> None:  # noqa: F811
    await _entwurf(db)
    for wer in ("teilnehmend_a", "teilnehmend_b", "lehrkraft_gruppe"):
        assert await _melden(db, bestand[wer]) == 403, wer
        assert await _zeilen(db, bestand[wer].id) == (0, 0, 0), wer
    for wer in DARF_AENDERN:
        assert await _melden(db, bestand[wer]) == 200, wer


async def test_unbezahlte_lektion_nicht_als_erledigt_meldbar(db, bestand) -> None:  # noqa: F811
    with patch.object(activities, "has_ee_activity_paid_access", return_value=True), \
         patch.object(activities, "check_ee_activity_paid_access", new=AsyncMock(return_value=False)):
        assert await _melden(db, bestand["teilnehmend_a"]) == 403
        assert await _melden(db, bestand["autorin"]) == 200
    assert await _zeilen(db, bestand["teilnehmend_a"].id) == (0, 0, 0)


async def test_schon_gemeldeter_schritt_bleibt_stehen(db, org, bestand) -> None:  # noqa: F811
    person = bestand["teilnehmend_a"]
    assert await _melden(db, person) == 200
    await _sperren(db, org.id, await db.get(Activity, 1))
    assert await _melden(db, person) == 403
    assert await _zeilen(db, person.id) == (1, 1, 1)
    assert (await db.execute(select(TrailStep.complete))).scalars().all() == [True]


async def test_alle_leser_ohne_mitgliedschaft_beginnt_erledigt_und_verlaesst(db, org, bestand) -> None:  # noqa: F811
    """Reading the course is enough: ``teilnehmend_b`` belongs to another provider only."""
    person = bestand["teilnehmend_b"]
    for aufruf, zeilen in (
        (trail.add_course_to_trail(_request(), person, KURS, db), (1, 1, 0)),
        (trail.add_activity_to_trail(_request(), person, LEKTION, db), (1, 1, 1)),
        (trail.remove_activity_from_trail(_request(), person, LEKTION, db), (1, 1, 0)),
        (trail.remove_course_from_trail(_request(), person, KURS, db), (1, 0, 0)),
    ):
        assert await _status(aufruf) == 200
        assert await _zeilen(db, person.id) == zeilen
    assert (await db.execute(select(Trail.org_id).where(Trail.user_id == person.id))).scalars().all() == [org.id]


async def test_kursantwort_nennt_angemeldeten_die_sichtbarkeit(db, bestand, kurs) -> None:  # noqa: F811
    async def antwort(person):
        return await get_course_meta(_request(), KURS, False, person, db, slim=True)

    assert (await antwort(bestand["teilnehmend_b"])).sichtbarkeit == "alle"
    await sicht_setzen(db, kurs.id, "bestimmte", None)
    kurs.public = True
    db.add(kurs)
    await db.commit()
    assert (await antwort(bestand["teilnehmend_a"])).sichtbarkeit == "bestimmte"
    # The answer without signing in is cached for everybody and says nothing about it.
    assert (await antwort(AnonymousUser())).sichtbarkeit is None
