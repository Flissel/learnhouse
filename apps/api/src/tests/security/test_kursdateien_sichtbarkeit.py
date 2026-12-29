"""Course files and the AI chat of a lesson follow the course check and the lesson lock.

Every way to a lesson's file is asked: both ``/content`` routers, the four media blocks, the media
stream and the SQLite file of the code exercise."""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from sqlalchemy import delete, event

from src.core import ee_hooks
from src.db.courses.activities import Activity
from src.db.courses.blocks import Block, BlockTypeEnum
from src.db.courses.chapters import Chapter
from src.db.courses.courses import Course
from src.db.learning.kurse import LearningKursSicht
from src.db.organization_config import OrganizationConfig
from src.db.podcasts.podcasts import Podcast
from src.db.user_organizations import UserOrganization
from src.db.usergroup_resources import UserGroupResource
from src.db.users import APITokenUser, User
from src.routers import code_execution, content_files, local_content
from src.routers.ai import scenario
from src.routers.stream import _verify_course_activity_access
from src.services.ai import ai as lektions_chat
from src.services.ai.schemas.ai import SendActivityAIChatMessage, StartActivityAIChatSession
from src.services.ai.schemas.scenario import GenerateScenarioRequest
from src.services.blocks.block_types.audioBlock.audioBlock import get_audio_block
from src.services.blocks.block_types.imageBlock.imageBlock import get_image_block
from src.services.blocks.block_types.pdfBlock.pdfBlock import get_pdf_block
from src.services.blocks.block_types.videoBlock.videoBlock import get_video_block
from src.services.courses.activities.activities import (
    get_activities,
    get_activity,
    readable_activity_ids,
    withheld_activity_ids,
)
from src.services.learning.sichtbarkeit import SICHT_ALLE, SICHT_BESTIMMTE, sicht_setzen
from src.tests.learning.test_alle_nur_lesen import (  # noqa: F401  (fixtures)
    DARF_AENDERN,
    LEKTION,
    _status,
    bestand,
    kurs,
    leute,
)
from src.tests.learning.test_sichtbarkeit import KURS, _regel, _request
from src.tests.learning.test_sperre_aufgaben_chat import DARF_LESEN, _sperren

BLOECKE = {
    "bild": (get_image_block, BlockTypeEnum.BLOCK_IMAGE),
    "video": (get_video_block, BlockTypeEnum.BLOCK_VIDEO),
    "pdf": (get_pdf_block, BlockTypeEnum.BLOCK_DOCUMENT_PDF),
    "ton": (get_audio_block, BlockTypeEnum.BLOCK_AUDIO),
}


@pytest.fixture
async def dateien(db, org, kurs, bestand):  # noqa: F811
    """The lesson with one block of each kind."""
    now = str(datetime.now())
    for name, (_, art) in BLOECKE.items():
        db.add(Block(block_type=art, content={"file_id": "x"}, org_id=org.id, course_id=kurs.id, activity_id=1,
                     block_uuid=f"block_{name}", creation_date=now, update_date=now))
    await db.commit()
    return bestand


ABGABE = (f"orgs/org_test/courses/{KURS}/activities/{LEKTION}/assignments/assignment_a/tasks/task_a/subs/"
          "0b0e7a52-6a0c-4d8e-9a55-0d5d3c1f2a10_submission.sqlite3")


def _pfad(lektion: str = LEKTION, kurs_uuid: str = KURS) -> str:
    return f"orgs/org_test/courses/{kurs_uuid}/activities/{lektion}/dynamic/blocks/x/datei.bin"


def _sqlite_pfad(lektion: str = LEKTION, kurs_uuid: str = KURS) -> str:
    """As ``/upload-sqlite`` stores it."""
    return (f"orgs/org_test/courses/{kurs_uuid}/activities/{lektion}/dynamic/blocks/codePlayground/block-1/"
            "0b0e7a52-6a0c-4d8e-9a55-0d5d3c1f2a10_sqlite_db.sqlite3")


async def _sqlite(db, user, pfad: str, gelesen: str | None = None) -> None:
    """Run both exercise routes; storage and the sandbox are replaced. ``gelesen``: the path expected there."""
    sql = {"language_id": code_execution.SQL_LANGUAGE_ID, "source_code": "select 1", "sqlite_db_path": pfad}
    with patch.object(code_execution, "_get_judge0_config"), \
         patch.object(code_execution, "_submit_single", new=AsyncMock(return_value={})), \
         patch.object(code_execution, "_read_storage_file", return_value=b"db") as lesen:
        einzeln = await _status(code_execution.execute_code(
            _request(), code_execution.ExecuteRequest(**sql), user, db))
        assert [a.args for a in lesen.call_args_list] == ([(gelesen or pfad,)] if einzeln == 200 else [])
        await code_execution.execute_batch(
            _request(), code_execution.ExecuteBatchRequest(**sql, test_cases=[]), user, db)
        assert einzeln == 200


async def _ueber_pfad(db, user, pfad: str) -> dict[str, int]:
    return {
        "speicher": await _status(content_files._check_content_access(pfad, user, db, request=_request())),
        "platte": await _status(local_content._check_content_access(pfad, user, db, request=_request())),
    }


async def _bloecke(db, user) -> dict[str, int]:
    return {
        name: await _status(lesen(_request(), f"block_{name}", user, db)) for name, (lesen, _) in BLOECKE.items()
    }


async def _wege(db, user) -> dict[str, int]:
    return {
        **await _ueber_pfad(db, user, _pfad()),
        **await _bloecke(db, user),
        "sqlite": await _status(_sqlite(db, user, _sqlite_pfad())),
    }


async def _stream(db, user) -> int:
    return await _status(_verify_course_activity_access(_request(), KURS, LEKTION, user, db))


async def _sicht(db, sicht: str | None) -> None:
    if sicht is None:
        await db.execute(delete(LearningKursSicht))
    else:
        await sicht_setzen(db, 101, sicht, None)
    await db.commit()


async def _ohne_gruppe(db) -> None:
    await db.execute(delete(UserGroupResource).where(UserGroupResource.resource_uuid == KURS))
    await db.commit()


# The course check -----------------------------------------------------------


@pytest.mark.parametrize("wer, sicht, status", [
    ("teilnehmend_b", SICHT_ALLE, 200),
    ("teilnehmend_b", SICHT_BESTIMMTE, 403),
    ("teilnehmend_b", None, 403),
    ("ohne_mitgliedschaft", SICHT_ALLE, 403),
    ("lehrkraft_fremd", SICHT_ALLE, 200),
    ("lehrkraft_fremd", SICHT_BESTIMMTE, 403),
    ("lehrkraft_fremd", None, 403),
    ("teilnehmend_a", SICHT_BESTIMMTE, 200),
    ("teilnehmend_a", None, 200),
    ("autorin", SICHT_BESTIMMTE, 200),
    ("admin_a", SICHT_BESTIMMTE, 200),
])
async def test_dateien_nach_person_und_sicht(db, dateien, wer, sicht, status) -> None:
    await _sicht(db, sicht)
    wege = await _wege(db, dateien[wer])
    assert set(wege.values()) == {status}, wege


@pytest.mark.parametrize("sicht", [SICHT_BESTIMMTE, None])
async def test_kurs_ohne_gruppe_bleibt_beim_anbieter(db, dateien, sicht) -> None:
    await _sicht(db, sicht)
    await _ohne_gruppe(db)
    for wer, status in (("teilnehmend_b", 403), ("ohne_mitgliedschaft", 403), ("lehrkraft_fremd", 200)):
        wege = await _wege(db, dateien[wer])
        assert set(wege.values()) == {status}, (wer, wege)


@pytest.mark.parametrize("wer, user_id", [("teilnehmend_a", 11), ("autorin", 21)])
async def test_entfernte_person_verliert_die_dateien(db, dateien, wer, user_id) -> None:
    """Still in the group, still author, but no longer a member of the provider."""
    await _sicht(db, SICHT_BESTIMMTE)
    await db.execute(delete(UserOrganization).where(UserOrganization.user_id == user_id))
    await db.commit()
    wege = {**await _wege(db, dateien[wer]), "stream": await _stream(db, dateien[wer])}
    assert set(wege.values()) == {403}, wege


async def test_unveroeffentlichter_kurs_nur_fuer_beteiligte(db, kurs, dateien) -> None:  # noqa: F811
    kurs.published = False
    await db.commit()
    await _ohne_gruppe(db)
    for wer in ("teilnehmend_a", "teilnehmend_b", "lehrkraft_fremd", *DARF_AENDERN):
        wege = await _wege(db, dateien[wer])
        assert set(wege.values()) == {200 if wer in DARF_AENDERN else 403}, (wer, wege)


async def test_ohne_anmeldung(db, kurs, dateien) -> None:  # noqa: F811
    """The blocks have always answered 403 here, the files 401."""
    anonym = dateien["anonym"]
    assert set((await _ueber_pfad(db, anonym, _pfad())).values()) == {401}
    assert await _stream(db, anonym) == 401
    assert set((await _bloecke(db, anonym)).values()) == {403}

    kurs.public = True
    await db.commit()
    assert set((await _ueber_pfad(db, anonym, _pfad())).values()) == {200}
    assert await _stream(db, anonym) == 200
    assert set((await _bloecke(db, anonym)).values()) == {200}


async def test_ohne_anmeldung_kein_unveroeffentlichter_kurs(db, kurs, dateien) -> None:  # noqa: F811
    kurs.public, kurs.published = True, False
    await db.commit()
    assert set((await _ueber_pfad(db, dateien["anonym"], _pfad())).values()) == {401}
    assert set((await _bloecke(db, dateien["anonym"])).values()) == {403}


async def test_oeffentlicher_kurs_fuer_angemeldete_anderer_anbieter(db, kurs, dateien) -> None:  # noqa: F811
    kurs.public = True
    await _sicht(db, None)
    for wer in ("teilnehmend_b", "ohne_mitgliedschaft"):
        wege = await _wege(db, dateien[wer])
        assert set(wege.values()) == {200}, (wer, wege)


async def test_plattformverwaltung_braucht_keine_mitgliedschaft(db, dateien) -> None:
    await _sicht(db, SICHT_BESTIMMTE)
    (await db.get(User, 13)).is_superadmin = True
    await db.commit()
    wege = await _wege(db, dateien["ohne_mitgliedschaft"].model_copy(update={"is_superadmin": True}))
    assert set(wege.values()) == {200}, wege


async def test_anmelderegel_des_anbieters_gilt(db, org, dateien) -> None:
    await _regel(db, org.id)
    for wer in ("teilnehmend_b", "teilnehmend_a"):
        wege = await _wege(db, dateien[wer])
        assert set(wege.values()) == {403}, (wer, wege)


async def test_schluessel_nur_beim_eigenen_anbieter(db, org, other_org, dateien) -> None:
    for org_id, status in ((org.id, 200), (other_org.id, 403)):
        schluessel = APITokenUser(org_id=org_id, token_name="t", created_by_user_id=22,
                                  rights={"courses": {"action_read": True}})
        wege = {**await _ueber_pfad(db, schluessel, _pfad()), **await _bloecke(db, schluessel)}
        assert set(wege.values()) == {status}, wege
        assert await _status(_sqlite(db, schluessel, _sqlite_pfad())) == 403


@pytest.mark.parametrize("rechte", [None, {}, {"courses": {"action_read": False, "action_update": True}}])
async def test_schluessel_braucht_leserecht(db, org, dateien, rechte) -> None:
    schluessel = APITokenUser(org_id=org.id, token_name="t", created_by_user_id=22, rights=rechte)
    wege = {**await _ueber_pfad(db, schluessel, _pfad()), **await _bloecke(db, schluessel)}
    assert set(wege.values()) == {403}, wege


async def test_kursbild_und_podcast_wie_bisher(db, org, dateien) -> None:
    db.add(Podcast(id=1, name="P", description="", public=False, published=True, org_id=org.id,
                   podcast_uuid="podcast_a", creation_date="", update_date=""))
    await db.commit()
    folge = "orgs/org_test/podcasts/podcast_a/episodes/episode_a/ton.mp3"
    for wer, status in (("teilnehmend_a", 200), ("lehrkraft_fremd", 200), ("teilnehmend_b", 403), ("anonym", 401)):
        bild = f"orgs/org_test/courses/{KURS}/thumbnails/bild.png"
        assert set((await _ueber_pfad(db, dateien[wer], bild)).values()) == {200}, wer
        assert set((await _ueber_pfad(db, dateien[wer], folge)).values()) == {status}, wer


# The lesson -----------------------------------------------------------------


@pytest.mark.parametrize("oeffentlich", [False, True])
@pytest.mark.parametrize("gesperrt", [Chapter, Activity])
async def test_gesperrte_lektion(db, org, kurs, dateien, gesperrt, oeffentlich) -> None:  # noqa: F811
    kurs.public = oeffentlich
    await _sperren(db, org.id, await db.get(gesperrt, 1))
    for wer, status in [(w, 403) for w in ("teilnehmend_a", "teilnehmend_b")] + [(w, 200) for w in DARF_LESEN]:
        wege = await _wege(db, dateien[wer])
        assert set(wege.values()) == {status}, (wer, wege)
    wege = await _ueber_pfad(db, dateien["anonym"], _pfad())
    assert set(wege.values()) == {403 if oeffentlich else 401}, wege
    assert set((await _bloecke(db, dateien["anonym"])).values()) == {403}


@pytest.mark.parametrize("oeffentlich", [False, True])
async def test_entwurf_nur_mit_aenderungsrecht(db, kurs, dateien, oeffentlich) -> None:  # noqa: F811
    kurs.public = oeffentlich
    (await db.get(Activity, 1)).published = False
    await db.commit()
    for wer in ("teilnehmend_a", "teilnehmend_b", "lehrkraft_gruppe", *DARF_AENDERN):
        wege = {**await _wege(db, dateien[wer]), "stream": await _stream(db, dateien[wer])}
        assert set(wege.values()) == {200 if wer in DARF_AENDERN else 403}, (wer, wege)


@pytest.mark.parametrize("oeffentlich", [False, True])
async def test_lektion_muss_zum_kurs_im_pfad_gehoeren(db, org, kurs, dateien, oeffentlich) -> None:  # noqa: F811
    kurs.public = oeffentlich
    now = str(datetime.now())
    db.add(Course(id=102, name="Kurs B", public=False, published=True, open_to_contributors=False,
                  org_id=org.id, course_uuid="course_b", creation_date=now, update_date=now))
    await db.commit()
    db.add(Activity(id=2, name="Fremd", activity_type="TYPE_DYNAMIC", activity_sub_type="SUBTYPE_DYNAMIC_PAGE",
                    content={}, published=True, org_id=org.id, course_id=102, activity_uuid="activity_fremd",
                    creation_date=now, update_date=now))
    await db.commit()
    for ziel in ({"lektion": "activity_fremd"}, {"lektion": "activity_gibt_es_nicht"}, {"kurs_uuid": "course_b"}):
        wege = {**await _ueber_pfad(db, dateien["admin_a"], _pfad(**ziel)),
                "sqlite": await _status(_sqlite(db, dateien["admin_a"], _sqlite_pfad(**ziel)))}
        assert set(wege.values()) == {403}, (ziel, wege)


@pytest.mark.parametrize("pfad", [
    f"orgs/org_test/courses/{KURS}/thumbnails/bild.png",
    f"orgs/org_test/courses/{KURS}/./activities/{LEKTION}/x.sqlite",
    "orgs/org_test/logos/x.sqlite",
    _pfad(),
    _sqlite_pfad().replace("codePlayground", "pdfBlock"),
    _sqlite_pfad().replace("_sqlite_db.sqlite3", "_submission.pdf"),
    _sqlite_pfad().replace("block-1/", "block-1/../block-2/"),
    _sqlite_pfad() + "/x",
    "/" + _sqlite_pfad(),
    ABGABE.replace("/subs/", "/subs/../subs/"),
])
async def test_sqlite_nur_die_uebungsdatenbank(db, dateien, pfad) -> None:
    assert await _status(_sqlite(db, dateien["admin_a"], pfad)) == 400


@pytest.mark.parametrize("schreibweise", [
    lambda p: p, lambda p: p.replace("/", "\\"), lambda p: p.replace("/subs/", "//subs/./"),
])
async def test_abgabe_ist_keine_uebungsdatenbank(db, dateien, schreibweise) -> None:
    """Refused for everyone: as a submission to other learners, as no exercise database to the rest."""
    for wer, status in (("teilnehmend_a", 403), ("lehrkraft_gruppe", 403), ("admin_a", 400)):
        assert await _status(_sqlite(db, dateien[wer], schreibweise(ABGABE))) == status, wer


@pytest.mark.parametrize("schreibweise", [
    lambda p: p, lambda p: p.replace("/", "\\"), lambda p: p.replace("/dynamic/", "//dynamic/./"),
    lambda p: p.replace(".sqlite3", ".sqlite"), lambda p: p.replace(".sqlite3", ".db"),
])
async def test_uebungsdatenbank_wird_unter_dem_geprueften_pfad_gelesen(db, dateien, schreibweise) -> None:
    pfad = schreibweise(_sqlite_pfad())
    gelesen = pfad.replace("\\", "/").replace("//dynamic/./", "/dynamic/")
    await _sqlite(db, dateien["teilnehmend_a"], pfad, gelesen)


# Paid lessons ---------------------------------------------------------------


@pytest.fixture
def unbezahlt(monkeypatch):
    """The EE hook, for which nobody has paid lesson 1."""
    async def check_activity_paid_access(request, activity_id, user, db_session):
        return activity_id != 1

    monkeypatch.setattr(ee_hooks, "get_ee_hooks",
                        lambda: SimpleNamespace(check_activity_paid_access=check_activity_paid_access))


async def _zweite_lektion(db, org, kurs, anzahl: int = 1) -> None:  # noqa: F811
    for nr in range(2, 2 + anzahl):
        db.add(Activity(id=nr, name="Offen", activity_type="TYPE_DYNAMIC", activity_sub_type="SUBTYPE_DYNAMIC_PAGE",
                        content={}, published=True, org_id=org.id, course_id=kurs.id,
                        activity_uuid=f"activity_{nr}", creation_date="", update_date=""))
    await db.commit()


async def test_unbezahlte_lektion_auf_jedem_weg(db, org, kurs, dateien, unbezahlt) -> None:  # noqa: F811
    await _zweite_lektion(db, org, kurs)
    for wer in ("teilnehmend_a", "teilnehmend_b", "lehrkraft_gruppe", *DARF_AENDERN):
        user, darf = dateien[wer], wer in DARF_AENDERN
        assert await readable_activity_ids(_request(), kurs, user, db) == ({1, 2} if darf else {2}), wer
        wege = {**await _wege(db, user), "stream": await _stream(db, user)}
        assert set(wege.values()) == {200 if darf else 403}, (wer, wege)
        [aus_kapitel] = await get_activities(_request(), 1, user, db)
        assert aus_kapitel.is_locked is not darf, wer


async def test_lesen_der_unbezahlten_lektion_antwortet_wie_bisher(db, dateien, unbezahlt) -> None:
    for wer in ("teilnehmend_a", "autorin"):
        gelesen = await get_activity(_request(), LEKTION, dateien[wer], db)
        assert (gelesen.content, gelesen.is_locked) == ({"paid_access": False}, False), wer


async def _meldungen(db, org_id: int, user) -> set[str]:
    chat = lektions_chat._authorize_activity_ai_access(
        _request(), await db.get(Activity, 1), await db.get(Course, 101), org_id, user, db)
    meldungen = set()
    for weg in (chat, _verify_course_activity_access(_request(), KURS, LEKTION, user, db),
                local_content._check_content_access(_pfad(), user, db, request=_request())):
        with pytest.raises(HTTPException) as fehler:
            await weg
        assert fehler.value.status_code == 403
        meldungen.add(fehler.value.detail)
    return meldungen


async def test_gesperrt_heisst_es_nur_bei_einer_sperre(db, org, ki, unbezahlt) -> None:
    user = ki["teilnehmend_a"]
    assert await _meldungen(db, org.id, user) == {"This lesson is not available"}  # not paid
    (await db.get(Activity, 1)).published = False
    await db.commit()
    assert await _meldungen(db, org.id, user) == {"This lesson is not available"}
    await _sperren(db, org.id, await db.get(Activity, 1))
    assert await _meldungen(db, org.id, user) == {"This lesson is locked"}


async def test_ohne_haken_keine_abfrage_je_lektion(db, engine, org, kurs, dateien) -> None:  # noqa: F811
    abfragen: list[str] = []
    event.listen(engine.sync_engine, "before_cursor_execute", lambda c, cur, sql, *rest: abfragen.append(sql))
    zahlen = []
    for anzahl in (0, 5):
        if anzahl:
            await _zweite_lektion(db, org, kurs, anzahl)
        abfragen.clear()
        assert await withheld_activity_ids(_request(), kurs, dateien["teilnehmend_a"], db) == set()
        zahlen.append(len(abfragen))
    assert zahlen == [1, 1]


# AI -------------------------------------------------------------------------


@pytest.fixture
async def ki(db, org, dateien):
    db.add(OrganizationConfig(org_id=org.id, config={"config_version": "1.0"}, creation_date="", update_date=""))
    await db.commit()
    return dateien


async def _chat_wege(db, user) -> dict[str, int]:
    """The four entries of the lesson chat; the model, the credit and Redis are replaced."""
    beginn = StartActivityAIChatSession(activity_uuid=LEKTION, message="?")
    weiter = SendActivityAIChatMessage(aichat_uuid="c", activity_uuid=LEKTION, message="?")
    ergebnis = {}
    for weg, eingabe in (
        (lektions_chat.ai_start_activity_chat_session, beginn),
        (lektions_chat.ai_send_activity_chat_message, weiter),
        (lektions_chat.ai_start_activity_chat_session_stream, beginn),
        (lektions_chat.ai_send_activity_chat_message_stream, weiter),
    ):
        with patch.object(lektions_chat, "reserve_ai_credit", new_callable=AsyncMock) as guthaben, \
             patch("src.services.security.rate_limiting.enforce_ai_rate_limit"), \
             patch.object(lektions_chat, "model_for_tier", return_value="m"), \
             patch.object(lektions_chat, "get_chat_session_history",
                          return_value={"aichat_uuid": "c", "message_history": []}), \
             patch.object(lektions_chat, "save_message_to_history"), \
             patch.object(lektions_chat, "ask_ai", new=AsyncMock(return_value={"output": "!"})) as modell:
            status = await _status(weg(_request(), eingabe, user, db))
        assert guthaben.called is (status == 200), weg.__name__
        assert status == 200 or not modell.called
        ergebnis[weg.__name__] = status
    return ergebnis


async def _szenario(db, org_id: int, user) -> int:
    eingabe = GenerateScenarioRequest(org_id=org_id, prompt="?", activity_uuid=LEKTION)
    with patch.object(scenario, "reserve_ai_credit", new_callable=AsyncMock) as guthaben, \
         patch.object(scenario, "enforce_ai_rate_limit"), \
         patch.object(scenario, "resolve_model_for_org", new=AsyncMock(return_value="m")), \
         patch.object(scenario, "record_generation",
                      new=AsyncMock(return_value=SimpleNamespace(ai_generation_uuid="g"))), \
         patch.object(scenario, "generate_scenario", new=AsyncMock(return_value=({"scenarios": [1]}, "s"))):
        status = await _status(scenario.api_generate_scenario(eingabe, _request(), user, db))
    assert guthaben.called is (status == 200)
    return status


@pytest.mark.parametrize("gesperrt", [Chapter, Activity])
async def test_ki_zur_gesperrten_lektion(db, org, ki, gesperrt) -> None:
    await _sperren(db, org.id, await db.get(gesperrt, 1))
    for wer, status in [("teilnehmend_a", 403)] + [(w, 200) for w in DARF_LESEN]:
        wege = await _chat_wege(db, ki[wer])
        assert set(wege.values()) == {status}, (wer, wege)


async def test_ki_zur_offenen_lektion(db, ki) -> None:
    assert set((await _chat_wege(db, ki["teilnehmend_a"])).values()) == {200}


async def test_ki_zum_entwurf(db, ki) -> None:
    (await db.get(Activity, 1)).published = False
    await db.commit()
    for wer in ("teilnehmend_a", "lehrkraft_gruppe", *DARF_AENDERN):
        wege = await _chat_wege(db, ki[wer])
        assert set(wege.values()) == {200 if wer in DARF_AENDERN else 403}, (wer, wege)


async def test_ki_zur_unbezahlten_lektion(db, org, ki, unbezahlt) -> None:
    for wer, status in (("teilnehmend_a", 403), ("autorin", 200)):
        wege = {**await _chat_wege(db, ki[wer]), "szenario": await _szenario(db, org.id, ki[wer])}
        assert set(wege.values()) == {status}, (wer, wege)


@pytest.mark.parametrize("veroeffentlicht", [True, False])
async def test_szenario_verlangt_aendern_am_kurs(db, org, ki, veroeffentlicht) -> None:
    (await db.get(Activity, 1)).published = veroeffentlicht
    await db.commit()
    for wer in ("teilnehmend_a", "lehrkraft_gruppe", "lehrkraft_fremd", *DARF_AENDERN):
        assert await _szenario(db, org.id, ki[wer]) == (200 if wer in DARF_AENDERN else 403), wer
