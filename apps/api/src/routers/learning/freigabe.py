"""Routes for releasing a course from its page: compare, release what was shown, catch up on the exercises.

Rights and refusals are those of ``gespraech.py``, and as there only the fields named here pass.

``werkstatt_nicht_erreichbar`` or ``werkstatt_antwort_ungueltig`` on releasing leaves open whether it worked:
the same request again is safe. ``pruefung_nicht_moeglich`` (503) means that nothing was written."""

from __future__ import annotations

from dataclasses import asdict
from typing import Literal, Self
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.events.database import get_db_session
from src.routers.learning.gespraech import _als, _Antwort
from src.routers.learning.kursseite import NUR_AENDERNDE, _ansehen, _Werkstatt, _zugang
from src.routers.learning.verwaltung import _nur_im_lernmodus, _Strict
from src.services.learning.kursseite import Kurszugang
from src.services.learning.kursverwaltung import Sichtbar, wer_sieht
from src.services.learning.verwaltung import Verweigert

router = APIRouter(
    prefix="/verwaltung/kurse/{course_uuid}/werkstatt/freigabe",
    dependencies=[Depends(_nur_im_lernmodus), *NUR_AENDERNDE],
)

RECHNEN_TIMEOUT_S = 150.0  # Learning works the tasks out again


class LeerWrite(_Strict):
    pass


# --- What Learning answers -----------------------------------------------------------------------
# A field that may be null has no default: it must still be there.


class WechselRead(_Antwort):
    alt: str
    neu: str


class RegelRead(WechselRead):
    text: str


class KapitelRead(_Antwort):
    kapitel: str
    aufgaben: list[str]


class ReihenfolgeRead(_Antwort):
    vorher: list[KapitelRead]
    jetzt: list[KapitelRead]


class AufgabeRead(_Antwort):
    art: Literal["neu", "geaendert", "textkorrektur", "geloescht"]
    task_id: str
    titel: str
    nummer: int | None
    kapitel: str
    fassung_alt: int | None
    fassung_neu: int | None

    @model_validator(mode="after")
    def _null_nur_wo_nichts_ist(self) -> Self:
        if self.art != "neu" and self.fassung_alt is None:
            raise ValueError("only a new task has no earlier version")
        if self.art != "geloescht" and (self.nummer is None or self.fassung_neu is None):
            raise ValueError("only a deleted task has no number and no new version")
        return self


class LektionRead(_Antwort):
    titel: str
    zusammengefuehrt: bool


class BefundRead(_Antwort):
    text: str
    blockiert: bool
    task_id: str | None


class VergleichVonLearning(_Antwort):
    freigabe_id: str
    nummer: int
    gueltig_s: int
    letzte: str | None
    freigebbar: bool
    blockiert: bool
    nichts_geaendert: bool
    uebungen_fehlen: bool
    titel: WechselRead | None
    fach: WechselRead | None
    reihenfolge: ReihenfolgeRead | None
    aufgaben: list[AufgabeRead]
    unveraendert: int
    lektionen_weg: list[LektionRead]
    code_regeln: list[RegelRead]
    befunde: list[BefundRead]


class SichtbarRead(_Antwort):
    sichtbarkeit: str | None
    kundengruppen: list[str]
    weitere_gruppen: list[str]
    ohne_anmeldung: bool
    veroeffentlicht: bool


class VergleichRead(VergleichVonLearning):
    sichtbar: SichtbarRead  # added here, Learning does not know who sees a course


class UebungenRead(_Antwort):
    uebungen_bereit: bool


class FreigegebenRead(UebungenRead):
    nummer: int


async def _sichtbar(
    zugang: Kurszugang = Depends(_zugang), db_session: AsyncSession = Depends(get_db_session)
) -> Sichtbar:
    """Goes before ``_ansehen``, which gives the database connection back."""
    try:
        return await wer_sieht(db_session, zugang.course_uuid)
    except Verweigert:  # deleted since ``_zugang`` has seen it
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from None


@router.post("", status_code=status.HTTP_201_CREATED)
async def post_vergleich(
    payload: LeerWrite, sichtbar: Sichtbar = Depends(_sichtbar), kurs: _Werkstatt = Depends(_ansehen)
) -> VergleichRead:
    """What a release would change, and who would see it. Takes the place of an earlier comparison."""
    antwort = await kurs.weiterleiten("POST", "/freigabe", json={}, timeout=RECHNEN_TIMEOUT_S)
    vergleich = _als(VergleichVonLearning, antwort)
    return VergleichRead(**dict(vergleich), sichtbar=SichtbarRead(**asdict(sichtbar)))


@router.post("/uebungen")
async def post_uebungen(payload: LeerWrite, kurs: _Werkstatt = Depends(_ansehen)) -> UebungenRead:
    """Write the exercises of the released course that could not be written with it."""
    return _als(UebungenRead, await kurs.weiterleiten("POST", "/freigabe/uebungen", json={}))


@router.post("/{freigabe_id}/freigeben")
async def post_freigeben(
    freigabe_id: UUID, payload: LeerWrite, kurs: _Werkstatt = Depends(_ansehen)
) -> FreigegebenRead:
    """Release exactly what this comparison showed; the same one again succeeds and writes nothing."""
    antwort = await kurs.weiterleiten(
        "POST", f"/freigabe/{freigabe_id}/freigeben", json={}, timeout=RECHNEN_TIMEOUT_S
    )
    return _als(FreigegebenRead, antwort)
