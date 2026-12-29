"""A copied or imported course brings the databases of its code playground blocks along."""

from __future__ import annotations

import zipfile
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from sqlmodel import select

from src.db.courses.activities import Activity
from src.db.courses.chapter_activities import ChapterActivity
from src.db.courses.chapters import Chapter
from src.db.courses.course_chapters import CourseChapter
from src.services.courses.courses import clone_course
from src.services.courses.transfer.export_service import export_course
from src.services.courses.transfer.import_service import _import_single_course
from src.services.courses.transfer.models import ImportOptions
from src.tests.learning.test_alle_nur_lesen import LEKTION, bestand, kurs, leute  # noqa: F401  (fixtures)
from src.tests.learning.test_sichtbarkeit import KURS, _request

ZWEITE = "activity_zweite"
FREMD = "course_fremd"


def _pfad(nummer: int, lektion: str = LEKTION, kurs_uuid: str = KURS, endung: str = "sqlite3") -> str:
    """As ``/upload-sqlite`` stores it."""
    return (f"orgs/org_test/courses/{kurs_uuid}/activities/{lektion}/dynamic/blocks/codePlayground/block-{nummer}/"
            f"{nummer}b0e7a52-6a0c-4d8e-9a55-0d5d3c1f2a10_sqlite_db.{endung}")


def _inhalt(*pfade: str) -> dict:
    return {"type": "doc", "content": [
        {"type": "blockCodePlayground",
         "attrs": {"blockId": f"block-{nr}", "sqliteDbPath": pfad, "sqliteDbName": "uebung.db" if pfad else ""}}
        for nr, pfad in enumerate(pfade)
    ]}


def _pfade(lektion: Activity) -> list[str]:
    return [b["attrs"]["sqliteDbPath"] for b in lektion.content["content"]]


def _ablegen(pfad: str) -> None:
    datei = Path("content") / pfad
    datei.parent.mkdir(parents=True, exist_ok=True)
    datei.write_bytes(b"SQLite format 3\x00" + pfad.encode())


@pytest.fixture
async def uebung(db, org, kurs, bestand, tmp_path, monkeypatch):  # noqa: F811
    """Two lessons; the blocks of the first use its own database, one of the second lesson, one the file
    of which lies in the lesson although the path names the course this one was copied from, one of a
    foreign course, a lost one and none."""
    monkeypatch.chdir(tmp_path)
    db.add(Activity(id=2, name="Zwei", activity_type="TYPE_DYNAMIC", activity_sub_type="SUBTYPE_DYNAMIC_PAGE",
                    content=_inhalt(_pfad(1, ZWEITE)), published=True, org_id=org.id, course_id=kurs.id,
                    activity_uuid=ZWEITE, creation_date="", update_date=""))
    db.add(ChapterActivity(order=2, chapter_id=1, activity_id=2, course_id=kurs.id, org_id=org.id,
                           creation_date="", update_date=""))
    (await db.get(Activity, 1)).content = _inhalt(
        _pfad(0), _pfad(1, ZWEITE), _pfad(2, "activity_ur", "course_ur"), _pfad(3, "activity_fremd", FREMD),
        _pfad(4), "")
    await db.commit()
    for pfad in (_pfad(0), _pfad(1, ZWEITE), _pfad(2), _pfad(3, "activity_fremd", FREMD)):
        _ablegen(pfad)
    return bestand


async def _lektionen(db, kurs_id: int) -> list[Activity]:
    """The lessons of a copy, in the order of the original."""
    return list((await db.execute(
        select(Activity).join(ChapterActivity, ChapterActivity.activity_id == Activity.id)
        .where(Activity.course_id == kurs_id).order_by(ChapterActivity.order))).scalars().all())


async def _kopieren(db, user):
    with patch("src.services.courses.courses.check_limits_with_usage", new_callable=AsyncMock), \
         patch("src.services.courses.courses.increase_feature_usage", new_callable=AsyncMock):
        return await clone_course(_request(), KURS, user, db)


def _erwartet(neu, eins: Activity, zwei: Activity) -> tuple[str, str, str]:
    """Where the databases 0 to 2 lie in the copy: with the bytes of the original."""
    return (_pfad(0, eins.activity_uuid, neu), _pfad(1, zwei.activity_uuid, neu), _pfad(2, eins.activity_uuid, neu))


def _bytes(pfad: str) -> bytes:
    return (Path("content") / pfad).read_bytes()


async def test_kopie_nutzt_ihre_eigene_datenbank(db, uebung) -> None:
    vorher = (await db.get(Activity, 1)).content
    kopie = await _kopieren(db, uebung["admin_a"])

    eins, zwei = await _lektionen(db, kopie.id)
    neu = _erwartet(kopie.course_uuid, eins, zwei)
    # What does not lie in the course stays as it is in the original.
    assert _pfade(eins) == [*neu, _pfad(3, "activity_fremd", FREMD), _pfad(4), ""]
    assert _pfade(zwei) == [neu[1]]
    assert [_bytes(p) for p in neu] == [_bytes(p) for p in (_pfad(0), _pfad(1, ZWEITE), _pfad(2))]
    assert (await db.get(Activity, 1)).content == vorher


async def _einspielen(db, org, user, ablage: Path):
    paket = await export_course(_request(), KURS, user, db)
    with zipfile.ZipFile(paket) as archiv:
        archiv.extractall(ablage)
    Path(paket).unlink()
    neu = await _import_single_course(
        course_path=str(ablage / "courses" / KURS), organization=org, current_user=user,
        options=ImportOptions(course_uuids=[KURS]), db_session=db, new_course_uuid="course_eingespielt")
    await db.commit()
    return neu


async def test_eingespielter_kurs_nutzt_die_datenbank_aus_dem_paket(db, org, uebung, tmp_path) -> None:
    neu = await _einspielen(db, org, uebung["admin_a"], tmp_path / "paket")

    eins, zwei = await _lektionen(db, neu.id)
    ziele = _erwartet("course_eingespielt", eins, zwei)
    # Nothing in the package for the others: a block without a database, not one of another course.
    assert _pfade(eins) == [*ziele, "", "", ""]
    assert [b["attrs"]["sqliteDbName"] for b in eins.content["content"]] == ["uebung.db"] * 3 + [""] * 3
    assert _pfade(zwei) == [ziele[1]]
    assert [_bytes(p) for p in ziele] == [_bytes(p) for p in (_pfad(0), _pfad(1, ZWEITE), _pfad(2))]


@pytest.fixture
async def doppelt(db, org, kurs, uebung):  # noqa: F811
    """The first lesson is in a second chapter as well; a copy has it twice, with files of its own each."""
    db.add(Chapter(id=2, name="Zwei", description="", org_id=org.id, course_id=kurs.id, chapter_uuid="chapter_zwei",
                   creation_date="", update_date=""))
    await db.commit()
    db.add(CourseChapter(order=2, course_id=kurs.id, chapter_id=2, org_id=org.id, creation_date="", update_date=""))
    db.add(ChapterActivity(order=3, chapter_id=2, activity_id=1, course_id=kurs.id, org_id=org.id,
                           creation_date="", update_date=""))
    await db.commit()
    return uebung


async def test_kopie_einer_lektion_in_zwei_kapiteln(db, doppelt) -> None:
    kopie = await _kopieren(db, doppelt["admin_a"])

    eins, zwei, wieder_eins = await _lektionen(db, kopie.id)
    for lektion in (eins, wieder_eins):
        neu = _erwartet(kopie.course_uuid, lektion, zwei)
        assert _pfade(lektion) == [*neu, _pfad(3, "activity_fremd", FREMD), _pfad(4), ""]
        assert [_bytes(p) for p in neu] == [_bytes(p) for p in (_pfad(0), _pfad(1, ZWEITE), _pfad(2))]


async def test_eingespielte_lektion_in_zwei_kapiteln(db, org, doppelt, tmp_path) -> None:
    neu = await _einspielen(db, org, doppelt["admin_a"], tmp_path / "paket")

    eins, zwei, wieder_eins = await _lektionen(db, neu.id)
    for lektion in (eins, wieder_eins):
        ziele = _erwartet("course_eingespielt", lektion, zwei)
        assert _pfade(lektion) == [*ziele, "", "", ""]
        assert [_bytes(p) for p in ziele] == [_bytes(p) for p in (_pfad(0), _pfad(1, ZWEITE), _pfad(2))]


@pytest.mark.parametrize("endung", ["sqlite", "db"])
async def test_datenbank_mit_alter_endung_wird_eingespielt(db, org, uebung, tmp_path, endung) -> None:
    alt = _pfad(5, endung=endung)
    _ablegen(alt)
    (await db.get(Activity, 1)).content = _inhalt(alt)
    (await db.get(Activity, 2)).content = {}
    await db.commit()

    neu = await _einspielen(db, org, uebung["admin_a"], tmp_path / "paket")

    eins, _ = await _lektionen(db, neu.id)
    assert _pfade(eins) == [_pfad(5, eins.activity_uuid, "course_eingespielt", endung)]
    assert _bytes(_pfade(eins)[0]) == _bytes(alt)
