"""Routes of the administration's course list; the rules are in ``services/learning/kursverwaltung.py``.

Mounted next to ``verwaltung`` and with its rules: local learning mode only, ``Verweigert`` becomes 403
``{detail}``. ``Konflikt`` becomes 409 ``{detail, gruppen}``. No answer carries an e-mail address."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.events.database import get_db_session
from src.db.users import PublicUser
from src.routers.learning.verwaltung import _nur_im_lernmodus, _person, _Strict, _verweigert
from src.services.learning import kursverwaltung as dienst
from src.services.learning.sichtbarkeit import Sicht
from src.services.learning.verwaltung import Verweigert

router = APIRouter(prefix="/verwaltung/kurse", dependencies=[Depends(_nur_im_lernmodus)])


class LeitendeRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: int
    anzeigename: str


class KursZeileRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    course_uuid: str
    course_id: str | None  # null: no Learning course, so no learning groups
    titel: str
    veroeffentlicht: bool
    ohne_anmeldung: bool  # published and readable without signing in; „bestimmte“, once chosen, ends that
    spaeter_ohne_anmeldung: bool  # the same for a draft, once it is published
    sichtbarkeit: Sicht | None  # null: no entry, LearnHouse's own rules
    leitung: list[LeitendeRead]
    kundengruppen: list[str]
    aus_werkstatt: bool
    darf_bearbeiten: bool
    darf_einstellen: bool
    darf_leitung: bool
    weitere_besuche: int  # visitors who are not members of the provider; Root finds them among the people
    werkstatt: Literal["aendern", "ansehen"] | None  # null: „Bearbeiten“ is the text editor
    uebernehmbar: bool


class SichtbarkeitWrite(_Strict):
    sichtbarkeit: Sicht
    bestaetigt: bool = False


@router.get("", response_model=list[KursZeileRead])
async def get_kurse(
    request: Request,
    org_id: Annotated[int, Query(gt=0)],
    user: PublicUser = Depends(_person),
    db_session: AsyncSession = Depends(get_db_session),
) -> list[KursZeileRead]:
    try:
        kurse = await dienst.kurse_der_verwaltung(request, db_session, user, org_id)
    except Verweigert as fehler:
        raise _verweigert(fehler) from None
    return [KursZeileRead.model_validate(k) for k in kurse]


@router.put("/{course_uuid}/sichtbarkeit", status_code=status.HTTP_204_NO_CONTENT)
async def put_sichtbarkeit(
    course_uuid: str,
    payload: SichtbarkeitWrite,
    user: PublicUser = Depends(_person),
    db_session: AsyncSession = Depends(get_db_session),
) -> Response:
    try:
        await dienst.sichtbarkeit_aendern(db_session, user, course_uuid, payload.sichtbarkeit, payload.bestaetigt)
    except Verweigert as fehler:
        raise _verweigert(fehler) from None
    except dienst.Konflikt as fehler:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT, content={"detail": fehler.text, "gruppen": fehler.gruppen}
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _leitung(db_session: AsyncSession, user: PublicUser, course_uuid: str, user_id: int, leitet: bool) -> Response:
    try:
        await dienst.leitung_aendern(db_session, user, course_uuid, user_id, leitet=leitet)
    except Verweigert as fehler:
        raise _verweigert(fehler) from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put("/{course_uuid}/leitung/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def put_leitung(
    course_uuid: str,
    user_id: int,
    user: PublicUser = Depends(_person),
    db_session: AsyncSession = Depends(get_db_session),
) -> Response:
    return await _leitung(db_session, user, course_uuid, user_id, True)


@router.delete("/{course_uuid}/leitung/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_leitung(
    course_uuid: str,
    user_id: int,
    user: PublicUser = Depends(_person),
    db_session: AsyncSession = Depends(get_db_session),
) -> Response:
    return await _leitung(db_session, user, course_uuid, user_id, False)
