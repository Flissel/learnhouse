"""Whoever is removed or loses a right while a course is made keeps nothing: neither course nor files."""

from __future__ import annotations

import asyncio
from io import BytesIO
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException, UploadFile
from sqlalchemy import delete, event, func, select, text, update
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlmodel.ext.asyncio.session import AsyncSession

from src.db.courses.courses import Course, CourseCreate, CourseUpdate
from src.db.organizations import Organization
from src.db.resource_authors import ResourceAuthor, ResourceAuthorshipEnum, ResourceAuthorshipStatusEnum
from src.db.user_organizations import UserOrganization
from src.db.usergroup_resources import UserGroupResource
from src.db.users import APITokenUser
from src.services.courses.courses import clone_course, create_course, get_course_user_rights, update_course
from src.services.courses.transfer import import_service
from src.services.courses.transfer.export_service import export_course
from src.services.courses.transfer.models import ImportOptions
from src.services.learning.verwaltung import person_entfernen
from src.services.setup.setup import install_default_elements
from src.tests.learning.test_alle_nur_lesen import _status, bestand, kurs, leute  # noqa: F401  (fixtures)
from src.tests.learning.test_anbieter_sperre import _ersetzen
from src.tests.learning.test_kursleitung import _konto
from src.tests.learning.test_sichtbarkeit import KURS, _request
from src.tests.learning.test_uebungsdatenbank_kopie import uebung  # noqa: F401  (fixture)

CREATOR, CONTRIBUTOR = ResourceAuthorshipEnum.CREATOR, ResourceAuthorshipEnum.CONTRIBUTOR
ACTIVE, INACTIVE = ResourceAuthorshipStatusEnum.ACTIVE, ResourceAuthorshipStatusEnum.INACTIVE
KURSE = Path("content/orgs/org_test/courses")


def _mitglied(user_id: int):
    return UserOrganization.user_id == user_id, UserOrganization.org_id == 1


def _eintrag(user_id: int):
    return ResourceAuthor.user_id == user_id, ResourceAuthor.resource_uuid == KURS


WECHSEL = {
    "entfernt": lambda u: delete(UserOrganization).where(*_mitglied(u)),
    "nur_noch_mitglied": lambda u: update(UserOrganization).where(*_mitglied(u)).values(role_id=4),
}
# Only while copying: she may still create courses, but not change the original any more.
WECHSEL_AM_ORIGINAL = {
    "eintrag_weg": lambda u: delete(ResourceAuthor).where(*_eintrag(u)),
    "eintrag_ruht": lambda u: update(ResourceAuthor).where(*_eintrag(u)).values(authorship_status=INACTIVE),
}


@pytest.fixture(autouse=True)
def _ohne_grenzen(monkeypatch):
    for modul in ("src.services.courses.courses", "src.services.courses.transfer.import_service"):
        for grenze in ("check_limits_with_usage", "increase_feature_usage"):
            monkeypatch.setattr(f"{modul}.{grenze}", AsyncMock())


async def _beteiligt(db, user_id: int, rolle=CREATOR, status=ACTIVE) -> None:
    db.add(ResourceAuthor(resource_uuid=KURS, user_id=user_id, authorship=rolle, authorship_status=status,
                          creation_date="", update_date=""))
    await db.commit()


@pytest.fixture
async def lehrkraft(db, uebung):  # noqa: F811
    """May create courses in A by her role, and change the original only as its author."""
    await _beteiligt(db, 24)
    return uebung["lehrkraft_fremd"]


def _an_der_sperre(monkeypatch, db, anweisung) -> list[set[str]]:
    """While the lock is waited for, ``anweisung`` changes the database behind the session's back.

    Returned is what lay in the course folders then. SQLite has one connection here, so a commit of
    somebody else would commit the unfinished course as well; this way the rollback takes back both."""
    ordner: list[set[str]] = []

    async def vorher(_org_id: int) -> None:
        verbindung = await db.connection()
        neue = select(func.count()).select_from(ResourceAuthor).where(ResourceAuthor.resource_uuid != KURS)
        # An entry refers to the account; written before the lock it would get in the way of deleting that.
        assert (await verbindung.execute(neue)).scalar_one() == 0
        ordner.append(_ordner())
        assert (await verbindung.execute(anweisung)).rowcount == 1

    _ersetzen(monkeypatch, vorher)
    return ordner


def _ordner() -> set[str]:
    return {p.name for p in KURSE.iterdir()}


def _dateien() -> dict[str, bytes]:
    return {p.as_posix(): p.read_bytes() for p in Path("content/orgs").rglob("*") if p.is_file()}


async def _kurse(db) -> list[str]:
    return list((await db.execute(select(Course.course_uuid))).scalars().all())


async def _autoren(db) -> set[str]:
    return set((await db.execute(select(ResourceAuthor.resource_uuid))).scalars().all())


# Copying --------------------------------------------------------------------


@pytest.mark.parametrize("wechsel", WECHSEL | WECHSEL_AM_ORIGINAL)
async def test_kopie_prueft_nach_der_sperre_neu(db, lehrkraft, monkeypatch, wechsel) -> None:
    vorher = _dateien()
    ordner = _an_der_sperre(monkeypatch, db, (WECHSEL | WECHSEL_AM_ORIGINAL)[wechsel](24))

    assert await _status(clone_course(_request(), KURS, lehrkraft, db)) == 403

    [beim_warten] = ordner
    assert len(beim_warten - {Path(p).parts[4] for p in vorher}) == 1  # the copied files were there
    assert _ordner() == {Path(p).parts[4] for p in vorher}
    assert _dateien() == vorher
    assert (await _kurse(db), await _autoren(db)) == ([KURS], {KURS})


async def test_kopie_nach_rollenwechsel_der_verwaltung(db, uebung, monkeypatch) -> None:  # noqa: F811
    """An Admin changes the original by her role alone; as a teacher she may create, but not copy it."""
    _an_der_sperre(monkeypatch, db, update(UserOrganization).where(*_mitglied(22)).values(role_id=3))
    assert await _status(clone_course(_request(), KURS, uebung["admin_a"], db)) == 403
    assert await _kurse(db) == [KURS]


async def test_kopie_per_schluessel_einer_entfernten_person(db, uebung, monkeypatch) -> None:  # noqa: F811
    schluessel = APITokenUser(org_id=1, token_name="t", created_by_user_id=22,
                              rights={"courses": {"action_create": True, "action_update": True}})
    _an_der_sperre(monkeypatch, db, WECHSEL["entfernt"](22))
    assert await _status(clone_course(_request(), KURS, schluessel, db)) == 403
    assert await _kurse(db) == [KURS]


async def test_kopie_bleibt_wenn_sich_nichts_aendert(db, lehrkraft, monkeypatch) -> None:
    vorher = _dateien()
    _an_der_sperre(monkeypatch, db, update(UserOrganization).where(*_mitglied(11)).values(role_id=3))
    kopie = await clone_course(_request(), KURS, lehrkraft, db)
    assert set(await _kurse(db)) == {KURS, kopie.course_uuid} == await _autoren(db)
    neue = _dateien().keys() - vorher.keys()
    assert neue and all(p.startswith(f"{KURSE.as_posix()}/{kopie.course_uuid}/") for p in neue)


async def test_abgebrochene_kopie_laesst_keine_dateien(db, lehrkraft) -> None:
    """It fails while the files of the second lesson are copied."""
    from src.services.courses import courses

    vorher, echt, kopiert = _dateien(), courses._copy_storage_directory, []

    def kopieren(quelle: str, ziel: str) -> None:
        if kopiert:
            raise OSError("voll")
        echt(quelle, ziel)
        kopiert.append(len(_dateien()))

    with patch.object(courses, "_copy_storage_directory", new=kopieren), pytest.raises(OSError):
        await clone_course(_request(), KURS, lehrkraft, db)
    assert kopiert[0] > len(vorher)
    assert _dateien() == vorher
    assert _ordner() == {Path(p).parts[4] for p in vorher}
    assert await _kurse(db) == [KURS]


async def test_scheitert_die_gruppe_bleiben_keine_dateien(db, lehrkraft) -> None:
    """The links to the groups come last: a group deleted meanwhile must not leave the files behind."""
    db.add(UserGroupResource(usergroup_id=1, resource_uuid=KURS, org_id=1))
    await db.commit()
    vorher = _dateien()

    def weg(*_) -> None:
        raise ConnectionError("Gruppe weg")

    event.listen(UserGroupResource, "before_insert", weg)
    try:
        with pytest.raises(ConnectionError):
            await clone_course(_request(), KURS, lehrkraft, db)
    finally:
        event.remove(UserGroupResource, "before_insert", weg)
    assert _dateien() == vorher
    await db.rollback()
    assert await _kurse(db) == [KURS]


async def test_fehler_nach_dem_commit_laesst_der_kopie_ihre_dateien(db, lehrkraft, monkeypatch) -> None:
    """The connection breaks once the database has the copy: a course without its files would be left."""
    vorher, echt = _dateien(), db.commit

    async def commit() -> None:
        await echt()
        raise ConnectionError("weg")

    monkeypatch.setattr(db, "commit", commit)
    with pytest.raises(ConnectionError):
        await clone_course(_request(), KURS, lehrkraft, db)

    [kopie] = set(await _kurse(db)) - {KURS}
    neue = _dateien().keys() - vorher.keys()
    assert neue and all(p.startswith(f"{KURSE.as_posix()}/{kopie}/") for p in neue)


# Creating and importing -----------------------------------------------------


@pytest.mark.parametrize("wechsel", WECHSEL)
async def test_anlegen_prueft_nach_der_sperre_neu(db, lehrkraft, monkeypatch, wechsel) -> None:
    _an_der_sperre(monkeypatch, db, WECHSEL[wechsel](24))
    neu = CourseCreate(name="Neu", description="", about="", org_id=1, public=False, open_to_contributors=False)
    assert await _status(create_course(_request(), 1, neu, lehrkraft, db)) == 403
    assert (await _kurse(db), await _autoren(db)) == ([KURS], {KURS})


@pytest.mark.parametrize("wechsel", WECHSEL)
async def test_import_prueft_nach_der_sperre_neu(db, lehrkraft, monkeypatch, tmp_path, wechsel) -> None:
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))  # for the package
    paket = Path(await export_course(_request(), KURS, lehrkraft, db)).read_bytes()
    analyse = await import_service.analyze_import_package(
        _request(), UploadFile(BytesIO(paket), filename="kurs.zip"), 1, lehrkraft, db)
    vorher = _dateien()
    ordner = _an_der_sperre(monkeypatch, db, WECHSEL[wechsel](24))

    ergebnis = await import_service.import_courses(
        _request(), analyse.temp_id, 1, ImportOptions(course_uuids=[KURS]), lehrkraft, db)

    [eintrag] = ergebnis.courses
    assert not eintrag.success and eintrag.error.startswith("403"), eintrag
    [beim_warten] = ordner
    assert len(beim_warten - _ordner()) == 1  # the imported files were there
    assert _dateien() == vorher
    assert (await _kurse(db), await _autoren(db)) == ([KURS], {KURS})


# Two entries of one person --------------------------------------------------


@pytest.mark.parametrize("aeltester, neuerer, darf", [
    ((CREATOR, ACTIVE), (CONTRIBUTOR, ACTIVE), True),
    ((CONTRIBUTOR, ACTIVE), (CREATOR, ACTIVE), False),
])
async def test_der_aelteste_eintrag_zaehlt(db, bestand, aeltester, neuerer, darf) -> None:  # noqa: F811
    """Also for the access settings of a course and for the rights the pages ask for."""
    await _beteiligt(db, 11, *aeltester)
    await _beteiligt(db, 11, *neuerer)
    # SQLite then returns rows backwards wherever a query does not say in which order it wants them.
    await db.execute(text("PRAGMA reverse_unordered_selects = ON"))
    wer = bestand["teilnehmend_a"]
    rechte = await get_course_user_rights(_request(), KURS, wer, db)
    status = await _status(update_course(_request(), CourseUpdate(open_to_contributors=True), KURS, wer, db))
    assert (rechte["ownership"]["is_creator"], status) == (darf, 200 if darf else 403)


# PostgreSQL -----------------------------------------------------------------


async def test_kopie_wartet_auf_das_entfernen_postgres(pg, tmp_path, monkeypatch) -> None:
    """On PostgreSQL the copy waits for the removal and is refused then, instead of leaving a course behind."""
    monkeypatch.chdir(tmp_path)
    sitzung = async_sessionmaker(pg, class_=AsyncSession, expire_on_commit=False)
    gehalten, weiter = asyncio.Event(), asyncio.Event()
    async with sitzung() as db:
        db.add(Organization(id=1, name="A", slug="a", email="a@example.com", org_uuid="org_test"))
        await db.flush()
        await install_default_elements(db)
        db.add(Course(id=100, name="Kurs", public=False, open_to_contributors=False, org_id=1, course_uuid=KURS))
        bleibt = await _konto(db, 1, "bleibt", (1, 1))
        geht = await _konto(db, 2, "geht", (1, 1))
        await db.commit()

    async with sitzung() as eine, sitzung() as andere:
        echt = eine.commit

        async def commit() -> None:
            gehalten.set()
            await weiter.wait()
            await echt()

        eine.commit = commit
        entfernen = asyncio.create_task(person_entfernen(eine, bleibt, 1, geht.id))
        await gehalten.wait()
        kopieren = asyncio.create_task(clone_course(_request(), KURS, geht, andere))
        await asyncio.sleep(0.5)
        assert not kopieren.done()
        weiter.set()
        await entfernen
        with pytest.raises(HTTPException) as fehler:
            await kopieren
        assert fehler.value.status_code == 403

    async with sitzung() as db:
        assert (await _kurse(db), await _autoren(db)) == ([KURS], set())
    assert _ordner() == set()
