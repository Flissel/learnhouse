"""Routes of the course page: the course in the Werkstatt, its tasks, its fach, taking it over.

Rights are in ``services/learning/kursseite.py``, the requests to Learning in ``werkstatt_client.py``. Mounted
next to ``verwaltung`` and with its rules: local learning mode only, a signed-in person, no API token. No
access is 404 before anything else is looked at; who only looks on gets 403 where something would change.

Learning's known refusals come as 404, 409 or 502 with ``{detail: {code, neueste?}}``, everything else as 503
with the code ``werkstatt_nicht_erreichbar``. No answer carries the service key or a learner id."""

from __future__ import annotations

from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import Field
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.events.database import get_db_session
from src.db.users import PublicUser
from src.routers.learning.verwaltung import _nur_im_lernmodus, _person, _Strict
from src.services.learning.kursseite import KursFehlt, Kurszugang, kurszugang, person_fuer_learning
from src.services.learning.personen import KennungVergeben
from src.services.learning.verwaltung import NICHT_ERLAUBT
from src.services.learning.werkstatt_client import KURS_UNBEKANNT, WerkstattFehler, werkstatt

router = APIRouter(
    prefix="/verwaltung/kurse/{course_uuid}/werkstatt", dependencies=[Depends(_nur_im_lernmodus)]
)

Nummer = Annotated[int, Field(strict=True, ge=1)]


class ZurueckholenWrite(_Strict):
    number: Nummer | None  # null: a mere idea, which has no version
    based_on: Nummer | None
    geloescht: Annotated[bool, Field(strict=True)] | None = None  # whether she saw the task as deleted


class FachWrite(_Strict):
    fach: Literal["terminal", "mathe", "consulting"]


class _Werkstatt:
    """This course in Learning, asked for the signed-in person."""

    def __init__(self, zugang: Kurszugang, actor: str) -> None:
        self.zugang = zugang
        self._actor = actor

    async def fragen(self, method: str, pfad: str = "", **angaben: Any) -> Any:
        return await werkstatt(method, f"/{self.zugang.course_id}{pfad}", actor=self._actor, **angaben)

    async def weiterleiten(self, method: str, pfad: str = "", **angaben: Any) -> Any:
        try:
            return await self.fragen(method, pfad, **angaben)
        except WerkstattFehler as fehler:
            raise _fehler(fehler) from None


def _fehler(fehler: WerkstattFehler) -> HTTPException:
    return HTTPException(status_code=fehler.status, detail={"code": fehler.code, **fehler.daten})


# Dependencies, so that they come before the check of ids and body.


async def _zugang(
    course_uuid: str,
    user: PublicUser = Depends(_person),
    db_session: AsyncSession = Depends(get_db_session),
) -> Kurszugang:
    try:
        return await kurszugang(db_session, user, course_uuid)
    except KursFehlt:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from None


async def _ansehen(
    zugang: Kurszugang = Depends(_zugang),
    user: PublicUser = Depends(_person),
    db_session: AsyncSession = Depends(get_db_session),
) -> _Werkstatt:
    """The last to need the database: its connection goes back before Learning, which may take long, is asked."""
    try:
        actor = await person_fuer_learning(db_session, user)
    except KennungVergeben:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="learner id belongs to another account"
        ) from None
    await db_session.close()
    return _Werkstatt(zugang, actor)


def _darf_aendern(zugang: Kurszugang = Depends(_zugang)) -> None:
    if not zugang.darf_aendern:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=NICHT_ERLAUBT)


NUR_AENDERNDE = [Depends(_darf_aendern)]


@router.get("")
async def get_kurs(kurs: _Werkstatt = Depends(_ansehen)) -> dict[str, Any]:
    """The course and its state in the Werkstatt; ``stand`` is null for a course that is not there."""
    try:
        stand = await kurs.fragen("GET")
    except WerkstattFehler as fehler:
        if fehler.code != KURS_UNBEKANNT:
            raise _fehler(fehler) from None
        stand = None
    zugang = kurs.zugang
    return {
        "kurs": {"course_uuid": zugang.course_uuid, "titel": zugang.titel, "darf_aendern": zugang.darf_aendern},
        "stand": stand,
    }


@router.get("/aufgaben/{task_id}")
async def get_aufgabe(
    task_id: UUID,
    fassung: Annotated[int | None, Query(ge=1)] = None,
    kurs: _Werkstatt = Depends(_ansehen),
) -> dict[str, Any]:
    """One version of a task, the newest by default, with its solution."""
    params = None if fassung is None else {"fassung": fassung}
    return await kurs.weiterleiten("GET", f"/aufgaben/{task_id}", params=params)


@router.post("/aufgaben/{task_id}/zurueckholen", dependencies=NUR_AENDERNDE)
async def post_zurueckholen(
    task_id: UUID, payload: ZurueckholenWrite, kurs: _Werkstatt = Depends(_ansehen)
) -> dict[str, Any]:
    angaben = payload.model_dump()
    if payload.geloescht is None:  # an earlier Learning does not know the field
        del angaben["geloescht"]
    return await kurs.weiterleiten("POST", f"/aufgaben/{task_id}/zurueckholen", json=angaben)


@router.put("/fach", dependencies=NUR_AENDERNDE)
async def put_fach(payload: FachWrite, kurs: _Werkstatt = Depends(_ansehen)) -> dict[str, Any]:
    return await kurs.weiterleiten("PUT", "/fach", json=payload.model_dump())


@router.get("/uebernahme", dependencies=NUR_AENDERNDE)
async def get_uebernahme(kurs: _Werkstatt = Depends(_ansehen)) -> dict[str, Any]:
    """What taking the published course over would bring along."""
    return await kurs.weiterleiten("GET", "/uebernahme")


@router.post("/uebernahme", dependencies=NUR_AENDERNDE, status_code=status.HTTP_201_CREATED)
async def post_uebernahme(payload: FachWrite, kurs: _Werkstatt = Depends(_ansehen)) -> dict[str, Any]:
    return await kurs.weiterleiten("POST", "/uebernahme", json=payload.model_dump())
