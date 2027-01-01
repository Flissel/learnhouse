"""Routes of the conversation about a course: read it, write to the agent, choose a picture, stop, clear.

Rights and refusals are those of ``kursseite.py``, but whoever only looks on gets 403 on every way here, the
reading ones too: the conversation is for those who change the course. Refusals of a picture or a message come
as 413 or 422 with ``{detail: {code}}``.

Of Learning's answers only the fields named here pass, so nothing it adds later reaches the browser unseen.
An answer without one of them is 502 with the code ``werkstatt_antwort_ungueltig``."""

from __future__ import annotations

import logging
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from starlette.requests import ClientDisconnect

from src.routers.learning.kursseite import NUR_AENDERNDE, Nummer, _ansehen, _fehler, _Werkstatt
from src.routers.learning.verwaltung import _nur_im_lernmodus, _Strict
from src.services.learning.werkstatt_client import ANTWORT_UNGUELTIG, KEIN_BILD, ZU_GROSS, WerkstattFehler

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/verwaltung/kurse/{course_uuid}/werkstatt/gespraech",
    dependencies=[Depends(_nur_im_lernmodus), *NUR_AENDERNDE],
)

LAUF_TIMEOUT_S = 5.0  # asked every second while the agent works
BILD_MAX_BYTES = 10 * 1024 * 1024
_BILDARTEN = frozenset({"image/png", "image/jpeg", "image/webp"})


# --- What the browser sends ----------------------------------------------------------------------


class BildWrite(_Strict):
    beleg: Annotated[str, Field(max_length=1000)]  # from the upload
    titel: Annotated[str, Field(max_length=300)]


class NachrichtWrite(_Strict):
    id: UUID  # made by the browser, so that sending twice is one message
    text: Annotated[str, Field(max_length=4000)]
    task_id: UUID | None
    bilder: Annotated[list[BildWrite], Field(max_length=3)]
    rechte: Annotated[bool, Field(strict=True)]

    @model_validator(mode="after")
    def _sagt_etwas(self) -> Self:
        if not self.text.strip() and not self.bilder:
            raise ValueError("a message needs a text or a picture")
        return self


class BildwahlWrite(_Strict):
    id: UUID
    auswahl_id: UUID
    nummer: Nummer


# --- What Learning answers -----------------------------------------------------------------------
# A field that may be null has no default: it must still be there.


class _Antwort(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)


RundenZustand = Literal["wartet", "laeuft", "fertig", "gestoppt", "abgebrochen", "fehler"]


class AgentRead(_Antwort):
    zustand: Literal["bereit", "pc_aus", "tagesmenge", "angehalten"]
    weiter_ab: str | None


class LaufendeRundeRead(_Antwort):
    id: str
    state: RundenZustand
    text: str
    schritt: str | None
    stopp: bool
    wartende: int


class LaufRead(_Antwort):
    agent: AgentRead
    runde: LaufendeRundeRead | None
    version: str


class AenderungRead(_Antwort):
    art: Literal["fassung", "angelegt", "geloescht", "zurueckgeholt", "reihenfolge", "titel"]
    task_id: str | None
    fassung: int | None


class RundeRead(_Antwort):
    id: str
    state: RundenZustand
    fehler: str | None
    weiter_ab: str | None
    aenderungen: list[AenderungRead]


class AngehaengtRead(_Antwort):
    url: str
    titel: str


class _NachrichtRead(_Antwort):
    id: str
    created_at: str


class MenschRead(_NachrichtRead):
    art: Literal["mensch"]
    text: str
    task_id: str | None
    bilder: list[AngehaengtRead]
    runde: RundeRead


class AgentNachrichtRead(_NachrichtRead):
    art: Literal["agent"]
    text: str


class AusformuliertRead(_NachrichtRead):
    art: Literal["ausformuliert"]
    task_id: str | None
    fassung: int | None
    fehler: str | None


class TrefferRead(_Antwort):
    nummer: int
    titel: str
    urheber: str
    lizenz: str
    seite: str
    vorschau_url: str


class BildauswahlRead(_NachrichtRead):
    art: Literal["bildauswahl"]
    task_id: str | None
    gewaehlt: int | None
    treffer: list[TrefferRead]


class VerlaufRead(LaufRead):
    aeltere: bool
    nachrichten: list[
        Annotated[
            MenschRead | AgentNachrichtRead | AusformuliertRead | BildauswahlRead, Field(discriminator="art")
        ]
    ]


class HochgeladenRead(_Antwort):
    url: str
    width: int
    height: int
    beleg: str


class NeueRundeRead(_Antwort):
    runde_id: str


class LeerRead(_Antwort):
    pass


def _als[A: _Antwort](form: type[A], antwort: Any) -> A:
    try:
        return form.model_validate(antwort)
    except ValidationError as fehler:
        stellen = [".".join(map(str, f["loc"])) for f in fehler.errors(include_input=False, include_context=False)]
        logger.warning("werkstatt answer not usable as %s: %s", form.__name__, ", ".join(stellen[:5]))
        raise _fehler(WerkstattFehler(status.HTTP_502_BAD_GATEWAY, ANTWORT_UNGUELTIG)) from None


async def _fragen[A: _Antwort](kurs: _Werkstatt, form: type[A], method: str, pfad: str = "", **angaben: Any) -> A:
    return _als(form, await kurs.weiterleiten(method, f"/gespraech{pfad}", **angaben))


async def _bild(request: Request) -> tuple[bytes, str]:
    """The uploaded picture and its type; reading ends where it gets too big."""
    art = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    if art not in _BILDARTEN:
        raise _fehler(WerkstattFehler(status.HTTP_422_UNPROCESSABLE_CONTENT, KEIN_BILD))
    inhalt = bytearray()
    try:
        async for stueck in request.stream():
            if len(inhalt) + len(stueck) > BILD_MAX_BYTES:
                raise _fehler(WerkstattFehler(status.HTTP_413_CONTENT_TOO_LARGE, ZU_GROSS))
            inhalt += stueck
    except ClientDisconnect:  # nobody reads this answer, but it is no failure of ours
        raise _fehler(WerkstattFehler(status.HTTP_400_BAD_REQUEST, "abgebrochen")) from None
    return bytes(inhalt), art


@router.get("")
async def get_verlauf(kurs: _Werkstatt = Depends(_ansehen)) -> VerlaufRead:
    return await _fragen(kurs, VerlaufRead, "GET")


@router.get("/lauf")
async def get_lauf(kurs: _Werkstatt = Depends(_ansehen)) -> LaufRead:
    """How the agent and the current round are doing; ``version`` changes when the conversation does."""
    return await _fragen(kurs, LaufRead, "GET", "/lauf", timeout=LAUF_TIMEOUT_S)


@router.post("/bilder", status_code=status.HTTP_201_CREATED)
async def post_bild(request: Request, kurs: _Werkstatt = Depends(_ansehen)) -> HochgeladenRead:
    """The body is the picture itself. It is read here, after the rights, not by a dependency."""
    inhalt, art = await _bild(request)
    return await _fragen(kurs, HochgeladenRead, "POST", "/bilder", content=inhalt, content_type=art)


@router.post("/nachrichten", status_code=status.HTTP_201_CREATED)
async def post_nachricht(payload: NachrichtWrite, kurs: _Werkstatt = Depends(_ansehen)) -> NeueRundeRead:
    return await _fragen(kurs, NeueRundeRead, "POST", "/nachrichten", json=payload.model_dump(mode="json"))


@router.post("/bildwahl", status_code=status.HTTP_201_CREATED)
async def post_bildwahl(payload: BildwahlWrite, kurs: _Werkstatt = Depends(_ansehen)) -> NeueRundeRead:
    return await _fragen(kurs, NeueRundeRead, "POST", "/bildwahl", json=payload.model_dump(mode="json"))


@router.post("/runden/{runde_id}/nochmal", status_code=status.HTTP_201_CREATED)
async def post_nochmal(runde_id: UUID, kurs: _Werkstatt = Depends(_ansehen)) -> NeueRundeRead:
    return await _fragen(kurs, NeueRundeRead, "POST", f"/runden/{runde_id}/nochmal", json={})


@router.post("/runden/{runde_id}/stopp")
async def post_stopp(runde_id: UUID, kurs: _Werkstatt = Depends(_ansehen)) -> LeerRead:
    return await _fragen(kurs, LeerRead, "POST", f"/runden/{runde_id}/stopp", json={})


@router.delete("")
async def delete_verlauf(kurs: _Werkstatt = Depends(_ansehen)) -> LeerRead:
    return await _fragen(kurs, LeerRead, "DELETE")
